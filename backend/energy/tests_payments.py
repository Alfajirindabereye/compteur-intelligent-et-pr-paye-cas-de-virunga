"""Parcours de paiement complets, prestataires simulés au niveau HTTP (tests d'intégration).

Seuls ``energy.payments._http_post_json`` / ``_http_get_json`` sont remplacés : vues,
serializers, verrouillage par code secret, recharge en attente et crédit tournent pour de vrai.

- carte (Flutterwave) : page de paiement → retour → vérification serveur à serveur → crédit,
  une seule fois ; montant insuffisant ou référence étrangère refusés ;
- panne réseau (PawaPay ou Flutterwave) : message clair, rien de débité, aucune recharge en attente.
"""
import os
from unittest.mock import patch

from .models import Recharge
from .tests import TEST_PIN
from .tests_security import SecurityBaseTest

CARD_ENV = {"FLUTTERWAVE_SECRET_KEY": "FLWSECK_TEST-cle-de-test-X", "FLUTTERWAVE_REDIRECT_URL": "",
            "FLUTTERWAVE_CUSTOMER_EMAIL": "abonne@exemple.cd"}
CHECKOUT_OK = (200, {"status": "success", "data": {"link": "https://checkout.flutterwave.test/pay/abc"}})


class CardPaymentTests(SecurityBaseTest):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, CARD_ENV)
        env.start()
        self.addCleanup(env.stop)

    def start_card_payment(self, amount_cdf=5000):
        with patch("energy.payments._http_post_json", return_value=CHECKOUT_OK) as post:
            response = self.client.post("/api/payments/initiate/", {
                "provider": "flutterwave", "amount_cdf": amount_cdf, "secret_code": TEST_PIN}, format="json")
        return response, post

    def come_back(self, tx_ref, transaction, transaction_id="987654"):
        with patch("energy.payments._http_get_json", return_value=(200, {"status": "success", "data": transaction})):
            return self.client.get("/api/payments/flutterwave/verify/",
                                   {"tx_ref": tx_ref, "transaction_id": transaction_id, "status": "successful"})

    def test_card_payment_opens_a_hosted_page_and_waits_for_confirmation(self):
        response, post = self.start_card_payment()
        self.assertEqual(response.status_code, 202, response.data)
        self.assertTrue(response.data["link"].startswith("https://checkout.flutterwave.test/"))
        sent = post.call_args.args[2]
        self.assertEqual((sent["amount"], sent["currency"]), ("2.00", "USD"))  # 5 000 FC à 2 500 FC/US$
        self.assertTrue(sent["redirect_url"].endswith("/api/payments/flutterwave/verify/"))
        recharge = Recharge.objects.get(provider_reference=response.data["tx_ref"])
        self.assertEqual(recharge.status, Recharge.STATUS_PENDING)  # rien n'est crédité avant confirmation

    def test_confirmed_card_payment_is_credited_exactly_once(self):
        tx_ref = self.start_card_payment()[0].data["tx_ref"]
        paid = {"status": "successful", "tx_ref": tx_ref, "amount": 2.0, "currency": "USD"}
        page = self.come_back(tx_ref, paid)
        self.assertContains(page, "a été appliquée")
        recharge = Recharge.objects.get(provider_reference=tx_ref)
        self.assertEqual(recharge.status, Recharge.STATUS_APPLIED)
        self.meter.refresh_from_db()
        credited = self.meter.balance_kwh
        self.assertGreater(credited, 18.42)
        # Page de retour rechargée (ou rejouée) : aucun second crédit.
        self.assertContains(self.come_back(tx_ref, paid), "Aucune recharge en attente")
        self.meter.refresh_from_db()
        self.assertEqual(self.meter.balance_kwh, credited)

    def test_underpaid_or_foreign_transaction_is_not_credited(self):
        tx_ref = self.start_card_payment()[0].data["tx_ref"]
        self.assertContains(self.come_back(tx_ref, {"status": "successful", "tx_ref": tx_ref, "amount": 1.0, "currency": "USD"}),
                            "n'a pas été confirmé")
        self.assertContains(self.come_back(tx_ref, {"status": "successful", "tx_ref": "VSE-AUTRE", "amount": 2.0, "currency": "USD"}),
                            "n'a pas été confirmé")
        self.assertEqual(Recharge.objects.get(provider_reference=tx_ref).status, Recharge.STATUS_PENDING)

    def test_return_without_transaction_id_credits_nothing(self):
        tx_ref = self.start_card_payment()[0].data["tx_ref"]
        page = self.client.get("/api/payments/flutterwave/verify/", {"tx_ref": tx_ref, "status": "cancelled"})
        self.assertContains(page, "Aucun crédit n'a été ajouté")
        self.assertEqual(Recharge.objects.get(provider_reference=tx_ref).status, Recharge.STATUS_PENDING)

    def test_card_payment_needs_an_email(self):
        with patch.dict(os.environ, {"FLUTTERWAVE_CUSTOMER_EMAIL": ""}):
            response = self.start_card_payment()[0]
        self.assertEqual(response.status_code, 400)
        self.assertIn("e-mail", response.data["detail"])
        self.assertFalse(Recharge.objects.filter(meter=self.meter).exists())

    def test_card_network_failure_debits_nothing(self):
        with patch("energy.payments._http_post_json", side_effect=OSError("getaddrinfo failed")):
            response = self.client.post("/api/payments/initiate/", {
                "provider": "flutterwave", "amount_cdf": 5000, "secret_code": TEST_PIN}, format="json")
        self.assertEqual(response.status_code, 502)
        self.assertIn("Aucun montant n'a été débité", response.data["detail"])
        self.assertFalse(Recharge.objects.filter(meter=self.meter, status=Recharge.STATUS_PENDING).exists())


