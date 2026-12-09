"""Démonstration Wokwi devant le jury : petite recharge, alertes, coupure, rétablissement.

Rejoue la démonstration telle que le compteur la vit (firmware/wokwi) : une mesure toutes les
5 secondes, en temps réel, au débit des appareils allumés (ampoule 100 W, télévision 150 W, fer
2000 W, curseur jusqu'à 20 A), le compteur étant l'autorité de son solde local (il intègre les
crédits, les accuse et coupe seul à 0 kWh). On vérifie côté serveur :

- l'achat de 500 FC (0,8 kWh au tarif de 625 FC/kWh) dans l'application et par code de recharge ;
- les alertes 15, 10, 5, 3 et 1 %, chacune créée ET envoyée, même quand une seule mesure en
  franchit plusieurs (forte charge) ;
- la coupure à 0 kWh (alerte « solde épuisé »), puis le rétablissement après une recharge ;
- la même démonstration rejouée une seconde fois (nouvelles alertes, nouvelle coupure).
"""
import json
import uuid
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone

from . import keypad_token
from .models import Alert, Meter, Recharge, Sector
from .services import CDF_PER_KWH, apply_recharge, credit_status, issue_manual_token, meter_token_key, sign_body

CLE = "cle-propre-du-compteur-wokwi-0123456789abcdef"
SEUILS = ["CREDIT_SEUIL_15", "CREDIT_SEUIL_10", "CREDIT_SEUIL_5", "CREDIT_SEUIL_3", "CREDIT_SEUIL_1"]
TOUTES_CHARGES_W = 100 + 150 + 2000 + 20 * 220  # trois appareils + curseur à 20 A


class FakeMeter:
    """Le compteur Wokwi vu du réseau : solde local, crédits accusés, coupure locale à 0 kWh."""

    def __init__(self, test):
        self.test = test
        self.balance = 0.0
        self.energy = 1043.0
        self.relay = False
        self.acks = []
        self.keypad = []
        self.now = timezone.now()

    def send(self, power_w=0.0, seconds=5):
        self.now += timedelta(seconds=seconds)
        if self.relay and power_w:
            used = min(self.balance, power_w * seconds / 3600 / 1000)
            self.balance -= used
            self.energy += used
            if self.balance <= 1e-9:  # coupure locale, même sans réseau
                self.balance, self.relay = 0.0, False
        voltage = 220.0
        live_power = power_w if self.relay else 0.0
        payload = {
            "message_id": str(uuid.uuid4()), "meter_id": "VSE-WOKWI-001",
            "device_timestamp": self.now.isoformat(), "voltage": voltage,
            "current": round(live_power / voltage, 3), "power": live_power,
            "energy_consumed": round(self.energy, 4), "balance_kwh": round(self.balance, 3),
            "relay_status": self.relay, "signal_strength": 80, "device_status": "ONLINE",
            "firmware_version": "esp32-1.0.0",
        }
        if self.acks:
            payload["credit_acks"] = list(self.acks)
        if self.keypad:
            payload["keypad_tokens"] = list(self.keypad)
        raw = json.dumps(payload).encode()
        with patch("django.utils.timezone.now", return_value=self.now):
            reply = self.test.client.post("/api/iot/telemetry", raw, content_type="application/json",
                                          HTTP_X_VIRUNGA_SIGNATURE=sign_body(raw, CLE))
        self.test.assertEqual(reply.status_code, 202, reply.content)
        body = reply.json()
        listed = {credit["id"] for credit in body["credits"]}
        for credit in body["credits"]:  # intégré une seule fois par identifiant
            if credit["id"] not in self.acks:
                self.acks.append(credit["id"])
                self.balance += credit["energy_kwh"]
                self.relay = True  # coupure due au solde : rétablie dès le crédit
        self.acks = [ack for ack in self.acks if ack in listed]
        self.keypad = [sequence for sequence in self.keypad if sequence not in body.get("keypad_acks", [])]
        return body

    def type_code(self, code):
        sequence, energy = keypad_token.decode(meter_token_key(self.test.meter), code)
        self.balance += float(energy)
        self.relay = True
        self.keypad.append(sequence)

    def run_until_cut(self, power_w, limit=400):
        for count in range(1, limit):
            self.send(power_w)
            if not self.relay:
                self.send(power_w)  # la mesure suivante confirme la coupure au serveur
                return count * 5
        self.test.fail("le crédit ne s'épuise pas")


