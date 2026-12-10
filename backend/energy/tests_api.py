"""Audit de l'API REST : rôles, jetons, erreurs uniformes, validation serveur, transactions.

- un jeton n'ouvre que l'espace de SON rôle (abonné, revendeur, administrateur) ;
- un jeton signé pour un compte inconnu est refusé et ne crée aucun compte ;
- toute erreur est du JSON avec un ``detail`` lisible, sans détail interne ;
- les données sont validées par des serializers (bornes, formats, cohérence) ;
- les contraintes d'unicité tranchent les inscriptions simultanées.
"""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import jwt
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .accounts import issue_admin_token, issue_reseller_tokens, issue_subscriber_tokens, reseller_user, set_secret, subscriber_user

RESELLER_SECRET = "Rev#2026"
from .authentication import jwt_secret
from .models import Alert, BudgetSetting, EnergyPlan, Meter, Recharge, Reseller, Sector, Subscriber
from .services import issue_manual_token
from .tests import METER_CODE, TEST_PIN


def bearer(token: str) -> APIClient:
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


class ApiTestBase(TestCase):
    def setUp(self):
        cache.clear()
        self.sector = Sector.objects.create(name="Goma — Himbi", territory="Goma")
        self.meter = Meter.objects.create(meter_id="VSF-API-001", sector=self.sector, subscriber_code=METER_CODE,
                                          device_status="ONLINE", balance_kwh=Decimal("12"))
        self.account = Subscriber.objects.create(meter=self.meter, meter_code=METER_CODE, first_name="Amani",
                                                 last_name="Kambale", whatsapp_phone="+243990000001",
                                                 whatsapp_phone_2="+243990000002", secret_hash=make_password(TEST_PIN))
        self.user = subscriber_user(self.meter)
        access, _ = issue_subscriber_tokens(self.user, self.meter)
        self.subscriber = bearer(access)
        self.reseller = Reseller.objects.get(reseller_code="REV-DEMO01")
        reseller_user(self.reseller)
        set_secret(self.reseller, RESELLER_SECRET)  # chaque vente redemande le code secret
        self.reseller.save()
        access, _ = issue_reseller_tokens(self.reseller)
        self.reseller_client = bearer(access)
        self.admin_user = User.objects.create_user(username="chef", password="mot-de-passe-solide", is_staff=True)
        self.admin = bearer(issue_admin_token(self.admin_user))