class MobileMoneyOutageTests(SecurityBaseTest):
    def test_pawapay_network_failure_debits_nothing(self):
        # Cas réel du 4 décembre 2026 : DNS indisponible (« getaddrinfo failed »).
        with patch.dict(os.environ, {"PAWAPAY_SANDBOX_TOKEN": "jeton-de-test"}), \
                patch("energy.payments._http_post_json", side_effect=OSError("getaddrinfo failed")):
            response = self.client.post("/api/payments/initiate/", {
                "provider": "pawapay", "amount_cdf": 5000, "phone_number": "0993456789",
                "network": "ORANGE_COD", "secret_code": TEST_PIN}, format="json")
        self.assertEqual(response.status_code, 502)
        self.assertIn("ne répond pas", response.data["detail"])
        self.assertNotIn("getaddrinfo", response.data["detail"])  # aucun détail interne exposé
        self.assertFalse(Recharge.objects.filter(meter=self.meter, status=Recharge.STATUS_PENDING).exists())


class MobileMoneyRefusalTests(SecurityBaseTest):
    """Signalement du 9 décembre 2026 : « le paiement mobile money refuse, je ne sais pas pourquoi ».

    PawaPay répondait FAILED / PAYER_NOT_FOUND : en bac à sable, seuls ses numéros de test
    aboutissent. Le motif est désormais expliqué à l'abonné, avec le numéro de test à utiliser.
    """

    def test_refusal_reason_is_explained_with_the_sandbox_test_number(self):
        with patch.dict(os.environ, {"PAWAPAY_SANDBOX_TOKEN": "jeton-de-test", "PAWAPAY_ENV": "sandbox"}), \
                patch("energy.payments._http_post_json", return_value=(200, {"status": "ACCEPTED"})):
            response = self.client.post("/api/payments/initiate/", {
                "provider": "pawapay", "amount": 5000, "currency": "CDF", "phone_number": "0993456789",
                "network": "ORANGE_COD", "secret_code": TEST_PIN}, format="json")
        self.assertEqual(response.status_code, 202, response.data)
        deposit_id = response.data["deposit_id"]
        failed = {"depositId": deposit_id, "status": "FAILED", "amount": "5000", "currency": "CDF",
                  "payer": {"type": "MMO", "accountDetails": {"provider": "ORANGE_COD", "phoneNumber": "243993456789"}},
                  "failureReason": {"failureCode": "PAYER_NOT_FOUND",
                                    "failureMessage": "The customer does not have an account with the provider."}}
        with patch.dict(os.environ, {"PAWAPAY_SANDBOX_TOKEN": "jeton-de-test", "PAWAPAY_ENV": "sandbox"}), \
                patch("energy.payments._http_get_json", return_value=(200, {"status": "FOUND", "data": failed})):
            status_response = self.client.get(f"/api/payments/pawapay/status/{deposit_id}/")
        self.assertTrue(status_response.data["failed"])
        self.assertIn("n'a pas de compte mobile money", status_response.data["detail"])
        self.assertIn("243893456789", status_response.data["detail"])
        self.assertIn("Aucun montant n'a été débité", status_response.data["detail"])
        self.assertEqual(Recharge.objects.get(provider_reference=deposit_id).status, Recharge.STATUS_FAILED)

    def test_production_message_has_no_test_number(self):
        from .payments import pawapay_failure_message
        body = {"failureReason": {"failureCode": "INSUFFICIENT_BALANCE"}}
        with patch.dict(os.environ, {"PAWAPAY_ENV": "production"}):
            message = pawapay_failure_message(body, "ORANGE_COD")
        self.assertIn("Solde mobile money insuffisant", message)
        self.assertNotIn("2438", message)