class WokwiDemoTests(TestCase):
    def setUp(self):
        cache.clear()
        sector = Sector.objects.create(name="Goma — démonstration", territory="Goma")
        self.meter = Meter.objects.create(meter_id="VSE-WOKWI-001", sector=sector, subscriber_code="70707070707070707070",
                                          balance_kwh=Decimal("37.5"), hmac_secret=CLE)
        sent = patch("energy.notifications.send_notification", return_value={"whatsapp": "sent"})
        self.sent = sent.start()
        self.addCleanup(sent.stop)
        self.device = FakeMeter(self)

    def kinds(self):
        return list(Alert.objects.filter(meter=self.meter).order_by("id").values_list("kind", flat=True))

    def notified(self):
        return [call.kwargs["alert"].kind for call in self.sent.call_args_list]

    def buy_500_fc_online(self):
        # 500 FC = 0,8 kWh au tarif de 625 FC/kWh : paiement confirmé -> recharge appliquée,
        # envoyée au compteur dans « credits » jusqu'à son accusé.
        self.assertEqual(Decimal("500") / CDF_PER_KWH, Decimal("0.8"))
        return apply_recharge(self.meter, Recharge.SOURCE_APP, Decimal("0.8"), timezone.now())

    def check_cycle(self, power_w):
        Alert.objects.all().delete()
        self.sent.reset_mock()
        seconds = self.device.run_until_cut(power_w)
        self.assertEqual([kind for kind in self.kinds() if kind.startswith("CREDIT_SEUIL_")], SEUILS)
        self.assertIn("SOLDE_EPUISE", self.kinds())
        self.assertEqual([kind for kind in self.notified() if kind != "SOLDE_EPUISE"], SEUILS)  # chacune envoyée
        self.assertIn("SOLDE_EPUISE", self.notified())
        self.meter.refresh_from_db()
        self.assertEqual((self.meter.balance_kwh, self.meter.relay_status), (Decimal("0.000"), "OFF"))
        return seconds

    def test_full_demo_with_all_loads_alerts_cut_and_restore(self):
        self.device.send()  # démarrage du compteur Wokwi : solde local 0, courant coupé
        self.meter.refresh_from_db()
        self.assertEqual(self.meter.balance_kwh, Decimal("0.000"))

        self.buy_500_fc_online()
        self.device.send()  # le crédit arrive : intégré, courant rétabli
        self.device.send()
        self.meter.refresh_from_db()
        self.assertEqual((self.meter.balance_kwh, self.meter.relay_status), (Decimal("0.800"), "ON"))

        seconds = self.check_cycle(TOUTES_CHARGES_W)
        self.assertLessEqual(seconds, 450)  # ≈ 7 min 13 s à 6,65 kW

        # Rétablissement par un code de recharge de 500 FC (revendeur ou administrateur).
        code, issued = issue_manual_token(self.meter, Decimal("0.8"))
        self.device.type_code(code)
        self.device.send()
        self.meter.refresh_from_db()
        self.assertEqual((self.meter.balance_kwh, self.meter.relay_status), (Decimal("0.800"), "ON"))
        self.assertTrue(Recharge.objects.filter(meter=self.meter, provider_reference=f"token-seq-{issued['sequence']}")
                        .exists())

        # Deuxième passage (appareils seuls, sans le curseur) : tout recommence, rien n'est bloqué.
        seconds = self.check_cycle(2250)
        self.assertTrue(1260 <= seconds <= 1300)  # ≈ 21 min 20 s à 2,25 kW

        self.buy_500_fc_online()
        self.device.send()
        self.device.send()
        self.meter.refresh_from_db()
        self.assertEqual(self.meter.relay_status, "ON")

    def test_dashboard_shows_the_percentages_during_the_descent(self):
        self.device.send()
        self.buy_500_fc_online()
        self.device.send()
        for _ in range(232):  # ampoule + télévision + fer : 2 250 W pendant 19 min 20 s
            self.device.send(2250)
        self.meter.refresh_from_db()
        credit = credit_status(self.meter)
        self.assertEqual(credit["reference_kwh"], 0.8)  # le « plein » est la petite recharge
        self.assertLess(credit["percent"], 15)
        self.assertIn("CREDIT_SEUIL_15", self.kinds())
