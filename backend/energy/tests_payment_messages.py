"""Messages à l'abonné après un paiement et alertes de crédit ; code de secours au clavier.

Demande du 5 décembre 2026 : « après chaque paiement, un message qui affirme que vous avez
payé doit arriver par e-mail ou WhatsApp ; de même pour les alertes de crédit à 15, 10, 5, 3
et 1 % ; le kWh entre de lui-même, mais on envoie aussi le code à saisir au clavier en cas de
problème de connexion ».
"""
import os
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone

from . import keypad_token
from .models import Alert, ManualToken, Meter, Recharge, Sector, Telemetry
from .payments import settle_pawapay_deposit
from .services import pending_credits, sweep_credit_alerts
from .tests_security import TEST_PIN, SecurityBaseTest


class PaymentReceiptTests(SecurityBaseTest):
    def pay(self, amount, currency="CDF"):
        """Paiement mobile money initié puis confirmé par PawaPay ; renvoie (recharge, messages)."""
        with patch.dict(os.environ, {"PAWAPAY_SANDBOX_TOKEN": "jeton-de-test"}), \
                patch("energy.payments._http_post_json", return_value=(200, {"status": "ACCEPTED"})):
            response = self.client.post("/api/payments/initiate/", {
                "provider": "pawapay", "amount": amount, "currency": currency, "phone_number": "0993456789",
                "network": "ORANGE_COD", "secret_code": TEST_PIN}, format="json")
        self.assertEqual(response.status_code, 202, response.data)
        recharge = Recharge.objects.get(provider_reference=response.data["deposit_id"])
        with patch("energy.notifications.send_notification", return_value={}) as send, \
                self.captureOnCommitCallbacks(execute=True):
            settle_pawapay_deposit(recharge, {"status": "COMPLETED", "depositId": recharge.provider_reference,
                                              "amount": str(amount), "currency": currency})
        recharge.refresh_from_db()
        return recharge, send

    def type_on_keypad(self, token):
        return self.client.post("/api/recharges/manual/apply/", {"token": token}, format="json")

    def test_every_confirmed_payment_sends_a_receipt_with_amount_kwh_and_backup_code(self):
        recharge, send = self.pay(5000)
        send.assert_called_once()
        meter, subject, body = send.call_args.args
        self.assertEqual(send.call_args.kwargs, {"purpose": "PAIEMENT"})  # pas d'opt-out : toujours envoyé
        self.assertIn("paiement reçu", subject)
        self.assertIn("Nous avons bien reçu votre paiement de 5 000 FC.", body)
        self.assertIn("+8 kWh crédités", body)
        self.assertIn("nouveau solde : 26.42 kWh", body)
        backup = ManualToken.objects.get(recharge=recharge)
        self.assertIn(keypad_token.group(backup.token), body)          # « 1234 5678 9012 3456 7890 »
        self.assertEqual(backup.energy_kwh, recharge.energy_kwh)

    def test_receipt_in_dollars_shows_dollars(self):
        _, send = self.pay("2", "USD")
        self.assertIn("paiement de 2,00 US$", send.call_args.args[2])

    def test_no_receipt_and_no_code_while_the_payment_is_not_confirmed(self):
        with patch.dict(os.environ, {"PAWAPAY_SANDBOX_TOKEN": "jeton-de-test"}), \
                patch("energy.payments._http_post_json", return_value=(200, {"status": "ACCEPTED"})), \
                patch("energy.notifications.send_notification") as send, self.captureOnCommitCallbacks(execute=True):
            self.client.post("/api/payments/initiate/", {
                "provider": "pawapay", "amount": 5000, "phone_number": "0993456789",
                "network": "ORANGE_COD", "secret_code": TEST_PIN}, format="json")
        send.assert_not_called()
        self.assertFalse(ManualToken.objects.filter(recharge__isnull=False).exists())

    def test_backup_code_typed_during_an_outage_never_credits_twice(self):
        recharge, _ = self.pay(5000)
        token = ManualToken.objects.get(recharge=recharge).token
        typed = self.type_on_keypad(token)
        self.assertEqual(typed.status_code, 202, typed.data)
        self.assertTrue(typed.data["backup"])
        self.meter.refresh_from_db()
        self.assertAlmostEqual(float(self.meter.balance_kwh), 18.42 + 8, places=3)   # +2 kWh, une seule fois
        self.assertEqual(Recharge.objects.filter(meter=self.meter, status="APPLIED").count(), 1)
        # Le compteur reçoit ce crédit une seule fois, par son identifiant.
        self.assertEqual([credit.id for credit in pending_credits(self.meter)], [recharge.id])
        self.assertEqual(self.type_on_keypad(token).status_code, 409)               # pas deux fois au clavier

    def test_backup_code_is_refused_once_the_credit_reached_the_meter(self):
        recharge, _ = self.pay(5000)
        token = ManualToken.objects.get(recharge=recharge).token
        pending_credits(self.meter, acked_ids=[recharge.id])                         # accusé du compteur
        typed = self.type_on_keypad(token)
        self.assertEqual((typed.status_code, typed.data["code"]), (409, "already_delivered"))
        self.meter.refresh_from_db()
        self.assertAlmostEqual(float(self.meter.balance_kwh), 18.42 + 8, places=3)


class CreditThresholdMessageTests(TestCase):
    """Chaque seuil 15 / 10 / 5 / 3 / 1 % envoie UN message à l'abonné, une seule fois."""

    def setUp(self):
        cache.clear()
        sector = Sector.objects.create(name="Goma — Himbi", territory="Goma")
        self.meter = Meter.objects.create(
            meter_id="VSF-SEUILS-001", sector=sector, owner_open_id="subscriber", device_status="ONLINE",
            balance_kwh=Decimal("20"), subscriber_code="98765432109876543210", subscriber_first_name="Neema",
            subscriber_last_name="Bahati", subscriber_email="neema@example.com", subscriber_phone="0993456789")
        Telemetry.objects.create(meter=self.meter, message_id="plein", applied_at=timezone.now() - timedelta(hours=2),
                                 voltage_v=Decimal("220"), current_a=Decimal("1"), power_w=Decimal("220"),
                                 energy_kwh=Decimal("1"), balance_kwh=Decimal("20"), relay_status="ON", signal_gsm=70)

    def test_the_five_thresholds_each_send_one_message(self):
        sent = []
        with patch("energy.notifications.send_notification",
                   side_effect=lambda meter, subject, body, **kw: sent.append((kw["purpose"], body)) or {}):
            # 20 kWh au plein : 2,8 (14 %) → 1,8 (9 %) → 0,9 (4,5 %) → 0,5 (2,5 %) → 0,1 (0,5 %).
            for balance in ("2.8", "1.8", "0.9", "0.5", "0.1"):
                Meter.objects.filter(pk=self.meter.pk).update(balance_kwh=Decimal(balance))
                sweep_credit_alerts()
            sweep_credit_alerts()                                                      # rien de nouveau
        kinds = list(Alert.objects.filter(meter=self.meter, kind__startswith="CREDIT_SEUIL_")
                     .order_by("created_at", "id").values_list("kind", flat=True))
        self.assertEqual(kinds, ["CREDIT_SEUIL_15", "CREDIT_SEUIL_10", "CREDIT_SEUIL_5", "CREDIT_SEUIL_3", "CREDIT_SEUIL_1"])
        self.assertEqual([purpose for purpose, _ in sent], ["ALERTE"] * 5)
        self.assertIn("VSF-SEUILS-001", sent[0][1])
