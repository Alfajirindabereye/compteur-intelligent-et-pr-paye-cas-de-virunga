"""Codes de 20 chiffres saisis au clavier du compteur physique (firmware ESP32).

Le compteur vérifie le code seul, hors réseau, crédite son solde local, puis signale la
séquence dans ses mesures (``keypad_tokens``) jusqu'à l'accusé du serveur (``keypad_acks``).
On vérifie qu'une même recharge n'est jamais comptée deux fois, quel que soit l'ordre
d'arrivée (clavier, réseau, application web).
"""
from decimal import Decimal

from rest_framework.test import APIClient

from .accounts import issue_subscriber_tokens, subscriber_user
from .models import Alert, ManualToken, Recharge
from .services import apply_recharge, issue_manual_token
from .tests_iot import IotTestCase, reading


class KeypadReconciliationTests(IotTestCase):
    def test_sold_code_typed_on_the_meter_is_recorded_once_without_double_credit(self):
        _, issued = issue_manual_token(self.meter, Decimal("5"))
        sequence = issued["sequence"]
        # Le compteur avait 8 kWh, il a crédité les 5 kWh du code : il rapporte 13 kWh.
        reply = self.send(reading(balance_kwh=13.0, keypad_tokens=[sequence], message_id="clavier-1"))
        self.assertEqual(reply.status_code, 202)
        body = reply.json()
        self.assertEqual(body["keypad_acks"], [sequence])
        self.assertEqual(body["credits"], [])  # déjà dans le solde du compteur : rien à renvoyer
        self.meter.refresh_from_db()
        self.assertEqual(self.meter.balance_kwh, Decimal("13.000"))
        token = ManualToken.objects.get(meter=self.meter, sequence=sequence)
        self.assertIsNotNone(token.used_at)
        recharge = Recharge.objects.get(meter=self.meter, provider_reference=f"token-seq-{sequence}")
        self.assertEqual((recharge.source, recharge.energy_kwh), (Recharge.SOURCE_MANUAL, Decimal("5.000")))
        self.assertIsNotNone(recharge.delivered_at)

        # Accusé perdu : le compteur répète la séquence, rien n'est inscrit une seconde fois.
        again = self.send(reading(balance_kwh=13.0, keypad_tokens=[sequence], message_id="clavier-2"))
        self.assertEqual(again.json()["keypad_acks"], [sequence])
        self.assertEqual(Recharge.objects.filter(meter=self.meter).count(), 1)

    def test_code_used_on_the_meter_is_refused_in_the_web_app(self):
        token, issued = issue_manual_token(self.meter, Decimal("2"))
        self.send(reading(balance_kwh=10.0, keypad_tokens=[issued["sequence"]], message_id="clavier-web"))
        access, _ = issue_subscriber_tokens(subscriber_user(self.meter), self.meter)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        reply = client.post("/api/recharges/manual/apply/", {"token": token}, format="json")
        self.assertEqual(reply.status_code, 409)  # anti-rejeu : déjà utilisé au clavier
        self.assertEqual(Recharge.objects.filter(meter=self.meter).count(), 1)
        self.assertTrue(Alert.objects.filter(meter=self.meter, kind="TOKEN_REUTILISE").exists())

    def test_backup_code_of_an_online_payment_is_never_counted_twice(self):
        recharge = apply_recharge(self.meter, Recharge.SOURCE_APP, Decimal("4"), self.meter.updated_at, notify=False)
        _, issued = issue_manual_token(self.meter, Decimal("4"), recharge=recharge)
        # Le crédit part avec le numéro de son code de secours : le compteur saura le refuser au clavier.
        first = self.send(reading(balance_kwh=8.0, message_id="secours-1")).json()
        self.assertEqual(first["credits"], [{"id": recharge.id, "energy_kwh": 4.0, "token_sequence": issued["sequence"]}])
        # Le code de secours est saisi au clavier avant que le crédit n'arrive par le réseau.
        second = self.send(reading(balance_kwh=12.0, keypad_tokens=[issued["sequence"]], message_id="secours-2")).json()
        self.assertEqual(second["credits"], [])  # la recharge est livrée par le clavier
        self.assertEqual(second["keypad_acks"], [issued["sequence"]])
        recharge.refresh_from_db()
        self.assertIsNotNone(recharge.delivered_at)
        self.assertEqual(Recharge.objects.filter(meter=self.meter).count(), 1)  # pas de recharge « manuelle » en plus
        self.meter.refresh_from_db()
        self.assertEqual(self.meter.balance_kwh, Decimal("12.000"))

    def test_code_applied_in_the_web_app_carries_its_sequence_to_the_meter(self):
        _, issued = issue_manual_token(self.meter, Decimal("3"))
        apply_recharge(self.meter, Recharge.SOURCE_MANUAL, Decimal("3"), self.meter.updated_at,
                       provider_reference=f"token-seq-{issued['sequence']}", notify=False)
        credits = self.send(reading(balance_kwh=8.0, message_id="web-1")).json()["credits"]
        self.assertEqual(credits[0]["token_sequence"], issued["sequence"])

    def test_unknown_sequence_raises_a_single_critical_alert(self):
        for index in range(2):
            body = self.send(reading(keypad_tokens=[777], message_id=f"inconnu-{index}")).json()
            self.assertEqual(body["keypad_acks"], [777])
        alerts = Alert.objects.filter(meter=self.meter, kind="TOKEN_INCONNU")
        self.assertEqual(alerts.count(), 1)
        self.assertEqual(alerts.get().severity, "CRITICAL")
        self.assertFalse(Recharge.objects.filter(meter=self.meter).exists())

    def test_keypad_codes_buffered_during_an_outage_are_reconciled_from_the_batch(self):
        _, first = issue_manual_token(self.meter, Decimal("1"))
        _, second = issue_manual_token(self.meter, Decimal("2"))
        records = [reading(balance_kwh=9.0, keypad_tokens=[first["sequence"]], message_id="lot-1"),
                   reading(balance_kwh=11.0, keypad_tokens=[first["sequence"], second["sequence"]], message_id="lot-2")]
        body = self.send({"meter_id": self.meter.meter_id, "records": records}, path="/api/iot/telemetry/batch").json()
        self.assertEqual(body["keypad_acks"], sorted([first["sequence"], second["sequence"]]))
        self.assertEqual(Recharge.objects.filter(meter=self.meter, source=Recharge.SOURCE_MANUAL).count(), 2)

    def test_invalid_sequences_are_refused_by_validation(self):
        for bad in ([0], [262_144], list(range(1, 22))):
            self.assertEqual(self.send(reading(keypad_tokens=bad)).status_code, 400, bad)


class TamperTests(IotTestCase):
    def test_open_enclosure_raises_one_critical_alert(self):
        for index in range(3):
            self.assertEqual(self.send(reading(tamper=True, message_id=f"capot-{index}")).status_code, 202)
        alerts = Alert.objects.filter(meter=self.meter, kind="BOITIER_OUVERT")
        self.assertEqual(alerts.count(), 1)
        self.assertEqual(alerts.get().severity, "CRITICAL")

    def test_closed_enclosure_or_old_firmware_raises_nothing(self):
        self.send(reading(tamper=False, message_id="ferme"))
        self.send(reading(message_id="ancien-firmware"))
        self.assertFalse(Alert.objects.filter(meter=self.meter, kind="BOITIER_OUVERT").exists())