class RoleIsolationTests(ApiTestBase):
    def test_each_token_only_opens_its_own_space(self):
        self.assertEqual(self.subscriber.get("/api/dashboard/").status_code, 200)
        self.assertEqual(self.reseller_client.get("/api/reseller/me/").status_code, 200)
        self.assertEqual(self.admin.get("/api/admin/overview/").status_code, 200)

        for client in (self.reseller_client, self.admin):
            self.assertEqual(client.get("/api/dashboard/").status_code, 403)
            self.assertEqual(client.post("/api/budget/", {"limit_kwh": 5}, format="json").status_code, 403)
        for client in (self.subscriber, self.admin):
            self.assertEqual(client.get("/api/reseller/me/").status_code, 403)
        for client in (self.subscriber, self.reseller_client):
            self.assertEqual(client.get("/api/admin/overview/").status_code, 403)
            self.assertEqual(client.get("/api/admin/resellers/").status_code, 403)
            self.assertEqual(client.get("/api/admin/notifications/").status_code, 403)
            self.assertEqual(client.get("/api/admin/broadcasts/").status_code, 403)

    def test_role_claim_is_enforced_even_for_the_right_account(self):
        # Jeton signé pour le compte de l'abonné, mais émis comme « revendeur » : refusé.
        now = timezone.now()
        forged = jwt.encode({"sub": self.user.username, "domain_role": "revendeur", "exp": now + timedelta(hours=1)},
                            jwt_secret(), algorithm="HS256")
        self.assertEqual(bearer(forged).get("/api/dashboard/").status_code, 403)

    def test_token_for_unknown_account_is_refused_without_creating_it(self):
        now = timezone.now()
        token = jwt.encode({"sub": "inconnu", "domain_role": "abonné", "exp": now + timedelta(hours=1)},
                           jwt_secret(), algorithm="HS256")
        response = bearer(token).get("/api/dashboard/")
        self.assertEqual(response.status_code, 401)
        self.assertFalse(User.objects.filter(username="inconnu").exists())

    def test_session_cookie_authentication_is_not_accepted(self):
        client = APIClient()
        client.force_login(self.admin_user)  # session Django valide, sans jeton
        self.assertEqual(client.get("/api/admin/overview/").status_code, 401)

    def test_news_writes_are_admin_only_before_any_validation(self):
        # Un abonné reçoit 403 (et non une erreur de validation qui révélerait le format attendu).
        self.assertEqual(self.subscriber.post("/api/news/", {}, format="json").status_code, 403)
        created = self.admin.post("/api/news/", {"title": "Coupure", "summary": "Travaux", "category": "Réseau",
                                                 "territory": "Goma", "is_published": True}, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(APIClient().get("/api/news/").status_code, 200)  # lecture publique


class ErrorFormatTests(ApiTestBase):
    def test_validation_errors_carry_detail_and_field_errors(self):
        response = self.subscriber.post("/api/budget/", {"limit_kwh": "abc"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("limit_kwh", response.data)
        self.assertEqual(response.data["detail"], response.data["limit_kwh"][0])

    def test_percentage_messages_are_rendered(self):
        response = self.subscriber.post("/api/budget/", {"limit_kwh": 10, "warning_percentage": 150}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["detail"], "Seuil d'avertissement hors limites (1 à 100 %).")

    def test_unknown_api_route_answers_json_404(self):
        for url in ("/api/route-inconnue/", "/api/receipts/abc/"):
            response = self.subscriber.get(url)
            self.assertEqual(response.status_code, 404, url)
            self.assertEqual(response["Content-Type"], "application/json")
            self.assertIn("detail", response.json())

    def test_unexpected_error_is_json_without_internal_detail_and_rolls_back(self):
        def explode(meter, *args, **kwargs):
            raise RuntimeError("secret interne : chaîne de connexion")

        with patch("energy.views.detect_anomalies", side_effect=explode), self.assertLogs("energy.api", "ERROR"):
            response = self.subscriber.post("/api/budget/", {"limit_kwh": 9}, format="json")
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["code"], "server_error")
        self.assertNotIn("secret interne", response.content.decode())
        # Le plafond écrit avant l'erreur a été annulé avec la transaction.
        self.assertFalse(BudgetSetting.objects.filter(meter=self.meter).exists())


class ServerValidationTests(ApiTestBase):
    def test_assistant_question_is_bounded(self):
        self.assertEqual(self.subscriber.post("/api/assistant/", {"question": "x" * 1001}, format="json").status_code, 400)
        self.assertEqual(self.subscriber.post("/api/assistant/", {"question": " "}, format="json").status_code, 400)
        self.assertEqual(self.subscriber.post("/api/assistant/", {"question": "Mon solde ?"}, format="json").status_code, 200)

    def test_payment_amount_is_bounded(self):
        response = self.subscriber.post("/api/payments/initiate/", {"provider": "flutterwave", "amount_cdf": 9_000_000,
                                                                    "secret_code": TEST_PIN}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("amount_cdf", response.data)

    def test_manual_token_energy_is_bounded(self):
        response = self.admin.post("/api/recharges/manual/issue/", {"meter_id": self.meter.meter_id, "energy_kwh": 50_000},
                                   format="json")
        self.assertEqual(response.status_code, 400)

    def test_profile_refuses_the_same_number_twice_and_an_empty_main_number(self):
        same = self.subscriber.post("/api/profile/", {"phone": "0993 456 789", "phone_2": "+243993456789"}, format="json")
        self.assertEqual(same.status_code, 400)
        self.assertIn("phone_2", same.data)
        clash = self.subscriber.post("/api/profile/", {"phone_2": "+243990000001"}, format="json")
        self.assertEqual(clash.status_code, 400)
        empty = self.subscriber.post("/api/profile/", {"phone": ""}, format="json")
        self.assertEqual(empty.status_code, 400)
        ok = self.subscriber.post("/api/profile/", {"phone": "0993 456 789"}, format="json")
        self.assertEqual(ok.status_code, 200)
        self.account.refresh_from_db()
        self.meter.refresh_from_db()
        self.assertEqual(self.account.whatsapp_phone, "+243993456789")
        self.assertEqual(self.meter.subscriber_phone, "+243993456789")

    def test_energy_plan_flags_and_hours_are_validated(self):
        plan = EnergyPlan.objects.create(meter=self.meter, mode=EnergyPlan.MODE_DAILY, target_kwh=Decimal("5"))
        url = f"/api/energy-plans/{plan.id}/"
        # Avant : une valeur inconnue désactivait silencieusement le programme.
        self.assertEqual(self.subscriber.patch(url, {"is_active": "peut-être"}, format="json").status_code, 400)
        plan.refresh_from_db()
        self.assertTrue(plan.is_active)
        window = self.subscriber.patch(url, {"mode": "window", "start_hour": 18, "end_hour": 22}, format="json")
        self.assertEqual(window.status_code, 200, window.data)
        self.assertEqual(self.subscriber.patch(url, {"end_hour": 10}, format="json").status_code, 400)
        self.assertEqual(self.subscriber.patch("/api/energy-plans/abc/", {}, format="json").status_code, 404)

    def test_consumption_query_is_validated(self):
        self.assertEqual(self.subscriber.get("/api/consumption/?period=semaine").status_code, 400)
        self.assertEqual(self.subscriber.get("/api/consumption/?period=custom&from=2026-12-10&to=2026-12-01").status_code, 400)
        self.assertEqual(self.subscriber.get("/api/consumption/?period=custom&from=2026-01-01&to=2026-12-01").status_code, 400)
        response = self.subscriber.get("/api/consumption/?period=custom&from=2026-11-01&to=2026-11-07")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["points"]), 7)

    def test_broadcast_action_is_validated(self):
        draft = self.admin.post("/api/admin/broadcasts/", {"kind": "MAINTENANCE", "raw_input": "travaux poste Himbi demain 9h-12h"},
                                format="json")
        self.assertEqual(draft.status_code, 201, draft.data)
        url = f"/api/admin/broadcasts/{draft.data['id']}/action/"
        self.assertEqual(self.admin.post(url, {"action": "supprimer"}, format="json").status_code, 400)
        self.assertEqual(self.admin.post(url, {"action": "publish"}, format="json").status_code, 200)
        self.assertEqual(self.admin.post(url, {"action": "publish"}, format="json").status_code, 409)


class TransactionTests(ApiTestBase):
    def test_token_sequences_stay_unique_per_meter(self):
        sequences = [issue_manual_token(self.meter, Decimal("1"))[1]["sequence"] for _ in range(3)]
        self.assertEqual(sequences, [1, 2, 3])

    def test_reseller_phone_is_unique_in_database(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Reseller.objects.create(reseller_code="REV-COPIE1", username="reseller-REV-COPIE1",
                                    last_name="Copie", first_name="Test", phone=self.reseller.phone,
                                    business_name="Copie", business_doc_type="RCCM", business_doc_number="X",
                                    shop_city="Goma", sales_zone="Goma")

    def test_deleting_a_plan_removes_its_alerts_together(self):
        plan = EnergyPlan.objects.create(meter=self.meter, mode=EnergyPlan.MODE_DAILY, target_kwh=Decimal("5"))
        Alert.objects.create(meter=self.meter, kind=f"PLAN_QUOTA_DEPASSE_{plan.id}", severity="WARNING", message="x")
        self.assertEqual(self.subscriber.delete(f"/api/energy-plans/{plan.id}/").status_code, 204)
        self.assertFalse(Alert.objects.filter(kind=f"PLAN_QUOTA_DEPASSE_{plan.id}").exists())

    def test_receipt_only_for_applied_recharges(self):
        pending = Recharge.objects.create(meter=self.meter, source=Recharge.SOURCE_APP, energy_kwh=Decimal("2"),
                                          status=Recharge.STATUS_PENDING, provider_reference="ref-attente")
        self.assertEqual(self.subscriber.get(f"/api/receipts/{pending.id}/").status_code, 404)