class ChosenAmountTests(SecurityBaseTest):
    """Le montant choisi par l'abonné est exactement celui demandé au prestataire ET crédité.

    Signalement du 5 décembre 2026 : « j'ai choisi 5 000 FC mais 20 000 FC / 8 kWh ont été
    crédités ». Enquête : PawaPay confirme que la recharge n° 20 était un dépôt DEMANDÉ de
    20 000 CDF ; ces tests verrouillent toute la chaîne côté serveur.
    """

    def initiate(self, amount, currency="CDF", network="ORANGE_COD"):
        with patch.dict(os.environ, {"PAWAPAY_SANDBOX_TOKEN": "jeton-de-test"}), \
                patch("energy.payments._http_post_json", return_value=(200, {"status": "ACCEPTED"})) as post:
            response = self.client.post("/api/payments/initiate/", {
                "provider": "pawapay", "amount": amount, "currency": currency, "phone_number": "0993456789",
                "network": network, "secret_code": TEST_PIN}, format="json")
        return response, post

    def start_deposit(self, amount, currency="CDF"):
        response, post = self.initiate(amount, currency)
        self.assertEqual(response.status_code, 202, response.data)
        return Recharge.objects.get(provider_reference=response.data["deposit_id"]), post.call_args.args[2]

    def confirm(self, recharge, paid, currency="CDF"):
        from .payments import settle_pawapay_deposit
        return settle_pawapay_deposit(recharge, {"status": "COMPLETED", "depositId": recharge.provider_reference,
                                                 "amount": f"{float(paid):.2f}", "currency": currency})

    def test_5000_fc_asks_pawapay_for_5000_and_credits_2_kwh(self):
        recharge, sent = self.start_deposit(5000)
        self.assertEqual(sent["amount"], "5000")        # demandé au prestataire
        self.assertEqual(sent["currency"], "CDF")
        self.assertEqual(recharge.energy_kwh, 8)          # 5 000 FC ÷ 625 FC/kWh
        self.assertEqual(self.confirm(recharge, 5000), "APPLIED")
        self.meter.refresh_from_db()
        self.assertAlmostEqual(float(self.meter.balance_kwh), 18.42 + 8, places=3)

    def test_a_larger_confirmed_amount_never_credits_more_than_chosen(self):
        recharge, _ = self.start_deposit(5000)
        self.assertEqual(self.confirm(recharge, 20000), "APPLIED")
        self.meter.refresh_from_db()
        self.assertAlmostEqual(float(self.meter.balance_kwh), 18.42 + 8, places=3)  # 8 kWh, jamais 32

    def test_a_smaller_confirmed_amount_credits_nothing(self):
        recharge, _ = self.start_deposit(20000)
        self.assertEqual(self.confirm(recharge, 5000), "MISMATCH")
        self.meter.refresh_from_db()
        self.assertAlmostEqual(float(self.meter.balance_kwh), 18.42, places=3)

    def test_paying_in_dollars_asks_for_dollars_and_credits_the_same_energy(self):
        recharge, sent = self.start_deposit("2", "USD")
        self.assertEqual((sent["amount"], sent["currency"]), ("2.00", "USD"))
        self.assertEqual(recharge.energy_kwh, 8)                       # 2 US$ = 5 000 FC = 8 kWh
        self.assertEqual((recharge.amount, recharge.currency), (2, "USD"))
        self.assertEqual(self.confirm(recharge, 2, "USD"), "APPLIED")
        recharge.refresh_from_db()
        self.assertEqual((recharge.paid_amount, recharge.paid_currency), (2, "USD"))
        self.meter.refresh_from_db()
        self.assertAlmostEqual(float(self.meter.balance_kwh), 18.42 + 8, places=3)

    def test_chosen_and_confirmed_amounts_are_kept_even_when_they_differ(self):
        recharge, _ = self.start_deposit(5000)
        self.confirm(recharge, 20000)
        recharge.refresh_from_db()
        self.assertEqual((recharge.amount, recharge.currency), (5000, "CDF"))
        self.assertEqual((recharge.paid_amount, recharge.paid_currency), (20000, "CDF"))

    def test_network_limits_are_checked_before_calling_the_operator(self):
        too_small, post = self.initiate(300, "CDF", "VODACOM_MPESA_COD")       # M-Pesa : 500 FC minimum
        self.assertEqual(too_small.status_code, 400)
        self.assertIn("Vodacom accepte de 500 FC", str(too_small.data))
        post.assert_not_called()
        self.assertEqual(self.initiate("2.50", "CDF")[0].status_code, 400)    # pas de centimes en FC
        self.assertEqual(self.initiate("0.05", "USD")[0].status_code, 400)    # sous le minimum US$
        self.assertEqual(self.initiate("2.50", "USD")[0].status_code, 202)    # centimes acceptés en US$
        self.assertFalse(Recharge.objects.filter(meter=self.meter, amount=300).exists())

    def test_history_and_receipt_show_the_amount_paid(self):
        from .services import generate_receipt_pdf
        recharge, _ = self.start_deposit(5000)
        self.confirm(recharge, 5000)
        row = self.client.get("/api/dashboard/").data["recharges"][0]
        self.assertEqual((row["amount"], row["currency"], row["energy_kwh"]), (5000.0, "CDF", 8.0))
        self.assertEqual((row["paid_amount"], row["paid_currency"]), (5000.0, "CDF"))
        recharge.refresh_from_db()
        pdf = generate_receipt_pdf(recharge, self.meter, "Amani Kambale")
        self.assertGreater(len(pdf), 500)

    def test_old_clients_sending_amount_cdf_still_work(self):
        with patch.dict(os.environ, {"PAWAPAY_SANDBOX_TOKEN": "jeton-de-test"}), \
                patch("energy.payments._http_post_json", return_value=(200, {"status": "ACCEPTED"})):
            response = self.client.post("/api/payments/initiate/", {
                "provider": "pawapay", "amount_cdf": 5000, "phone_number": "0993456789",
                "network": "ORANGE_COD", "secret_code": TEST_PIN}, format="json")
        self.assertEqual((response.status_code, response.data["amount"], response.data["currency"]), (202, 5000.0, "CDF"))


