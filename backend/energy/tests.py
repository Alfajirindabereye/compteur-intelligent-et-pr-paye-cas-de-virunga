import hashlib
import hmac
import json
import os
import uuid
from datetime import datetime, timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zoneinfo import ZoneInfo

from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
from django.conf import settings
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase

from django.utils import timezone
from rest_framework.test import APIClient

from config.asgi import application
from config.urls import frontend_file
from .models import Alert, AuthSession, EnergyPlan, Meter, NewsArticle, PaymentEvent, Recharge, RelayCommand, Sector, Subscriber, Telemetry
from .serializers import TelemetryPayloadSerializer
from .assistant import local_answer, run_tool, system_prompt
from .services import (
    consumption_between,
    energy_plan_status,
    evaluate_energy_plans,
)

IOT_SECRET = "test-secret"


def make_payload(**overrides):
    payload = {
        "message_id": str(uuid.uuid4()),
        "meter_id": "VSF-000001",
        "device_timestamp": timezone.now().isoformat(),
        "voltage": 220.4,
        "current": 2.31,
        "power": 508.2,
        "energy_consumed": 10.0,
        "balance_kwh": 18.42,
        "relay_status": True,
        "signal_strength": 76,
        "device_status": "ONLINE",
        "firmware_version": "1.0.0",
    }
    payload.update(overrides)
    return payload


TEST_PIN = "Kiv@2580"
METER_CODE = "12345678901234567890"
LOGIN = {"last_name": "Kambale", "first_name": "Amani", "secret_code": TEST_PIN}


def encode_payload(payload) -> bytes:
    """Octets envoyés par le compteur (format libre : seul l'octet signé fait foi)."""
    return json.dumps(payload, default=str).encode()


def signed_headers(body: bytes, secret=IOT_SECRET):
    """Signe le corps BRUT, exactement tel qu'il est envoyé (contrat HMAC)."""
    signature = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return {"HTTP_X_VIRUNGA_SIGNATURE": signature}


class EnergyApiIntegrationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="subscriber")
        self.admin = User.objects.create_user(username="administrator", is_staff=True)
        self.sector = Sector.objects.create(name="Goma — Karisimbi", territory="Goma")
        self.meter = Meter.objects.create(
            meter_id="VSF-000001",
            sector=self.sector,
            owner_open_id="subscriber",
            device_status="ONLINE",
            balance_kwh=18.42,
            subscriber_code="12345678901234567890",
            subscriber_first_name="Amani",
            subscriber_last_name="Kambale",
        )
        # Profil abonné activé (PIN haché) : seule voie de connexion.
        self.account = Subscriber.objects.create(
            meter=self.meter, meter_code=METER_CODE, first_name="Amani", last_name="Kambale",
            email="", whatsapp_phone="", secret_hash=make_password(TEST_PIN),
        )
        self.client = APIClient()
        # Le crédit de référence et les compteurs de limitation vivent en cache : état neuf par test.
        from django.core.cache import cache
        cache.clear()

    def ingest(self, payload, secret=IOT_SECRET):
        body = encode_payload(payload)
        with patch.dict(os.environ, {"VIRUNGA_IOT_HMAC_SECRET": IOT_SECRET}):
            return APIClient().post("/api/iot/telemetry", body, content_type="application/json", **signed_headers(body, secret))

    def test_dashboard_endpoint_returns_contract(self):
        self.client.force_authenticate(self.user)
        response = self.client.get("/api/dashboard/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("meter", response.data)
        self.assertIn("balance", response.data)
        self.assertEqual(response.data["mode"], "PERSISTED")

    def test_consumption_breakdown_helpers_are_deterministic(self):
        from datetime import datetime, timedelta, timezone as dt_timezone
        from decimal import Decimal

        from .models import Telemetry
        from .consumption import daily_consumption_breakdown, weekly_consumption_breakdown

        # On gèle l'heure pour rendre l'agrégation par jour calendaire déterministe
        # (sinon la répartition des 8 relevés entre 2 jours change au fil de la journée).
        frozen = datetime(2026, 8, 25, 18, 0, 0, tzinfo=dt_timezone.utc)
        with patch("django.utils.timezone.now", return_value=frozen):
            now = frozen
            rows = []
            energy = 10.0
            for hours_ago in (32, 30, 28, 26, 8, 6, 4, 2):
                energy += 1.0
                rows.append(Telemetry(
                    meter=self.meter, message_id=str(uuid.uuid4()),
                    applied_at=now - timedelta(hours=hours_ago),
                    voltage_v=Decimal("220"), current_a=Decimal("2"), power_w=Decimal("500"),
                    energy_kwh=Decimal(str(energy)), balance_kwh=Decimal("18.42"),
                    relay_status="ON", signal_gsm=70,
                ))

            # Camembert journalier : 4 périodes, aucune valeur inventée, somme cohérente.
            hourly = [{"label": point.applied_at.strftime("%H:%M"), "kwh": 1.0} for point in rows[-4:]]
            daily = daily_consumption_breakdown(hourly)
            self.assertEqual([entry["label"] for entry in daily], ["Nuit", "Matin", "Après-midi", "Soirée"])
            self.assertEqual(sum(entry["kwh"] for entry in daily), 4.0)

            # Camembert hebdomadaire : 7 jours calendaires, jours sans relevé à 0 kWh.
            # Avec l'heure gelée (18:00), les 4 anciens relevés tombent la veille et les 4
            # récents le jour même → 2 jours, chacun (max−min) = 3.0 → total 6.0, stable.
            weekly = weekly_consumption_breakdown(rows)
            self.assertEqual(len(weekly), 7)
            self.assertEqual([entry["label"] for entry in weekly],
                             ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"][(now - timedelta(days=6)).date().weekday():] +
                             ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"][:(now - timedelta(days=6)).date().weekday()])
            self.assertEqual(sum(entry["kwh"] for entry in weekly), 6.0)
            self.assertTrue(all(entry["kwh"] >= 0 for entry in weekly))

    def test_dashboard_returns_daily_and_weekly_consumption_breakdown(self):
        from datetime import datetime, timedelta, timezone as dt_timezone
        from decimal import Decimal

        from .models import Telemetry

        frozen = datetime(2026, 8, 25, 18, 0, 0, tzinfo=dt_timezone.utc)
        with patch("django.utils.timezone.now", return_value=frozen):
            now = frozen
            rows = []
            energy = 10.0
            for hours_ago in (32, 30, 28, 26, 8, 6, 4, 2):
                energy += 1.0
                rows.append(Telemetry(
                    meter=self.meter, message_id=str(uuid.uuid4()),
                    applied_at=now - timedelta(hours=hours_ago),
                    voltage_v=Decimal("220"), current_a=Decimal("2"), power_w=Decimal("500"),
                    energy_kwh=Decimal(str(energy)), balance_kwh=Decimal("18.42"),
                    relay_status="ON", signal_gsm=70,
                ))
            Telemetry.objects.bulk_create(rows)

            self.client.force_authenticate(self.user)
            response = self.client.get("/api/dashboard/")
            self.assertEqual(response.status_code, 200)
            daily = response.data["consumption_daily"]
            self.assertEqual([entry["label"] for entry in daily], ["Nuit", "Matin", "Après-midi", "Soirée"])
            # La somme du camembert journalier égale la somme du profil horaire (24 h).
            self.assertAlmostEqual(sum(entry["kwh"] for entry in daily), sum(entry["kwh"] for entry in response.data["consumption"]), places=3)
            weekly = response.data["consumption_weekly"]
            self.assertEqual(len(weekly), 7)
            # Heure gelée 18:00 → fenêtre 24h = les 4 relevés récents (somme 3.0),
            # semaine = 4 relevés veille + 4 relevés jour (max−min = 3.0+3.0 = 6.0).
            self.assertEqual(sum(entry["kwh"] for entry in weekly), round(sum(entry["kwh"] for entry in daily), 3) + 3.0)

    def test_subscriber_login_with_pin_issues_access_token_and_cookie(self):
        response = self.client.post("/api/auth/subscriber/login/", LOGIN, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertIn("access_token", response.data)
        # Le refresh token ne circule QUE dans le cookie HTTP-only.
        self.assertNotIn("refresh_token", response.data)
        self.assertIn("vse_refresh", response.cookies)
        self.assertTrue(response.cookies["vse_refresh"]["httponly"])
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access_token']}")
        dashboard = self.client.get("/api/dashboard/")
        self.assertEqual(dashboard.status_code, 200)
        self.assertEqual(dashboard.data["meter"]["id"], self.meter.meter_id)

    def test_pin_is_stored_hashed_never_in_clear(self):
        from django.test import override_settings

        from .accounts import set_secret

        # Hacheur réel (les autres tests utilisent un hacheur rapide, cf. settings TESTING).
        with override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.PBKDF2PasswordHasher"]):
            set_secret(self.account, TEST_PIN)
            self.account.save()
        self.account.refresh_from_db()
        self.assertNotIn(TEST_PIN, self.account.secret_hash)
        self.assertTrue(self.account.secret_hash.startswith("pbkdf2_sha256$"))

    def test_login_never_rewrites_the_profile(self):
        # Avant : envoyer email/téléphone au login détournait les alertes vers l'intrus.
        response = self.client.post("/api/auth/subscriber/login/",
                                    {**LOGIN, "email": "intrus@example.com", "phone": "+243990000000"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.meter.refresh_from_db()
        self.assertEqual(self.meter.subscriber_email, "")
        self.assertEqual(self.meter.subscriber_phone, "")

    def test_wrong_pin_is_neutral_then_locks_after_five(self):
        for _ in range(4):
            response = self.client.post("/api/auth/subscriber/login/", {**LOGIN, "secret_code": "Bad#9999"}, format="json")
            self.assertEqual(response.status_code, 401)
            # Connexion : message neutre, sans nombre d'essais (il trahirait que le compte existe).
            self.assertEqual(response.data["detail"], "Identifiants incorrects.")
            self.assertNotIn("remaining_attempts", response.data)
        locked = self.client.post("/api/auth/subscriber/login/", {**LOGIN, "secret_code": "Bad#9999"}, format="json")
        self.assertEqual(locked.status_code, 423)
        self.assertEqual(locked.data["code"], "secret_locked")
        # Même le BON PIN est refusé pendant le verrouillage.
        still = self.client.post("/api/auth/subscriber/login/", LOGIN, format="json")
        self.assertEqual(still.status_code, 423)
        # Fin du verrouillage (15 min) : le bon PIN passe et remet le compteur à zéro.
        with patch("django.utils.timezone.now", return_value=timezone.now() + timedelta(minutes=16)):
            unlocked = self.client.post("/api/auth/subscriber/login/", LOGIN, format="json")
        self.assertEqual(unlocked.status_code, 200)
        self.account.refresh_from_db()
        self.assertEqual(self.account.failed_secret_attempts, 0)

    def test_login_is_rate_limited_per_client(self):
        # Noms tous différents : on mesure la limite de débit, pas le blocage d'un nom.
        statuses = [self.client.post("/api/auth/subscriber/login/", {"last_name": f"Inconnu{i}", "first_name": "Personne", "secret_code": "Xy#13579"}, format="json").status_code
                    for i in range(11)]
        self.assertEqual(statuses[:10], [401] * 10)
        self.assertEqual(statuses[10], 429)

    def test_unknown_code_and_wrong_pin_share_the_same_message(self):
        unknown = self.client.post("/api/auth/subscriber/login/", {**LOGIN, "last_name": "Inconnu"}, format="json")
        wrong = self.client.post("/api/auth/subscriber/login/", {**LOGIN, "secret_code": "Bad#9999"}, format="json")
        self.assertEqual(unknown.status_code, 401)
        self.assertEqual(wrong.status_code, 401)
        self.assertEqual(unknown.data, wrong.data)
        self.assertEqual(unknown.data["detail"], "Identifiants incorrects.")

    def test_login_rejects_malformed_pin(self):
        for payload in ({**LOGIN, "secret_code": "12"}, {**LOGIN, "first_name": ""}, {"secret_code": TEST_PIN}):
            response = self.client.post("/api/auth/subscriber/login/", payload, format="json")
            self.assertEqual(response.status_code, 400, payload)

    def test_refresh_works_from_cookie_for_auto_login(self):
        self.client.post("/api/auth/subscriber/login/", LOGIN, format="json")
        response = self.client.post("/api/auth/token/refresh/", {}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertIn("access_token", response.data)
        self.assertEqual(response.data["subscriber"]["meter_id"], self.meter.meter_id)

    def test_refresh_without_token_or_cookie_is_rejected(self):
        response = self.client.post("/api/auth/token/refresh/", {}, format="json")
        self.assertEqual(response.status_code, 401)

    def test_logout_revokes_the_refresh_token(self):
        self.client.post("/api/auth/subscriber/login/", LOGIN, format="json")
        stolen = self.client.cookies["vse_refresh"].value
        response = self.client.post("/api/auth/subscriber/logout/", {}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.cookies["vse_refresh"].value, "")
        # Une copie du refresh token (volée avant la déconnexion) ne rouvre plus la session.
        replay = APIClient().post("/api/auth/token/refresh/", {"refresh_token": stolen}, format="json")
        self.assertEqual(replay.status_code, 401)

    def test_refresh_token_rotates_and_old_one_dies_after_grace(self):
        self.client.post("/api/auth/subscriber/login/", LOGIN, format="json")
        first = self.client.cookies["vse_refresh"].value
        response = self.client.post("/api/auth/token/refresh/", {}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(self.client.cookies["vse_refresh"].value, first)
        # Deux onglets qui rafraîchissent en même temps : toléré dans le délai de grâce.
        self.assertEqual(APIClient().post("/api/auth/token/refresh/", {"refresh_token": first}, format="json").status_code, 200)
        # Rejeu tardif = vol probable : refusé, et toutes les sessions de l'abonné tombent.
        with patch("django.utils.timezone.now", return_value=timezone.now() + timedelta(minutes=5)):
            late = APIClient().post("/api/auth/token/refresh/", {"refresh_token": first}, format="json")
        self.assertEqual(late.status_code, 401)
        self.assertFalse(AuthSession.objects.filter(username="meter-VSF-000001", revoked_at__isnull=True).exists())
        # Un access token n'est pas un refresh token.
        login = APIClient().post("/api/auth/subscriber/login/", LOGIN, format="json")
        rejected = APIClient().post("/api/auth/token/refresh/", {"refresh_token": login.data["access_token"]}, format="json")
        self.assertEqual(rejected.status_code, 401)

    def test_seeded_alfajiri_demo_subscriber_can_login_with_names_and_secret(self):
        # Les migrations ne donnent plus aucun code : sans « creer_demo », personne n'entre.
        demo = {"last_name": " alfajiri ", "first_name": "NDABEREYE", "secret_code": "Dem@2580"}
        self.assertEqual(self.client.post("/api/auth/subscriber/login/", demo, format="json").status_code, 401)
        for legacy in ("Vse@2026", "1234"):
            refused = self.client.post("/api/auth/subscriber/login/", {**demo, "secret_code": legacy}, format="json")
            self.assertEqual(refused.status_code, 401, legacy)
        with patch.dict(os.environ, {"VSE_DEMO_CODE_ABONNE": "Dem@2580"}):
            call_command("creer_demo", "--abonne", stdout=StringIO())
        # Accents, casse et espaces sont ignorés dans la recherche par nom.
        response = self.client.post("/api/auth/subscriber/login/", demo, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["subscriber"]["meter_id"], "VSF-DEMO-ALF-001")
        self.assertEqual(response.data["subscriber"]["last_name"], "ALFAJIRI")

    def test_relay_command_waits_for_signed_telemetry_acknowledgement(self):
        self.client.force_authenticate(self.user)
        command = self.client.post("/api/relay/commands/", {"desired_state": "OFF"}, format="json")
        self.assertEqual(command.status_code, 202)
        self.assertEqual(command.data["status"], "PENDING")
        self.assertTrue(RelayCommand.objects.filter(meter=self.meter, status="PENDING").exists())

        response = self.ingest(make_payload(relay_status=False))
        self.assertEqual(response.status_code, 202)
        command_record = RelayCommand.objects.get(uuid=command.data["id"])
        self.assertEqual(command_record.status, RelayCommand.APPLIED)
        self.assertIsNotNone(command_record.acknowledged_at)

    def test_auto_relay_cutoff_when_balance_empty(self):
        response = self.ingest(make_payload(balance_kwh=0.0, relay_status=True))
        self.assertEqual(response.status_code, 202)
        self.meter.refresh_from_db()
        self.assertEqual(self.meter.relay_status, "OFF")
        self.assertIsNotNone(response.data.get("relay_command"))
        self.assertEqual(response.data["relay_command"]["desired_state"], "OFF")

    def test_auto_relay_restore_after_recharge(self):
        self.ingest(make_payload(balance_kwh=0.0, relay_status=True))
        self.meter.refresh_from_db()
        self.assertEqual(self.meter.relay_status, "OFF")
        # Recharge suffisante -> rétablissement automatique
        response = self.ingest(make_payload(balance_kwh=20.0, relay_status=False))
        self.assertEqual(response.status_code, 202)
        self.meter.refresh_from_db()
        self.assertEqual(self.meter.relay_status, "ON")

    def test_recharge_survives_next_telemetry_and_is_delivered_once(self):
        # Le compteur rapporte son solde local (18.42) : il ignore encore la recharge serveur.
        from .services import apply_recharge
        recharge = apply_recharge(self.meter, "SAISIE_MANUELLE", 10, timezone.now())
        first = self.ingest(make_payload(balance_kwh=18.42))
        self.assertEqual(first.status_code, 202)
        self.assertEqual(first.data["credits"], [{"id": recharge.id, "energy_kwh": 10.0}])
        self.assertAlmostEqual(first.data["balance_kwh"], 28.42, places=2)
        # Réponse perdue : le compteur renvoie son solde inchangé, le crédit lui est proposé à nouveau.
        lost = self.ingest(make_payload(balance_kwh=18.41))
        self.assertEqual(lost.data["credits"], [{"id": recharge.id, "energy_kwh": 10.0}])
        self.meter.refresh_from_db()
        self.assertAlmostEqual(float(self.meter.balance_kwh), 28.41, places=2)
        # Le compteur a intégré le crédit et l'accuse : pas de second versement.
        acked = self.ingest(make_payload(balance_kwh=28.40, credit_acks=[recharge.id]))
        self.assertEqual(acked.data["credits"], [])
        self.assertEqual(acked.data["credit_kwh"], 0.0)
        self.meter.refresh_from_db()
        self.assertAlmostEqual(float(self.meter.balance_kwh), 28.40, places=2)
        recharge.refresh_from_db()
        self.assertIsNotNone(recharge.delivered_at)
        # Un accusé rejoué ou visant la recharge d'un autre compteur est sans effet.
        again = self.ingest(make_payload(balance_kwh=28.39, credit_acks=[recharge.id, 999999]))
        self.assertEqual(again.status_code, 202)
        self.meter.refresh_from_db()
        self.assertAlmostEqual(float(self.meter.balance_kwh), 28.39, places=2)

    def test_degressive_credit_alerts_fire_once_per_threshold_and_cycle(self):
        from .services import apply_recharge

        def kinds():
            return sorted(Alert.objects.filter(meter=self.meter, kind__startswith="CREDIT_SEUIL_").values_list("kind", flat=True))

        self.ingest(make_payload(balance_kwh=18.42))          # plein du cycle : 100 %
        self.assertEqual(kinds(), [])
        self.ingest(make_payload(balance_kwh=3.0))            # 16,3 % : encore au-dessus de 15 %
        self.assertEqual(kinds(), [])
        self.ingest(make_payload(balance_kwh=2.5))            # 13,6 % -> seuil 15
        self.assertEqual(kinds(), ["CREDIT_SEUIL_15"])
        self.ingest(make_payload(balance_kwh=2.4))            # toujours dans la tranche : pas de doublon
        self.assertEqual(kinds(), ["CREDIT_SEUIL_15"])
        self.ingest(make_payload(balance_kwh=1.7))            # 9,2 % -> seuil 10
        self.ingest(make_payload(balance_kwh=0.9))            # 4,9 % -> seuil 5
        self.ingest(make_payload(balance_kwh=0.5))            # 2,7 % -> seuil 3
        self.ingest(make_payload(balance_kwh=0.1))            # 0,5 % -> seuil 1
        self.ingest(make_payload(balance_kwh=0.05))
        self.assertEqual(kinds(), sorted(f"CREDIT_SEUIL_{t}" for t in (15, 10, 5, 3, 1)))
        severities = dict(Alert.objects.filter(meter=self.meter, kind__startswith="CREDIT_SEUIL_").values_list("kind", "severity"))
        self.assertEqual(severities["CREDIT_SEUIL_15"], "WARNING")
        self.assertEqual(severities["CREDIT_SEUIL_3"], "CRITICAL")

        # Nouvelle recharge = nouveau cycle : la référence repart du nouveau plein, les seuils se réarment.
        recharge = apply_recharge(self.meter, "SAISIE_MANUELLE", 10, timezone.now())
        self.ingest(make_payload(balance_kwh=10.05, credit_acks=[recharge.id]))
        self.assertEqual(len(kinds()), 5)
        self.ingest(make_payload(balance_kwh=1.2))            # 11,9 % du nouveau plein -> seuil 15 à nouveau
        self.assertEqual(kinds().count("CREDIT_SEUIL_15"), 2)

        self.client.force_authenticate(self.user)
        dashboard = self.client.get("/api/dashboard/").data
        self.assertEqual(dashboard["credit"]["threshold"], 15)
        self.assertEqual(dashboard["credit"]["thresholds"], [15, 10, 5, 3, 1])
        self.assertAlmostEqual(dashboard["credit"]["percent"], 11.9, places=1)

    def test_one_credit_alert_per_measure_the_most_severe_only(self):
        from .services import apply_recharge

        def kinds():
            return sorted(Alert.objects.filter(meter=self.meter, kind__startswith="CREDIT_SEUIL_").values_list("kind", flat=True))

        self.ingest(make_payload(balance_kwh=20.0))           # plein du cycle : 100 %
        # Une seule mesure franchit 15, 10 et 5 % (forte charge) : seule l'alerte 5 % part.
        response = self.ingest(make_payload(balance_kwh=0.9))  # 4,5 %
        self.assertEqual(response.status_code, 202)
        self.assertEqual(kinds(), ["CREDIT_SEUIL_5"])
        # Mesures suivantes : jamais de « 15 % » ni de « 10 % » en retard.
        self.ingest(make_payload(balance_kwh=0.85))
        self.assertEqual(kinds(), ["CREDIT_SEUIL_5"])
        self.ingest(make_payload(balance_kwh=0.5))            # 2,5 % -> seuil 3, à la mesure d'après
        self.assertEqual(kinds(), ["CREDIT_SEUIL_3", "CREDIT_SEUIL_5"])
        # Solde épuisé : l'alerte de coupure part tout de suite, sans « 1 % » en plus.
        self.ingest(make_payload(balance_kwh=0.0, relay_status=False))
        self.assertEqual(kinds(), ["CREDIT_SEUIL_3", "CREDIT_SEUIL_5"])
        self.assertTrue(Alert.objects.filter(meter=self.meter, kind="SOLDE_EPUISE").exists())

        # Nouveau cycle : les seuils se réarment, toujours une alerte à la fois.
        recharge = apply_recharge(self.meter, "SAISIE_MANUELLE", 10, timezone.now())
        self.ingest(make_payload(balance_kwh=10.0, credit_acks=[recharge.id]))
        self.ingest(make_payload(balance_kwh=0.9))            # 9 % : 15 et 10 franchis -> seule 10 %
        self.assertEqual(kinds().count("CREDIT_SEUIL_10"), 1)
        self.assertEqual(kinds().count("CREDIT_SEUIL_15"), 0)

    def test_credit_alert_is_pushed_by_email_sms_and_whatsapp(self):
        from django.core import mail
        from django.test import override_settings

        from energy import notifications

        self.meter.subscriber_email = "amani.kambale@example.com"
        self.meter.subscriber_phone = "0993 456 789"
        self.meter.save()
        twilio = {"TWILIO_ACCOUNT_SID": "ACtest", "TWILIO_AUTH_TOKEN": "secret", "TWILIO_SMS_FROM": "+15005550006", "TWILIO_WHATSAPP_FROM": "+14155238886",
                  "WHATSAPP_CLOUD_TOKEN": "", "WHATSAPP_PHONE_NUMBER_ID": ""}
        with override_settings(EMAIL_HOST_USER="alertes@gmail.com", EMAIL_HOST_PASSWORD="app-password"), \
                patch.dict(os.environ, twilio, clear=False), \
                patch.object(notifications, "_post", return_value=(201, {"sid": "SM1"})) as post:
            self.ingest(make_payload(balance_kwh=18.42))
            self.assertEqual(post.call_count, 0)              # au-dessus de 15 % : aucun envoi
            self.ingest(make_payload(balance_kwh=2.5))        # franchit 15 %
            self.assertEqual(len(mail.outbox), 1)
            self.assertEqual(mail.outbox[0].to, ["amani.kambale@example.com"])
            self.assertIn("seuil 15 %", mail.outbox[0].body)
            sent = [dict(item.split("=", 1) for item in call.args[2].decode().split("&")) for call in post.call_args_list]
            self.assertEqual(sorted(item["To"] for item in sent), ["%2B243993456789", "whatsapp%3A%2B243993456789"])
            self.ingest(make_payload(balance_kwh=2.4))        # même tranche : pas de nouvel envoi
            self.assertEqual(len(mail.outbox), 1)
            self.assertEqual(post.call_count, 2)

            # Meta Cloud API prioritaire quand elle est configurée
            with patch.dict(os.environ, {"WHATSAPP_CLOUD_TOKEN": "meta-token", "WHATSAPP_PHONE_NUMBER_ID": "1234"}, clear=False):
                self.ingest(make_payload(balance_kwh=1.7))    # franchit 10 %
            meta_calls = [call for call in post.call_args_list if "graph.facebook.com" in call.args[0]]
            self.assertEqual(len(meta_calls), 1)
            self.assertEqual(json.loads(meta_calls[0].args[2])["to"], "243993456789")

    def test_unconfigured_channels_are_reported_never_faked(self):
        from energy import notifications
        from django.test import override_settings

        self.meter.subscriber_phone = "0993456789"
        self.meter.save()
        empty = {name: "" for name in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_SMS_FROM", "TWILIO_WHATSAPP_FROM",
                                       "WHATSAPP_CLOUD_TOKEN", "WHATSAPP_PHONE_NUMBER_ID", "TELEGRAM_BOT_TOKEN")}
        self.client.force_authenticate(self.user)
        # Indépendant du backend/.env local (Gmail renseigné ou non).
        with patch.dict(os.environ, empty, clear=False), patch.object(notifications, "_post") as post,                 override_settings(EMAIL_HOST_USER="", EMAIL_HOST_PASSWORD=""):
            response = self.client.post("/api/notifications/test/", {}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["results"], {"email": "not_configured", "sms": "not_configured",
                                                    "whatsapp": "not_configured", "telegram": "not_configured"})
        post.assert_not_called()
        # Un prestataire qui refuse l'envoi est rapporté comme une erreur, pas comme un succès.
        with patch.dict(os.environ, {**empty, "TWILIO_ACCOUNT_SID": "ACtest", "TWILIO_AUTH_TOKEN": "secret", "TWILIO_SMS_FROM": "+15005550006"}, clear=False), \
                patch.object(notifications, "_post", return_value=(401, {"message": "Authenticate"})):
            response = self.client.post("/api/notifications/test/", {}, format="json")
        self.assertTrue(response.data["results"]["sms"].startswith("error: Twilio HTTP 401"))

    def test_profile_update_and_alert_acknowledgement(self):
        self.client.force_authenticate(self.user)
        saved = self.client.post("/api/profile/", {"email": "amani@example.com", "phone": "+243 993 456 789"}, format="json")
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.data["email"], "amani@example.com")
        self.assertIn(saved.data["channels"]["sms"], ("ready", "not_configured"))
        self.assertEqual(self.client.post("/api/profile/", {"phone": "12"}, format="json").status_code, 400)
        # Le profil Subscriber (source de vérité) est mis à jour puis recopié sur le compteur.
        self.account.refresh_from_db()
        self.assertEqual(self.account.whatsapp_phone, "+243993456789")
        self.meter.refresh_from_db()
        self.assertEqual(self.meter.subscriber_phone, "+243993456789")

        self.ingest(make_payload(voltage=260.0, power=480.0))
        alert = Alert.objects.get(meter=self.meter, kind="SURTENSION")
        listed = self.client.get("/api/dashboard/").data["alerts"]
        self.assertIn(alert.id, [item["id"] for item in listed])
        self.assertEqual(self.client.post(f"/api/alerts/{alert.id}/ack/", {}, format="json").status_code, 200)
        self.assertNotIn(alert.id, [item["id"] for item in self.client.get("/api/dashboard/").data["alerts"]])
        # Une alerte acquittée ne renaît pas à la télémétrie suivante.
        self.ingest(make_payload(voltage=261.0, power=480.0))
        self.assertEqual(Alert.objects.filter(meter=self.meter, kind="SURTENSION").count(), 1)
        # L'alerte d'un autre compteur est introuvable pour cet abonné.
        other = Alert.objects.create(meter=Meter.objects.get(pk="VSF-DEMO-ALF-001"), kind="SURTENSION", severity="CRITICAL", message="x")
        self.assertEqual(self.client.post(f"/api/alerts/{other.id}/ack/", {}, format="json").status_code, 404)

    def test_admin_login_issues_token_only_for_staff_accounts(self):
        import jwt as pyjwt

        from .authentication import jwt_secret

        User.objects.create_user(username="chef", password="mot-de-passe-solide", is_staff=True)
        User.objects.create_user(username="simple", password="mot-de-passe-solide")
        client = APIClient()
        self.assertEqual(client.post("/api/auth/admin/login/", {"username": "chef", "password": "faux"}, format="json").status_code, 401)
        # Compte valable hors personnel : aucun jeton, renvoyé vers l'accueil (décision du serveur).
        simple = client.post("/api/auth/admin/login/", {"username": "simple", "password": "mot-de-passe-solide"}, format="json")
        self.assertEqual(simple.status_code, 200)
        self.assertEqual(simple.data, {"redirect": "/"})
        login = client.post("/api/auth/admin/login/", {"username": "chef", "password": "mot-de-passe-solide"}, format="json")
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.data["redirect"], "/admin")
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access_token']}")
        self.assertEqual(client.get("/api/admin/overview/").status_code, 200)
        issued = client.post("/api/recharges/manual/issue/", {"meter_id": "VSF-000001", "energy_kwh": 5}, format="json")
        self.assertEqual(issued.status_code, 201)
        # Un jeton portant le rôle administrateur pour un compte qui ne l'est pas reste sans pouvoir.
        forged = pyjwt.encode({"sub": "simple", "domain_role": "administrateur", "exp": timezone.now() + timedelta(hours=1)}, jwt_secret(), algorithm="HS256")
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {forged}")
        self.assertEqual(client.get("/api/admin/overview/").status_code, 403)
        # Le jeton d'un abonné n'ouvre pas la supervision.
        subscriber = self.client.post("/api/auth/subscriber/login/", LOGIN, format="json")
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {subscriber.data['access_token']}")
        self.assertEqual(client.get("/api/admin/overview/").status_code, 403)

    def test_recharge_restores_relay_of_cut_meter_through_telemetry(self):
        from .services import apply_recharge
        self.ingest(make_payload(balance_kwh=0.0, relay_status=True))
        apply_recharge(self.meter, "SAISIE_MANUELLE", 5, timezone.now())
        # Le compteur, toujours coupé et à solde local nul, reçoit le crédit et l'ordre de rétablissement.
        response = self.ingest(make_payload(balance_kwh=0.0, relay_status=False, power=0.0, current=0.0))
        self.assertAlmostEqual(response.data["credit_kwh"], 5.0, places=3)
        self.assertEqual(response.data["relay_command"]["desired_state"], "ON")

    def test_subscriber_isolation_is_sent_to_meter_and_held(self):
        self.client.force_authenticate(self.user)
        command = self.client.post("/api/relay/commands/", {"desired_state": "OFF"}, format="json")
        # Le compteur, encore alimenté, reçoit l'ordre de l'abonné dans la réponse de télémétrie.
        response = self.ingest(make_payload(relay_status=True))
        self.assertEqual(response.data["relay_command"], {"command_id": str(command.data["id"]), "desired_state": "OFF", "reason": "commande_abonne"})
        # Une fois exécuté, l'isolement tient malgré un solde positif.
        response = self.ingest(make_payload(relay_status=False))
        self.assertIsNone(response.data["relay_command"])
        self.assertEqual(RelayCommand.objects.get(uuid=command.data["id"]).status, RelayCommand.APPLIED)
        self.meter.refresh_from_db()
        self.assertEqual(self.meter.relay_status, "OFF")
        # Le rétablissement demandé par l'abonné est transmis à son tour.
        self.client.post("/api/relay/commands/", {"desired_state": "ON"}, format="json")
        response = self.ingest(make_payload(relay_status=False))
        self.assertEqual(response.data["relay_command"]["desired_state"], "ON")

    def test_relay_restore_refused_without_balance(self):
        self.ingest(make_payload(balance_kwh=0.0, relay_status=True))
        self.client.force_authenticate(self.user)
        response = self.client.post("/api/relay/commands/", {"desired_state": "ON"}, format="json")
        self.assertEqual(response.status_code, 409)
        self.assertFalse(RelayCommand.objects.filter(meter=self.meter).exists())

    def test_budget_update_raises_alert_instead_of_crashing(self):
        from datetime import timedelta
        from decimal import Decimal

        from .models import Telemetry

        now = timezone.now()
        Telemetry.objects.bulk_create([
            Telemetry(meter=self.meter, message_id=str(uuid.uuid4()), applied_at=now - timedelta(hours=hours_ago),
                      voltage_v=Decimal("220"), current_a=Decimal("2"), power_w=Decimal("440"),
                      energy_kwh=Decimal(str(energy)), balance_kwh=Decimal("18.42"), relay_status="ON", signal_gsm=70)
            for hours_ago, energy in ((3, 10.0), (1, 16.0))
        ])
        self.client.force_authenticate(self.user)
        response = self.client.post("/api/budget/", {"limit_kwh": 5}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["limit_kwh"], 5.0)
        self.assertTrue(Alert.objects.filter(meter=self.meter, kind="DEPASSEMENT_BUDGET").exists())
        self.assertEqual(self.client.get("/api/budget/").data["limit_kwh"], 5.0)
        self.assertEqual(self.client.post("/api/budget/", {"limit_kwh": "abc"}, format="json").status_code, 400)

    def test_budget_warning_percentage_is_persisted(self):
        """Le seuil d'avertissement envoye par le client doit etre ECRIT en base."""
        from .models import BudgetSetting
        self.client.force_authenticate(self.user)

        created = self.client.post("/api/budget/", {"limit_kwh": 35, "warning_percentage": 75}, format="json")
        self.assertEqual(created.status_code, 200)
        self.assertEqual(created.data["warning_percentage"], 75)
        budget = BudgetSetting.objects.get(meter=self.meter)
        self.assertEqual(budget.limit_kwh, Decimal("35.000"))
        self.assertEqual(budget.warning_percentage, 75)

        again = self.client.post("/api/budget/", {"limit_kwh": 41, "warning_percentage": 60}, format="json")
        self.assertEqual(again.data["warning_percentage"], 60)
        self.assertEqual(BudgetSetting.objects.filter(meter=self.meter).count(), 1)
        self.assertEqual(BudgetSetting.objects.get(meter=self.meter).warning_percentage, 60)

        bad = self.client.post("/api/budget/", {"limit_kwh": 42, "warning_percentage": 150}, format="json")
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(BudgetSetting.objects.get(meter=self.meter).limit_kwh, Decimal("41.000"))
        self.assertEqual(BudgetSetting.objects.get(meter=self.meter).warning_percentage, 60)


    def test_refresh_token_cannot_be_used_as_access_token(self):
        self.client.post("/api/auth/subscriber/login/", LOGIN, format="json")
        refresh = self.client.cookies["vse_refresh"].value
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {refresh}")
        self.assertEqual(client.get("/api/dashboard/").status_code, 401)

    def test_manual_token_response_reports_new_balance(self):
        self.client.force_authenticate(self.admin)
        token = self.client.post("/api/recharges/manual/issue/", {"meter_id": "VSF-000001", "energy_kwh": 10}, format="json").data["token"]
        self.client.force_authenticate(self.user)
        applied = self.client.post("/api/recharges/manual/apply/", {"token": token}, format="json")
        self.assertAlmostEqual(applied.data["balance_kwh"], 28.42, places=2)
        self.assertAlmostEqual(applied.data["energy_kwh"], 10.0, places=3)

    def test_telemetry_rejects_duplicate_message_id(self):
        payload = make_payload()
        first = self.ingest(payload)
        self.assertEqual(first.status_code, 202)
        second = self.ingest(payload)
        self.assertEqual(second.status_code, 409)

    def test_telemetry_rejects_invalid_signature(self):
        response = APIClient().post("/api/iot/telemetry", encode_payload(make_payload()), content_type="application/json", HTTP_X_VIRUNGA_SIGNATURE="deadbeef")
        self.assertEqual(response.status_code, 401)

    def test_anomaly_detection_on_overvoltage(self):
        response = self.ingest(make_payload(voltage=260.0, power=480.0))
        self.assertEqual(response.status_code, 202)
        self.assertTrue(Alert.objects.filter(meter=self.meter, kind="SURTENSION").exists())

    def test_manual_token_flow_with_anti_replay(self):
        # Émission par l'admin (revendeur)
        self.client.force_authenticate(self.admin)
        issued = self.client.post("/api/recharges/manual/issue/", {"meter_id": "VSF-000001", "energy_kwh": 10}, format="json")
        self.assertEqual(issued.status_code, 201)
        token = issued.data["token"]
        self.assertRegex(token, r"^\d{20}$")  # 20 chiffres, saisissables au clavier du compteur
        # Un abonné non-admin ne peut pas émettre
        self.client.force_authenticate(self.user)
        forbidden = self.client.post("/api/recharges/manual/issue/", {"meter_id": "VSF-000001", "energy_kwh": 10}, format="json")
        self.assertEqual(forbidden.status_code, 403)
        # Application par l'abonné (saisie clavier simulée)
        applied = self.client.post("/api/recharges/manual/apply/", {"token": token}, format="json")
        self.assertEqual(applied.status_code, 202)
        self.assertEqual(applied.data["source"], "SAISIE_MANUELLE")
        self.meter.refresh_from_db()
        self.assertAlmostEqual(float(self.meter.balance_kwh), 28.42, places=2)
        # Anti-rejeu : le même token est refusé
        replayed = self.client.post("/api/recharges/manual/apply/", {"token": token}, format="json")
        self.assertEqual(replayed.status_code, 409)

    def test_manual_token_rejects_tampered_signature(self):
        self.client.force_authenticate(self.admin)
        issued = self.client.post("/api/recharges/manual/issue/", {"meter_id": "VSF-000001", "energy_kwh": 5}, format="json")
        token = issued.data["token"]
        # Un chiffre mal tapé (ou modifié pour obtenir plus d'énergie) : code refusé.
        tampered = token[:-1] + str((int(token[-1]) + 1) % 10)
        self.client.force_authenticate(self.user)
        response = self.client.post("/api/recharges/manual/apply/", {"token": tampered}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["detail"], "Code de recharge invalide pour ce compteur.")

    def test_flutterwave_webhook_signature_and_idempotence(self):
        with patch.dict(os.environ, {"FLW_SECRET_HASH": "hash-test"}):
            client = APIClient()
            body = {"webhook_id": "evt-001", "event": "charge.success", "data": {"id": 7, "status": "successful", "tx_ref": "ref-xyz"}}
            ok = client.post("/api/payments/flutterwave/webhook/", body, format="json", HTTP_VERIF_HASH="hash-test")
            self.assertEqual(ok.status_code, 200)
            self.assertEqual(ok.data["received"], True)
            # Rejeu : idempotent (toujours 1 événement en base)
            client.post("/api/payments/flutterwave/webhook/", body, format="json", HTTP_VERIF_HASH="hash-test")
            self.assertEqual(PaymentEvent.objects.filter(event_id="flutterwave:evt-001").count(), 1)
            # Mauvaise signature
            bad = client.post("/api/payments/flutterwave/webhook/", body, format="json", HTTP_VERIF_HASH="wrong")
            self.assertEqual(bad.status_code, 401)

    def test_flutterwave_webhook_completes_pending_recharge(self):
        Recharge.objects.create(meter=self.meter, source="APP_PAIEMENT", energy_kwh=10, status=Recharge.STATUS_PENDING, applied_at=None, provider_reference="ref-abc")
        with patch.dict(os.environ, {"FLW_SECRET_HASH": "hash-test"}):
            body = {"webhook_id": "evt-c1", "event": "charge.completed", "data": {"id": 1, "status": "successful", "tx_ref": "ref-abc", "amount": 10, "currency": "USD"}}
            response = APIClient().post("/api/payments/flutterwave/webhook/", body, format="json", HTTP_VERIF_HASH="hash-test")
        self.assertEqual(response.status_code, 200)
        recharge = Recharge.objects.get(provider_reference="ref-abc")
        self.assertEqual(recharge.status, Recharge.STATUS_APPLIED)
        self.meter.refresh_from_db()
        self.assertAlmostEqual(float(self.meter.balance_kwh), 28.42, places=2)

    def test_flutterwave_webhook_ignores_underpaid_or_failed_charge(self):
        Recharge.objects.create(meter=self.meter, source="APP_PAIEMENT", energy_kwh=10, status=Recharge.STATUS_PENDING, applied_at=None, provider_reference="ref-low")
        with patch.dict(os.environ, {"FLW_SECRET_HASH": "hash-test"}):
            client = APIClient()
            # Montant payé (1 USD) inférieur au prix des 10 kWh demandés
            underpaid = {"webhook_id": "evt-low", "event": "charge.completed", "data": {"id": 2, "status": "successful", "tx_ref": "ref-low", "amount": 1, "currency": "USD"}}
            self.assertEqual(client.post("/api/payments/flutterwave/webhook/", underpaid, format="json", HTTP_VERIF_HASH="hash-test").status_code, 200)
            # Paiement échoué, même si le type d'événement évoque un succès
            failed = {"webhook_id": "evt-ko", "event": "charge.success", "data": {"id": 3, "status": "failed", "tx_ref": "ref-low", "amount": 10, "currency": "USD"}}
            self.assertEqual(client.post("/api/payments/flutterwave/webhook/", failed, format="json", HTTP_VERIF_HASH="hash-test").status_code, 200)
        self.assertEqual(Recharge.objects.get(provider_reference="ref-low").status, Recharge.STATUS_PENDING)
        self.meter.refresh_from_db()
        self.assertAlmostEqual(float(self.meter.balance_kwh), 18.42, places=2)

    def test_flutterwave_redirect_never_credits_on_url_parameters_alone(self):
        Recharge.objects.create(meter=self.meter, source="APP_PAIEMENT", energy_kwh=10, status=Recharge.STATUS_PENDING, applied_at=None, provider_reference="ref-verify-1")
        # « status=successful » est écrit par le navigateur : sans vérification serveur à serveur, aucun crédit.
        for url in (
            "/api/payments/flutterwave/verify/?tx_ref=ref-verify-1&status=successful",
            "/api/payments/flutterwave/verify/?tx_ref=ref-verify-1&status=successful&transaction_id=7",
        ):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "Aucun crédit")
        with patch.dict(os.environ, {"FLUTTERWAVE_SECRET_KEY": "sk-test"}, clear=False):
            # Clé présente mais pas d'identifiant de transaction à vérifier : toujours aucun crédit.
            response = self.client.get("/api/payments/flutterwave/verify/?tx_ref=ref-verify-1&status=successful")
            self.assertContains(response, "Aucun crédit")
        self.assertEqual(Recharge.objects.get(provider_reference="ref-verify-1").status, Recharge.STATUS_PENDING)
        self.meter.refresh_from_db()
        self.assertAlmostEqual(float(self.meter.balance_kwh), 18.42, places=2)

    def test_flutterwave_redirect_verify_uses_api_when_secret_provided(self):
        Recharge.objects.create(meter=self.meter, source="APP_PAIEMENT", energy_kwh=10, status=Recharge.STATUS_PENDING, applied_at=None, provider_reference="ref-verify-2")
        from energy import payments as payments_mod
        with patch.dict(os.environ, {"FLUTTERWAVE_SECRET_KEY": "sk-test"}, clear=False):
            with patch.object(payments_mod, "_http_get_json", return_value=(200, {"status": "success", "data": {"status": "successful", "tx_ref": "ref-verify-2", "amount": "10.00", "currency": "USD"}})):
                # Statut de redirection "failed", mais l'API Flutterwave confirme "successful" → complète.
                response = self.client.get("/api/payments/flutterwave/verify/?tx_ref=ref-verify-2&transaction_id=7&status=failed")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "confirmé")
        recharge = Recharge.objects.get(provider_reference="ref-verify-2")
        self.assertEqual(recharge.status, Recharge.STATUS_APPLIED)

    def test_flutterwave_redirect_rejects_other_transaction_or_lower_amount(self):
        Recharge.objects.create(meter=self.meter, source="APP_PAIEMENT", energy_kwh=10, status=Recharge.STATUS_PENDING, applied_at=None, provider_reference="ref-verify-3")
        from energy import payments as payments_mod
        confirmations = [
            {"status": "successful", "tx_ref": "une-autre-reference", "amount": "10.00", "currency": "USD"},
            {"status": "successful", "tx_ref": "ref-verify-3", "amount": "0.50", "currency": "USD"},
            {"status": "successful", "tx_ref": "ref-verify-3", "amount": "10.00", "currency": "NGN"},
        ]
        with patch.dict(os.environ, {"FLUTTERWAVE_SECRET_KEY": "sk-test"}, clear=False):
            for data in confirmations:
                with patch.object(payments_mod, "_http_get_json", return_value=(200, {"status": "success", "data": data})):
                    response = self.client.get("/api/payments/flutterwave/verify/?tx_ref=ref-verify-3&transaction_id=7&status=successful")
                self.assertContains(response, "Aucun crédit")
        self.assertEqual(Recharge.objects.get(provider_reference="ref-verify-3").status, Recharge.STATUS_PENDING)

    def test_payment_initiate_without_sandbox_keys_is_explicit(self):
        with patch.dict(os.environ, {"PAWAPAY_SANDBOX_TOKEN": ""}, clear=False):
            self.client.force_authenticate(self.user)
            response = self.client.post("/api/payments/initiate/", {"provider": "pawapay", "amount_cdf": 5000, "phone_number": "993456789", "network": "ORANGE_COD", "secret_code": TEST_PIN}, format="json")
            self.assertEqual(response.status_code, 503)
            self.assertIn("Aucun montant n'a été débité", response.data["detail"])

    def test_pawapay_initiate_requires_phone_number(self):
        # Sans numéro de téléphone, un paiement PawaPay est refusé explicitement (pas de paiement silencieux).
        with patch.dict(os.environ, {"PAWAPAY_SANDBOX_TOKEN": "tok"}, clear=False):
            self.client.force_authenticate(self.user)
            response = self.client.post("/api/payments/initiate/", {"provider": "pawapay", "amount_cdf": 5000, "secret_code": TEST_PIN}, format="json")
            self.assertEqual(response.status_code, 400)

    def test_pawapay_callback_completes_pending_recharge_and_idempotent(self):
        Recharge.objects.create(meter=self.meter, source="APP_PAIEMENT", energy_kwh=10, status=Recharge.STATUS_PENDING, applied_at=None, provider_reference="deposit-123")
        body = {
            "depositId": "deposit-123",
            "status": "COMPLETED",
            "amount": "25000",
            "currency": "CDF",
            "country": "COD",
            "payer": {"type": "MMO", "accountDetails": {"provider": "ORANGE_COD", "phoneNumber": "243993456789"}},
            "customerMessage": "Paiement de 25000 FC reçu",
            "providerTransactionId": "tx-1",
        }
        from energy import payments as payments_mod
        confirmed = (200, {"status": "FOUND", "data": {"depositId": "deposit-123", "status": "COMPLETED", "amount": "25000", "currency": "CDF"}})
        client = APIClient()
        with patch.dict(os.environ, {"PAWAPAY_SANDBOX_TOKEN": "tok"}, clear=False), patch.object(payments_mod, "_http_get_json", return_value=confirmed):
            first = client.post("/api/payments/pawapay/callback/", body, format="json")
            self.assertEqual(first.status_code, 200)
            self.assertEqual(PaymentEvent.objects.filter(event_id="pawapay:deposit-123").count(), 1)
            recharge = Recharge.objects.get(provider_reference="deposit-123")
            self.assertEqual(recharge.status, Recharge.STATUS_APPLIED)
            self.meter.refresh_from_db()
            self.assertAlmostEqual(float(self.meter.balance_kwh), 28.42, places=2)
            # Rejeu -> pas de double crédit (idempotence)
            second = client.post("/api/payments/pawapay/callback/", body, format="json")
            self.assertEqual(second.status_code, 200)
            self.assertEqual(PaymentEvent.objects.filter(event_id="pawapay:deposit-123").count(), 1)
            self.meter.refresh_from_db()
            self.assertAlmostEqual(float(self.meter.balance_kwh), 28.42, places=2)

    def test_pawapay_forged_callback_does_not_credit(self):
        Recharge.objects.create(meter=self.meter, source="APP_PAIEMENT", energy_kwh=10, status=Recharge.STATUS_PENDING, applied_at=None, provider_reference="deposit-forged")
        body = {"depositId": "deposit-forged", "status": "COMPLETED", "amount": "25000", "currency": "CDF"}
        from energy import payments as payments_mod
        client = APIClient()
        # Sans token : impossible de confirmer chez PawaPay, donc aucun crédit sur la seule foi du callback.
        with patch.dict(os.environ, {"PAWAPAY_SANDBOX_TOKEN": ""}, clear=False):
            self.assertEqual(client.post("/api/payments/pawapay/callback/", body, format="json").status_code, 200)
        # Avec token : PawaPay dit que le dépôt n'est pas finalisé, ou d'un montant inférieur.
        for data in ({"depositId": "deposit-forged", "status": "PROCESSING"},
                     {"depositId": "deposit-forged", "status": "COMPLETED", "amount": "100", "currency": "CDF"}):
            with patch.dict(os.environ, {"PAWAPAY_SANDBOX_TOKEN": "tok"}, clear=False), patch.object(payments_mod, "_http_get_json", return_value=(200, {"status": "FOUND", "data": data})):
                self.assertEqual(client.post("/api/payments/pawapay/callback/", body, format="json").status_code, 200)
        self.assertEqual(Recharge.objects.get(provider_reference="deposit-forged").status, Recharge.STATUS_PENDING)
        self.meter.refresh_from_db()
        self.assertAlmostEqual(float(self.meter.balance_kwh), 18.42, places=2)

    def test_pawapay_status_reports_applied_after_callback_and_failure(self):
        from energy import payments as payments_mod
        self.client.force_authenticate(self.user)
        # Recharge déjà créditée (par le callback) : le polling doit s'arrêter sur « applied ».
        Recharge.objects.create(meter=self.meter, source="APP_PAIEMENT", energy_kwh=10, status=Recharge.STATUS_APPLIED, applied_at=timezone.now(), provider_reference="deposit-done")
        done = self.client.get("/api/payments/pawapay/status/deposit-done/")
        self.assertEqual(done.status_code, 200)
        self.assertTrue(done.data["applied"])
        # Dépôt refusé par le réseau : recharge marquée FAILED et signalée au client.
        Recharge.objects.create(meter=self.meter, source="APP_PAIEMENT", energy_kwh=10, status=Recharge.STATUS_PENDING, applied_at=None, provider_reference="deposit-ko")
        with patch.dict(os.environ, {"PAWAPAY_SANDBOX_TOKEN": "tok"}, clear=False), patch.object(payments_mod, "_http_get_json", return_value=(200, {"status": "FOUND", "data": {"depositId": "deposit-ko", "status": "FAILED"}})):
            failed = self.client.get("/api/payments/pawapay/status/deposit-ko/")
        self.assertTrue(failed.data["failed"])
        self.assertEqual(Recharge.objects.get(provider_reference="deposit-ko").status, Recharge.STATUS_FAILED)

    def test_pawapay_initiate_uses_uuid_deposit_id_and_fails_rejected_deposit(self):
        from energy import payments as payments_mod
        self.client.force_authenticate(self.user)
        request_body = {"provider": "pawapay", "amount_cdf": 5000, "phone_number": "0993456789", "network": "ORANGE_COD", "secret_code": TEST_PIN}
        with patch.dict(os.environ, {"PAWAPAY_SANDBOX_TOKEN": "tok"}, clear=False):
            with patch.object(payments_mod, "_http_post_json", return_value=(200, {"status": "ACCEPTED"})) as post:
                accepted = self.client.post("/api/payments/initiate/", request_body, format="json")
            self.assertEqual(accepted.status_code, 202)
            sent = post.call_args.args[2]
            self.assertEqual(str(uuid.UUID(sent["depositId"])), sent["depositId"])  # exigence PawaPay
            self.assertEqual(sent["payer"]["accountDetails"]["phoneNumber"], "243993456789")
            self.assertEqual(Recharge.objects.get(provider_reference=sent["depositId"]).status, Recharge.STATUS_PENDING)
            with patch.object(payments_mod, "_http_post_json", return_value=(200, {"status": "REJECTED"})) as post:
                rejected = self.client.post("/api/payments/initiate/", request_body, format="json")
            self.assertEqual(rejected.status_code, 502)
            # Un dépôt refusé ne laisse pas de recharge en attente indéfiniment
            self.assertEqual(Recharge.objects.get(provider_reference=post.call_args.args[2]["depositId"]).status, Recharge.STATUS_FAILED)

    def test_pawapay_callback_missing_deposit_id_rejected(self):
        response = APIClient().post("/api/payments/pawapay/callback/", {"status": "COMPLETED"}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_receipt_pdf_is_real(self):
        recharge = Recharge.objects.create(meter=self.meter, source="APP_PAIEMENT", energy_kwh=10, status=Recharge.STATUS_APPLIED, applied_at=timezone.now())
        self.client.force_authenticate(self.user)
        response = self.client.get(f"/api/receipts/{recharge.id}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        content = b"".join(response.streaming_content) if hasattr(response, "streaming_content") else response.content
        self.assertTrue(content.startswith(b"%PDF"))
        self.assertGreater(len(content), 500)
        self.assertTrue(content.rstrip().endswith(b"%%EOF"))

    def test_receipt_forbidden_for_other_subscriber(self):
        recharge = Recharge.objects.create(meter=self.meter, source="APP_PAIEMENT", energy_kwh=10, status=Recharge.STATUS_APPLIED, applied_at=timezone.now())
        other = User.objects.create_user(username="other")
        self.client.force_authenticate(other)
        response = self.client.get(f"/api/receipts/{recharge.id}/")
        self.assertEqual(response.status_code, 403)

    def test_assistant_answers_from_real_data_only(self):
        self.client.force_authenticate(self.user)
        response = self.client.post("/api/assistant/", {"question": "Quel est mon solde ?"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertIn("18,42 kWh", response.data["answer"])
        self.assertEqual(response.data["engine"], "rules")
        self.assertEqual(response.data["actions"][0]["type"], "RECHARGER")
        # Question hors périmètre -> refus honnête
        response = self.client.post("/api/assistant/", {"question": "Donne-moi le numéro de téléphone du président de la RDC"}, format="json")
        self.assertIn("Je ne peux pas", response.data["answer"])
        self.assertTrue(response.data["refused"])

    def test_admin_endpoint_rejects_subscriber(self):
        self.client.force_authenticate(self.user)
        response = self.client.get("/api/admin/overview/")
        self.assertEqual(response.status_code, 403)

    def test_admin_endpoint_returns_real_overview(self):
        self.client.force_authenticate(self.admin)
        response = self.client.get("/api/admin/overview/")
        self.assertEqual(response.status_code, 200)
        # Valeurs réelles (le seed ALFAJIRI de la migration 0003 s'ajoute au meter du setUp)
        self.assertEqual(response.data["totalMeters"], Meter.objects.count())
        self.assertEqual(response.data["onlineMeters"], Meter.objects.filter(device_status="ONLINE").count())
        self.assertIn("Goma — Karisimbi", [sector["name"] for sector in response.data["sectors"]])

    def test_news_exposes_only_published_articles_and_requires_admin_to_create(self):
        NewsArticle.objects.create(title="Maintenance interne", summary="Non publiée", category="Maintenance", territory="Goma", is_published=False)
        published = NewsArticle.objects.create(title="Extension réseau", summary="Information publiée", category="Projet", territory="Rutshuru", is_published=True, published_at=timezone.now())
        public_news = self.client.get("/api/news/")
        self.assertEqual(public_news.status_code, 200)
        self.assertEqual([article["id"] for article in public_news.data["results"]], [published.id])
        self.client.force_authenticate(self.user)
        forbidden = self.client.post("/api/news/", {"title": "Sans droit", "summary": "Test", "category": "Projet", "territory": "Goma"}, format="json")
        self.assertEqual(forbidden.status_code, 403)
        self.client.force_authenticate(self.admin)
        created = self.client.post("/api/news/", {"title": "Mise à jour réseau", "summary": "Maintenance planifiée", "category": "Maintenance", "territory": "Goma", "is_published": True, "published_at": timezone.now().isoformat()}, format="json")
        self.assertEqual(created.status_code, 201)


class TelemetryContractTests(TestCase):
    def test_serializer_accepts_valid_contract_payload(self):
        serializer = TelemetryPayloadSerializer(data=make_payload())
        self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_serializer_rejects_incoherent_power(self):
        serializer = TelemetryPayloadSerializer(data=make_payload(power=1000.0))
        self.assertFalse(serializer.is_valid())

    def test_serializer_rejects_stale_timestamp(self):
        stale = timezone.now() - timedelta(minutes=30)
        serializer = TelemetryPayloadSerializer(data=make_payload(device_timestamp=stale.isoformat()))
        self.assertFalse(serializer.is_valid())

    def test_serializer_rejects_implausible_voltage(self):
        serializer = TelemetryPayloadSerializer(data=make_payload(voltage=500.0))
        self.assertFalse(serializer.is_valid())

    def test_serializer_requires_contract_fields(self):
        payload = make_payload()
        del payload["firmware_version"]
        serializer = TelemetryPayloadSerializer(data=payload)
        self.assertFalse(serializer.is_valid())
        self.assertIn("firmware_version", serializer.errors)


class AdminNoFabricationTests(TestCase):
    def test_empty_database_reports_zero_not_fabricated_numbers(self):
        User.objects.create_user(username="administrator", is_staff=True)
        # Base vidée : les seuls compteurs présents sont ceux du seed de migration, qu'on retire
        Meter.objects.all().delete()
        Sector.objects.all().delete()
        client = APIClient()
        client.force_authenticate(User.objects.get(username="administrator"))
        response = client.get("/api/admin/overview/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["totalMeters"], 0)
        self.assertEqual(response.data["onlineMeters"], 0)
        self.assertEqual(response.data["lowBalanceMeters"], 0)
        self.assertEqual(response.data["sectors"], [])


class ChannelsIntegrationTests(TestCase):
    def test_telemetry_websocket_announces_https_ingestion(self):
        from .accounts import issue_admin_token
        admin = User.objects.create_user("supervision", password="x", is_staff=True)
        token = issue_admin_token(admin)  # sans jeton valide, la connexion est refusée

        async def run():
            communicator = WebsocketCommunicator(application, f"/ws/telemetry/?token={token}")
            connected, _ = await communicator.connect()
            self.assertTrue(connected)
            message = await communicator.receive_json_from()
            self.assertFalse(message["mqtt"])
            self.assertIn("HTTPS POST", message["ingestion"])
            await communicator.disconnect()

        async_to_sync(run)()


class FrontendStaticFileTests(TestCase):
    def test_frontend_file_serves_compiled_asset_inside_public_root(self):
        with TemporaryDirectory() as temporary_directory:
            project_root = Path(temporary_directory)
            public_root = project_root / "dist" / "public" / "assets"
            public_root.mkdir(parents=True)
            asset = public_root / "app.js"
            asset.write_text("console.log('asset')", encoding="utf-8")
            with patch("config.urls.settings.BASE_DIR", project_root / "backend"):
                response = frontend_file(self.client.get("/").wsgi_request, "assets/app.js")
                self.assertEqual(response["Content-Disposition"], 'inline; filename="app.js"')
                response.close()  # libère le fichier (indispensable sous Windows)


class DevicesAndConsumptionApiTests(TestCase):
    """Contrats des écrans « Appareils » et « Analyse par période ».

    Les deux endpoints ne doivent servir que des données persistées : un
    compteur muet ressort hors ligne et une journee sans releve vaut 0 kWh.
    """

    def setUp(self):
        self.user = User.objects.create_user(username="subscriber")
        self.sector = Sector.objects.create(name="Goma - Karisimbi", territory="Goma")
        self.meter = Meter.objects.create(
            meter_id="VSF-000002",
            sector=self.sector,
            owner_open_id="subscriber",
            device_status="ONLINE",
            balance_kwh=10,
            signal_gsm=86,
            firmware_version="v2.4.1",
            subscriber_code="12345678901234567891",
            subscriber_first_name="Amani",
            subscriber_last_name="Kambale",
        )
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def telemetry(self, applied_at, energy_kwh, message_id):
        return Telemetry.objects.create(
            meter=self.meter,
            message_id=message_id,
            applied_at=applied_at,
            voltage_v=220,
            current_a=2,
            power_w=440,
            energy_kwh=energy_kwh,
            balance_kwh=10,
            relay_status="ON",
            signal_gsm=86,
        )

    # --- Page « Appareils » -------------------------------------------------
    def test_devices_endpoint_lists_the_three_modules_with_real_states(self):
        self.telemetry(timezone.now() - timedelta(seconds=5), 10, "dev-1")
        response = self.client.get("/api/devices/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 3)
        self.assertEqual(response.data["online"], 3)
        for device in response.data["devices"]:
            for field in ("id", "name", "kind", "state", "connection", "last_activity_label", "origin"):
                self.assertIn(field, device)
            self.assertEqual(device["state"], "CONNECTE")
        self.assertEqual(response.data["devices"][0]["name"], "Compteur prépayé")
        self.assertIn("GSM 86 %", response.data["devices"][0]["connection"])
        self.assertIn("v2.4.1", response.data["devices"][0]["detail"])

    def test_devices_report_offline_without_any_telemetry(self):
        self.meter.device_status = "OFFLINE"
        self.meter.save(update_fields=["device_status"])
        response = self.client.get("/api/devices/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["online"], 0)
        states = {device["name"]: device["state"] for device in response.data["devices"]}
        self.assertEqual(states["Compteur prépayé"], "HORS_LIGNE")
        self.assertEqual(states["Module de communication"], "HORS_LIGNE")
        self.assertEqual(response.data["devices"][0]["last_activity"], None)
        self.assertEqual(response.data["devices"][0]["last_activity_label"], "jamais")

    def test_devices_requires_an_authenticated_subscriber(self):
        anonymous = APIClient()
        self.assertEqual(anonymous.get("/api/devices/").status_code, 401)

    def test_devices_endpoint_is_forbidden_without_attached_meter(self):
        orphan = User.objects.create_user(username="orphan")
        client = APIClient()
        client.force_authenticate(orphan)
        self.assertEqual(client.get("/api/devices/").status_code, 403)

    # --- Analyse par periode ------------------------------------------------
    def test_consumption_24h_returns_hourly_points_from_stored_telemetry(self):
        now = timezone.now()
        self.telemetry(now - timedelta(hours=3), 10, "c-1")
        self.telemetry(now - timedelta(hours=2), 12, "c-2")
        self.telemetry(now - timedelta(hours=1), 15, "c-3")
        response = self.client.get("/api/consumption/?period=24h")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["granularity"], "hour")
        # Échelle de temps régulière : les 25 créneaux horaires de la fenêtre, dans l'ordre.
        points = response.data["points"]
        self.assertEqual(len(points), 25)
        self.assertEqual(sum(1 for point in points if not point.get("no_data")), 3)
        self.assertEqual(response.data["total_kwh"], 5.0)
        self.assertEqual(response.data["max_kwh"], 3.0)
        self.assertIn("label", response.data["points"][0])

    def test_consumption_7j_and_30j_return_one_daily_point_per_day(self):
        for period, expected in (("7j", 7), ("30j", 30)):
            response = self.client.get(f"/api/consumption/?period={period}")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.data["granularity"], "day")
            self.assertEqual(len(response.data["points"]), expected)
            # Aucune donnee inventee : sans telemetrie, tous les points sont a zero.
            self.assertEqual(response.data["total_kwh"], 0.0)
            for point in response.data["points"]:
                self.assertEqual(point["kwh"], 0.0)
                self.assertIn("date", point)

    def test_consumption_custom_range_covers_the_requested_days(self):
        today = timezone.localdate()
        start = today - timedelta(days=4)
        self.telemetry(
            timezone.now().replace(hour=1, minute=0, second=0, microsecond=0) - timedelta(days=1),
            20,
            "r-1",
        )
        self.telemetry(
            timezone.now().replace(hour=20, minute=0, second=0, microsecond=0) - timedelta(days=1),
            25,
            "r-2",
        )
        response = self.client.get(
            f"/api/consumption/?period=custom&from={start.isoformat()}&to={today.isoformat()}"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["points"]), 5)
        self.assertEqual(response.data["from"], start.isoformat())
        self.assertEqual(response.data["to"], today.isoformat())
        self.assertEqual(response.data["total_kwh"], 5.0)

    def test_consumption_custom_range_validates_dates(self):
        today = timezone.localdate()
        missing = self.client.get("/api/consumption/?period=custom")
        self.assertEqual(missing.status_code, 400)
        inverted = self.client.get(
            f"/api/consumption/?period=custom&from={today.isoformat()}&to={(today - timedelta(days=3)).isoformat()}"
        )
        self.assertEqual(inverted.status_code, 400)
        too_long = self.client.get(
            f"/api/consumption/?period=custom&from={(today - timedelta(days=200)).isoformat()}&to={today.isoformat()}"
        )
        self.assertEqual(too_long.status_code, 400)
        self.assertIn("92", str(too_long.data["detail"]))
        malformed = self.client.get("/api/consumption/?period=custom&from=08/10/2026&to=09/10/2026")
        self.assertEqual(malformed.status_code, 400)

    def test_consumption_rejects_an_unknown_period(self):
        response = self.client.get("/api/consumption/?period=annee")
        self.assertEqual(response.status_code, 400)

    def test_consumption_requires_an_authenticated_subscriber(self):
        self.assertEqual(APIClient().get("/api/consumption/?period=24h").status_code, 401)


class EnergyPlanTrackingTests(TestCase):
    """Programmes d'énergie : le suivi ne vient que des télémétries réelles.

    Les instants sont fixés explicitement (fuseau local) : les valeurs attendues
    sont calculées à la main, jamais déduites du code testé.
    """

    def setUp(self):
        self.local = ZoneInfo(settings.TIME_ZONE)
        self.sector = Sector.objects.create(name="Goma — Karisimbi", territory="Goma")
        self.meter = Meter.objects.create(
            meter_id="VSF-PLAN-1",
            sector=self.sector,
            device_status="ONLINE",
            balance_kwh=20,
            subscriber_first_name="Ndabereye",
            subscriber_last_name="ALFAJIRI",
        )
        self.now = datetime(2026, 3, 10, 16, 30, tzinfo=self.local)

    def reading(self, moment, energy_kwh, message_id):
        return Telemetry.objects.create(
            meter=self.meter,
            message_id=message_id,
            applied_at=moment,
            voltage_v=220,
            current_a=2,
            power_w=440,
            energy_kwh=energy_kwh,
            balance_kwh=20,
            relay_status="ON",
            signal_gsm=86,
        )

    def history(self):
        """100 kWh la veille au soir, 103 à 09 h, 103,5 juste avant 14 h, 108 à 16 h."""
        self.reading(datetime(2026, 3, 9, 23, 30, tzinfo=self.local), 100, "t-1")
        self.reading(datetime(2026, 3, 10, 9, 0, tzinfo=self.local), 103, "t-2")
        self.reading(datetime(2026, 3, 10, 13, 59, tzinfo=self.local), Decimal("103.5"), "t-3")
        self.reading(datetime(2026, 3, 10, 16, 0, tzinfo=self.local), 108, "t-4")

    def test_daily_plan_counts_only_energy_since_local_midnight(self):
        self.history()
        plan = EnergyPlan.objects.create(meter=self.meter, mode=EnergyPlan.MODE_DAILY, target_kwh=10)
        state = energy_plan_status(plan, self.now)
        self.assertEqual(state["period_label"], "aujourd'hui")
        self.assertEqual(state["consumed_kwh"], 8.0)  # 108 − 100 (relevé avant minuit)
        self.assertEqual(state["remaining_kwh"], 2.0)
        self.assertEqual(state["percent"], 80.0)
        self.assertEqual(state["status"], "PROCHE")
        self.assertFalse(state["exceeded"])

    def test_window_plan_restricts_the_count_to_the_window_and_projects_the_pace(self):
        self.history()
        plan = EnergyPlan.objects.create(
            meter=self.meter, mode=EnergyPlan.MODE_WINDOW, target_kwh=6, start_hour=14, end_hour=18
        )
        state = energy_plan_status(plan, self.now)
        self.assertEqual(state["period_label"], "de 14:00 à 18:00")
        self.assertEqual(state["consumed_kwh"], 4.5)  # 108 − 103,5 (relevé juste avant 14 h)
        self.assertEqual(state["elapsed_percent"], 62.5)  # 2 h 30 sur 4 h
        self.assertEqual(state["projection_kwh"], 7.2)  # 4,5 / 0,625
        self.assertEqual(state["status"], "EN_COURS")

    def test_window_plan_before_its_hours_reads_zero(self):
        self.history()
        plan = EnergyPlan.objects.create(
            meter=self.meter, mode=EnergyPlan.MODE_WINDOW, target_kwh=2, start_hour=20, end_hour=22
        )
        morning = datetime(2026, 3, 10, 8, 0, tzinfo=self.local)
        state = energy_plan_status(plan, morning)
        self.assertEqual(state["consumed_kwh"], 0.0)
        self.assertEqual(state["status"], "A_VENIR")

    def test_plan_never_guesses_without_telemetry(self):
        plan = EnergyPlan.objects.create(meter=self.meter, mode=EnergyPlan.MODE_DAILY, target_kwh=5)
        state = energy_plan_status(plan, self.now)
        self.assertEqual(state["consumed_kwh"], 0.0)
        self.assertEqual(state["percent"], 0.0)

    def test_exceeded_plan_raises_one_alert_per_period_and_never_cuts_power(self):
        self.history()
        plan = EnergyPlan.objects.create(meter=self.meter, mode=EnergyPlan.MODE_DAILY, target_kwh=5)
        created = evaluate_energy_plans(self.meter, self.now)
        kinds = [alert.kind for alert in created]
        self.assertEqual(kinds, [f"PLAN_QUOTA_DEPASSE_{plan.id}"])
        self.assertEqual(self.meter.alerts.filter(kind=f"PLAN_QUOTA_DEPASSE_{plan.id}").count(), 1)
        # Aucun doublon tant que la même période est en cours.
        self.assertEqual(evaluate_energy_plans(self.meter, self.now), [])
        # Le programme avertit seulement : il ne touche jamais au relais.
        self.meter.refresh_from_db()
        self.assertEqual(self.meter.relay_status, "ON")
        self.assertEqual(RelayCommand.objects.count(), 0)

    def test_inactive_plan_is_not_tracked(self):
        self.history()
        plan = EnergyPlan.objects.create(
            meter=self.meter, mode=EnergyPlan.MODE_DAILY, target_kwh=5, is_active=False
        )
        self.assertEqual(energy_plan_status(plan, self.now)["status"], "INACTIF")
        self.assertEqual(evaluate_energy_plans(self.meter, self.now), [])

    def test_consumption_between_returns_zero_without_any_reading(self):
        start = datetime(2026, 3, 10, 0, 0, tzinfo=self.local)
        self.assertEqual(consumption_between(self.meter, start, self.now), 0.0)


class EnergyPlanApiTests(TestCase):
    """Contrat HTTP de /api/energy-plans/ (création, suivi, mise à jour, suppression)."""

    def setUp(self):
        self.user = User.objects.create_user(username="plan-api")
        sector = Sector.objects.create(name="Goma - Karisimbi", territory="Goma")
        self.meter = Meter.objects.create(
            meter_id="VSF-PLAN-2",
            sector=sector,
            owner_open_id="plan-api",
            device_status="ONLINE",
            balance_kwh=15,
            subscriber_code="16985283257989916678",
            subscriber_first_name="Ndabereye",
            subscriber_last_name="ALFAJIRI",
        )
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_create_list_update_and_delete_a_daily_plan(self):
        created = self.client.post("/api/energy-plans/", {"mode": "DAILY", "target_kwh": "10"}, format="json")
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.data["target_kwh"], 10.0)
        self.assertEqual(created.data["period_label"], "aujourd'hui")
        self.assertEqual(created.data["warning_percentage"], 80)

        listing = self.client.get("/api/energy-plans/")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(len(listing.data["plans"]), 1)
        self.assertEqual(listing.data["max_plans"], 10)
        self.assertEqual([entry["code"] for entry in listing.data["modes"]], ["DAILY", "WINDOW"])

        plan_id = created.data["id"]
        updated = self.client.patch(f"/api/energy-plans/{plan_id}/", {"is_active": False, "target_kwh": "7.5"}, format="json")
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.data["target_kwh"], 7.5)
        self.assertFalse(updated.data["is_active"])
        self.assertEqual(updated.data["status"], "INACTIF")

        self.assertEqual(self.client.delete(f"/api/energy-plans/{plan_id}/").status_code, 204)
        self.assertEqual(self.client.get("/api/energy-plans/").data["plans"], [])

    def test_window_plan_needs_consistent_hours(self):
        missing = self.client.post("/api/energy-plans/", {"mode": "WINDOW", "target_kwh": 2}, format="json")
        self.assertEqual(missing.status_code, 400)
        inverted = self.client.post(
            "/api/energy-plans/", {"mode": "WINDOW", "target_kwh": 2, "start_hour": 22, "end_hour": 6}, format="json"
        )
        self.assertEqual(inverted.status_code, 400)
        out_of_range = self.client.post(
            "/api/energy-plans/", {"mode": "WINDOW", "target_kwh": 2, "start_hour": 0, "end_hour": 24}, format="json"
        )
        self.assertEqual(out_of_range.status_code, 400)
        ok = self.client.post(
            "/api/energy-plans/", {"mode": "WINDOW", "target_kwh": 2, "start_hour": 18, "end_hour": 22}, format="json"
        )
        self.assertEqual(ok.status_code, 201)
        self.assertEqual(ok.data["period_label"], "de 18:00 à 22:00")
        self.assertEqual(ok.data["start_hour"], 18)

    def test_deleting_a_plan_also_removes_its_quota_alerts(self):
        """Supprimer un programme ne doit pas laisser d'alerte orpheline sur lui.

        Les alertes de quota portent l'identifiant du programme
        (PLAN_QUOTA_DEPASSE_<id>) : sans le programme elles resteraient affichees
        comme alertes en cours. Les alertes sans rapport sont conservees.
        """
        plan = EnergyPlan.objects.create(meter=self.meter, mode=EnergyPlan.MODE_DAILY, target_kwh=1)
        Alert.objects.create(meter=self.meter, kind=f"PLAN_QUOTA_DEPASSE_{plan.id}", severity="CRITICAL", message="Quota depasse.")
        Alert.objects.create(meter=self.meter, kind="SOLDE_BAS", severity="WARNING", message="Solde bas.")

        self.assertEqual(self.client.delete(f"/api/energy-plans/{plan.id}/").status_code, 204)
        self.assertFalse(Alert.objects.filter(meter=self.meter, kind__startswith="PLAN_QUOTA_").exists())
        self.assertTrue(Alert.objects.filter(meter=self.meter, kind="SOLDE_BAS").exists())


    def test_invalid_targets_and_modes_are_rejected(self):
        for payload in (
            {"mode": "DAILY", "target_kwh": 0},
            {"mode": "DAILY", "target_kwh": "abc"},
            {"mode": "HORAIRE", "target_kwh": 5},
            {"mode": "DAILY", "target_kwh": 200000},
            {"mode": "DAILY", "target_kwh": 5, "warning_percentage": 150},
        ):
            response = self.client.post("/api/energy-plans/", payload, format="json")
            self.assertEqual(response.status_code, 400, payload)

    def test_plans_are_limited_per_meter(self):
        for index in range(10):
            response = self.client.post("/api/energy-plans/", {"mode": "DAILY", "target_kwh": 5 + index}, format="json")
            self.assertEqual(response.status_code, 201)
        extra = self.client.post("/api/energy-plans/", {"mode": "DAILY", "target_kwh": 5}, format="json")
        self.assertEqual(extra.status_code, 400)
        self.assertIn("10", str(extra.data["detail"]))

    def test_another_subscriber_cannot_touch_the_plan(self):
        plan = EnergyPlan.objects.create(meter=self.meter, mode=EnergyPlan.MODE_DAILY, target_kwh=10)
        self.client.force_authenticate(User.objects.create_user(username="other-plan-user"))
        self.assertEqual(self.client.get("/api/energy-plans/").status_code, 403)
        self.assertEqual(self.client.patch(f"/api/energy-plans/{plan.id}/", {"is_active": False}, format="json").status_code, 403)
        self.assertEqual(self.client.delete(f"/api/energy-plans/{plan.id}/").status_code, 403)
        self.assertTrue(EnergyPlan.objects.filter(pk=plan.id).exists())

    def test_anonymous_access_is_refused(self):
        self.assertEqual(APIClient().get("/api/energy-plans/").status_code, 401)
        self.assertEqual(APIClient().post("/api/energy-plans/", {"mode": "DAILY", "target_kwh": 3}, format="json").status_code, 401)

    def test_dashboard_payload_exposes_the_plan_states(self):
        EnergyPlan.objects.create(meter=self.meter, mode=EnergyPlan.MODE_DAILY, target_kwh=10)
        response = self.client.get("/api/dashboard/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["energy_plans"]), 1)
        self.assertEqual(response.data["energy_plans"][0]["target_kwh"], 10.0)
        self.assertIn("status", response.data["energy_plans"][0])


class AssistantKnowledgeTests(TestCase):
    """Agent IA : conseils d'usage répondus, données réelles respectées."""

    def setUp(self):
        self.local = ZoneInfo(settings.TIME_ZONE)
        sector = Sector.objects.create(name="Goma - Karisimbi", territory="Goma")
        self.meter = Meter.objects.create(
            meter_id="VSF-ASSIST-1",
            sector=sector,
            device_status="ONLINE",
            balance_kwh=Decimal("12.5"),
            power_w=440,
            subscriber_code="16985283257989916679",
            subscriber_first_name="Ndabereye",
            subscriber_last_name="ALFAJIRI",
        )
        for index, energy in enumerate((100, 104, 109)):
            Telemetry.objects.create(
                meter=self.meter,
                message_id=f"assist-{index}",
                applied_at=timezone.now() - timedelta(days=2 - index),
                voltage_v=220,
                current_a=2,
                power_w=440,
                energy_kwh=energy,
                balance_kwh=Decimal("12.5"),
                relay_status="ON",
                signal_gsm=86,
            )

    def ask(self, question):
        return local_answer(self.meter, question)["answer"]

    def test_saving_question_is_answered_with_concrete_tips_and_real_balance(self):
        answer = self.ask("Comment puis-je économiser mon énergie ?")
        self.assertNotIn("Je ne peux pas", answer)
        self.assertIn("12,50 kWh", answer)
        self.assertIn("veille", answer.lower())
        self.assertIn("LED", answer)

    def test_management_question_points_to_the_energy_program(self):
        answer = self.ask("Comment gérer ma consommation avec un objectif ?")
        self.assertIn("Programme d'énergie", answer)
        self.assertNotIn("Je ne peux pas", answer)

    def test_appliance_question_lists_indicative_powers(self):
        answer = self.ask("Quel appareil consomme le plus dans la maison ?")
        self.assertIn("Fer à repasser", answer)
        self.assertIn("indicatif", answer.lower())
        self.assertIn("FC", answer)

    def test_quota_question_reports_the_real_plan(self):
        EnergyPlan.objects.create(meter=self.meter, mode=EnergyPlan.MODE_DAILY, target_kwh=10)
        answer = self.ask("Où en est mon programme d'énergie aujourd'hui ?")
        self.assertIn("Vos programmes d'énergie", answer)
        self.assertIn("10,00 kWh", answer)

    def test_billing_question_uses_the_real_tariff(self):
        answer = self.ask("Quel est le prix du kWh en FC ?")
        self.assertIn("625 FC", answer)
        self.assertIn("12,50 kWh", answer)

    def test_out_of_scope_question_is_refused_honestly(self):
        answer = self.ask("Donne-moi le numéro de téléphone du président de la RDC")
        self.assertIn("Je ne peux pas", answer)

    def test_system_prompt_carries_rules_and_only_relevant_cards(self):
        from .assistant import search_cards

        prompt = system_prompt(search_cards("Comment recharger avec M-Pesa ?"))
        self.assertIn("RÈGLES", prompt)
        self.assertIn("Recharger par mobile money", prompt)
        # Aucune donnée d'identité de l'abonné dans le prompt : les valeurs viennent des outils.
        self.assertNotIn("ALFAJIRI", prompt)
        self.assertNotIn(self.meter.subscriber_code, prompt)

    def test_tools_are_read_only_and_scoped_to_the_meter(self):
        EnergyPlan.objects.create(meter=self.meter, mode=EnergyPlan.MODE_WINDOW, target_kwh=2, start_hour=18, end_hour=22)
        self.assertEqual(run_tool(self.meter, "solde_actuel", {})["solde_kwh"], 12.5)
        self.assertEqual(run_tool(self.meter, "mes_programmes", {})["programmes"][0]["objectif_kwh"], 2.0)
        # Outil inconnu ou argument étranger (autre compteur) : ignoré, jamais exécuté.
        self.assertEqual(run_tool(self.meter, "recharger", {"kwh": 100}), {"erreur": "outil inconnu"})
        self.assertIn("kwh", run_tool(self.meter, "consommation_recente", {"periode": "7j", "meter_id": "AUTRE"}))
        balance = Meter.objects.get(pk=self.meter.pk).balance_kwh
        self.assertEqual(balance, Decimal("12.5"))