class CardCurrencyTests(SecurityBaseTest):
    """Carte (Flutterwave) : toujours débitée en US$, que l'abonné ait choisi des FC ou des US$."""

    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, CARD_ENV)
        env.start()
        self.addCleanup(env.stop)

    def pay(self, amount, currency):
        with patch("energy.payments._http_post_json", return_value=CHECKOUT_OK) as post:
            response = self.client.post("/api/payments/initiate/", {
                "provider": "flutterwave", "amount": amount, "currency": currency, "secret_code": TEST_PIN}, format="json")
        self.assertEqual(response.status_code, 202, response.data)
        return response.data, post.call_args.args[2]

    def test_card_in_dollars_charges_the_dollar_amount(self):
        body, sent = self.pay("5", "USD")
        self.assertEqual((sent["amount"], sent["currency"]), ("5.00", "USD"))
        self.assertEqual((body["amount"], body["currency"], body["energy_kwh"]), (5.0, "USD", 20.0))

    def test_card_with_an_amount_in_francs_is_charged_in_dollars(self):
        body, sent = self.pay("5000", "CDF")
        self.assertEqual((sent["amount"], sent["currency"]), ("2.00", "USD"))   # 5 000 FC ÷ 2 500
        self.assertEqual((body["amount"], body["currency"], body["energy_kwh"]), (5000.0, "CDF", 8.0))


class PendingRechargeSweepTests(SecurityBaseTest):
    """Recharges abandonnées : relues chez PawaPay, puis classées échouées après 24 h."""

    def pending(self, reference, hours_ago):
        from datetime import timedelta

        from django.utils import timezone
        recharge = Recharge.objects.create(meter=self.meter, source=Recharge.SOURCE_APP, energy_kwh=2,
                                           status=Recharge.STATUS_PENDING, provider_reference=reference,
                                           amount=5000, currency="CDF")
        Recharge.objects.filter(pk=recharge.pk).update(synced_at=timezone.now() - timedelta(hours=hours_ago))
        return recharge

    def sweep(self, response=None, error=None):
        from .payments import sweep_pending_recharges
        kwargs = {"side_effect": error} if error else {"return_value": response}
        with patch.dict(os.environ, {"PAWAPAY_SANDBOX_TOKEN": "jeton-de-test"}),                 patch("energy.payments._http_get_json", **kwargs):
            return sweep_pending_recharges()

    def test_completed_deposit_found_by_the_sweep_is_credited_once(self):
        recharge = self.pending("11111111-1111-4111-8111-111111111111", hours_ago=1)
        self.meter.refresh_from_db()
        before = self.meter.balance_kwh
        paid = {"depositId": recharge.provider_reference, "status": "COMPLETED", "amount": "5000", "currency": "CDF"}
        self.assertEqual(self.sweep((200, {"data": paid}))["applied"], 1)
        self.assertEqual(self.sweep((200, {"data": paid}))["applied"], 0)  # déjà appliquée : rien à refaire
        recharge.refresh_from_db()
        self.meter.refresh_from_db()
        self.assertEqual(recharge.status, Recharge.STATUS_APPLIED)
        self.assertEqual(self.meter.balance_kwh, before + 2)

    def test_abandoned_payment_fails_after_24_hours_but_not_before(self):
        young = self.pending("22222222-2222-4222-8222-222222222222", hours_ago=2)
        old = self.pending("33333333-3333-4333-8333-333333333333", hours_ago=25)
        card = self.pending("VSE-VSF-000001-abcdef123456", hours_ago=25)
        summary = self.sweep((200, {"data": {"status": "ACCEPTED"}}))
        self.assertEqual(summary["expired"], 2)
        for recharge, expected in ((young, "PENDING"), (old, "FAILED"), (card, "FAILED")):
            recharge.refresh_from_db()
            self.assertEqual(recharge.status, expected)

    def test_unreachable_provider_never_fails_a_recharge(self):
        old = self.pending("44444444-4444-4444-8444-444444444444", hours_ago=30)
        self.assertEqual(self.sweep(error=OSError("réseau coupé"))["expired"], 0)
        old.refresh_from_db()
        self.assertEqual(old.status, Recharge.STATUS_PENDING)
