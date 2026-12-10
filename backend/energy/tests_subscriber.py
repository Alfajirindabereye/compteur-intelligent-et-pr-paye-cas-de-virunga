"""Tests des modules « Inscription / Connexion abonné » et « alertes de seuil ».

Couverture :
- inscription : sauvegarde de l'abonné, association du code compteur au profil,
  redirection directe vers le tableau de bord, refus des codes inconnus/déjà pris ;
- connexion après inscription (le contrat de login ne change pas) ;
- tâche de fond ``alert_sweep`` : un compteur SILENCIEUX est alerté quand même,
  sans doublon ni renvoi pour le même cycle de recharge.
"""
import json
import os
import uuid
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from .models import Alert, Meter, Sector, Subscriber, Telemetry
from .services import sweep_credit_alerts

METER_CODE = "11112222333344445555"
UNKNOWN_CODE = "99998888777766665555"

SECRET = "Lac#2026"
REGISTRATION = {
    "last_name": "Alfajiri",
    "middle_name": "Bahati",
    "first_name": "Neema",
    "meter_code": METER_CODE,
    "city": "Goma",
    "locality": "Himbi",
    "avenue": "du Lac",
    "parcel_number": "12",
    "landmark": "",
    "phone": "0993 456 789",
    "responsible_1_name": "Neema Alfajiri",
    "phone_2": "0970 111 222",
    "responsible_2_name": "Furaha Alfajiri",
    "email": "alfajiri@example.com",
    "sector": "Goma — Karisimbi",
    "secret_code": SECRET,
}
LOGIN = {"last_name": "Alfajiri", "first_name": "Neema", "secret_code": SECRET}


class SubscriberRegistrationApiTests(TestCase):
    """Module « Inscription » : le compteur est pré-provisionné par Virunga, jamais créé ici."""

    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.client = APIClient()
        self.sector = Sector.objects.create(name="Goma — Karisimbi", territory="Goma")
        self.meter = Meter.objects.create(
            meter_id="VSF-REG-001",
            sector=self.sector,
            device_status="ONLINE",
            balance_kwh=18.42,
            subscriber_code=METER_CODE,
        )

    def register(self, **overrides):
        payload = {**REGISTRATION, **overrides}
        return self.client.post("/api/auth/subscriber/register/", payload, format="json")

    def test_registration_saves_subscriber_links_code_and_opens_the_dashboard(self):
        response = self.register()
        self.assertEqual(response.status_code, 201)

        # 1) L'abonné est sauvegardé en base, avec localisation, WhatsApp et e-mail.
        subscriber = Subscriber.objects.get(meter=self.meter)
        self.assertEqual(subscriber.meter_code, METER_CODE)
        self.assertEqual(subscriber.first_name, "Neema")
        self.assertEqual(subscriber.whatsapp_phone, "+243993456789")
        self.assertEqual(subscriber.email, "alfajiri@example.com")
        self.assertEqual(subscriber.middle_name, "Bahati")
        self.assertEqual(subscriber.whatsapp_phone_2, "+243970111222")
        self.assertEqual(subscriber.parcel_number, "12")
        self.assertEqual(subscriber.address, "Av. du Lac n° 12, Himbi, Goma")
        self.assertNotIn(SECRET, subscriber.secret_hash)
        self.assertEqual(subscriber.territory, "Goma")
        self.assertEqual(subscriber.sector, self.sector)
        self.assertTrue(subscriber.whatsapp_alerts_enabled)
        self.assertTrue(subscriber.email_alerts_enabled)

        # 2) Le code compteur unique est associé au profil utilisateur.
        self.meter.refresh_from_db()
        self.assertEqual(self.meter.subscriber_first_name, "Neema")
        self.assertEqual(self.meter.subscriber_last_name, "Alfajiri Bahati")
        self.assertEqual(self.meter.subscriber_email, "alfajiri@example.com")
        self.assertEqual(self.meter.subscriber_phone, "+243993456789")
        self.assertEqual(self.meter.owner_open_id, "meter-VSF-REG-001")
        self.assertTrue(User.objects.filter(username="meter-VSF-REG-001").exists())

        # 3) Redirection directe vers le tableau de bord : le jeton est déjà valable.
        fresh = APIClient()
        fresh.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access_token']}")
        self.assertEqual(fresh.get("/api/dashboard/").status_code, 200)
        self.assertTrue(response.data["registered"])
        self.assertEqual(sorted(response.data["channels"]), ["email", "sms", "telegram", "whatsapp"])

    def test_unknown_meter_code_is_refused_and_saves_nothing(self):
        response = self.register(meter_code=UNKNOWN_CODE)
        self.assertEqual(response.status_code, 404)
        self.assertIn("inconnu", response.data["detail"])
        self.assertFalse(Subscriber.objects.filter(meter=self.meter).exists())
        self.meter.refresh_from_db()
        self.assertEqual(self.meter.subscriber_email, "")

    def test_already_claimed_meter_returns_conflict_and_keeps_one_profile(self):
        self.assertEqual(self.register().status_code, 201)
        again = self.register()
        self.assertEqual(again.status_code, 409)
        self.assertIn("déjà un compte", again.data["detail"])
        self.assertEqual(Subscriber.objects.filter(meter=self.meter).count(), 1)

    def test_invalid_fields_are_refused(self):
        self.assertEqual(self.register(meter_code="12345").status_code, 400)
        self.assertEqual(self.register(phone="12").status_code, 400)
        self.assertEqual(self.register(first_name="N").status_code, 400)
        self.assertEqual(self.register(email="pas-un-email").status_code, 400)
        # Les deux responsables doivent avoir des numéros distincts.
        cache.clear()
        same = self.register(phone_2="+243 993 456 789")
        self.assertEqual(same.status_code, 400)
        self.assertIn("phone_2", same.data)
        # Adresse complète : ville, avenue et numéro de parcelle obligatoires.
        for field in ("city", "avenue", "parcel_number", "phone_2"):
            cache.clear()
            self.assertEqual(self.register(**{field: ""}).status_code, 400, field)
        # Code secret : 8 caractères mêlant lettres, chiffres et un signe, sans le nom.
        for code in ("Ab#12", "abcdefgh", "abcd1234", "abcd#efg", "1234#567", "Ab#1 234", "Ab#123456", "Alfa#123"):
            cache.clear()  # la limite de 10 inscriptions/min n'est pas l'objet de ce test
            response = self.register(secret_code=code)
            self.assertEqual(response.status_code, 400, code)
            self.assertIn("secret_code", response.data, code)
        self.assertFalse(Subscriber.objects.filter(meter=self.meter).exists())

    def test_optional_fields_can_be_left_empty(self):
        optional = ("middle_name", "locality", "landmark", "responsible_1_name", "responsible_2_name", "email", "sector")
        payload = {key: value for key, value in REGISTRATION.items() if key not in optional}
        response = self.client.post("/api/auth/subscriber/register/", payload, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(Subscriber.objects.get(meter=self.meter).email, "")

    def test_login_with_names_and_secret_after_registration(self):
        self.register()
        login = APIClient().post("/api/auth/subscriber/login/", LOGIN, format="json")
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.data["subscriber"]["email"], "alfajiri@example.com")
        self.assertEqual(login.data["subscriber"]["phone_2"], "+243970111222")
        # Le code compteur n'est plus nécessaire ; accents et casse sont tolérés.
        accented = APIClient().post("/api/auth/subscriber/login/",
                                    {**LOGIN, "last_name": "ALFAJÏRI", "first_name": "neema"}, format="json")
        self.assertEqual(accented.status_code, 200)

        # Une mise à jour des coordonnées garde le profil d'abonné synchronisé.
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access_token']}")
        updated = client.post("/api/profile/", {"phone": "+243 970 000 111"}, format="json")
        self.assertEqual(updated.status_code, 200)
        subscriber = Subscriber.objects.get(meter=self.meter)
        self.assertEqual(subscriber.whatsapp_phone, "+243970000111")

    def test_remember_me_sets_a_30_day_cookie_otherwise_a_session_cookie(self):
        self.register()
        remembered = APIClient().post("/api/auth/subscriber/login/", {**LOGIN, "remember": True}, format="json")
        self.assertEqual(remembered.cookies["vse_refresh"]["max-age"], 30 * 24 * 3600)
        self.assertTrue(remembered.cookies["vse_refresh"]["httponly"])
        self.assertEqual(remembered.cookies["vse_refresh"]["samesite"], "Lax")
        # Case décochée par défaut : cookie de session (effacé à la fermeture du navigateur).
        session_only = APIClient().post("/api/auth/subscriber/login/", LOGIN, format="json")
        self.assertEqual(session_only.status_code, 200)
        self.assertFalse(session_only.data["remember"])
        self.assertEqual(session_only.cookies["vse_refresh"]["max-age"], "")
        self.assertEqual(session_only.cookies["vse_refresh"]["expires"], "")
        # La rotation conserve le choix de l'abonné.
        client = APIClient()
        client.cookies["vse_refresh"] = session_only.cookies["vse_refresh"].value
        refreshed = client.post("/api/auth/token/refresh/", {}, format="json")
        self.assertEqual(refreshed.status_code, 200)
        self.assertFalse(refreshed.data["remember"])

    def test_homonyms_are_told_apart_by_their_secret_code(self):
        self.register()
        other_meter = Meter.objects.create(meter_id="VSF-REG-002", sector=self.sector, subscriber_code="11112222333344446666")
        # Même nom et même code : refusé (la connexion serait ambiguë).
        cache.clear()
        clash = self.register(meter_code=other_meter.subscriber_code, phone="0991 000 001", phone_2="0991 000 002")
        self.assertEqual(clash.status_code, 400)
        cache.clear()
        ok = self.register(meter_code=other_meter.subscriber_code, phone="0991 000 001", phone_2="0991 000 002",
                           secret_code="Mer!2027")
        self.assertEqual(ok.status_code, 201)
        first = APIClient().post("/api/auth/subscriber/login/", LOGIN, format="json")
        second = APIClient().post("/api/auth/subscriber/login/", {**LOGIN, "secret_code": "Mer!2027"}, format="json")
        self.assertEqual(first.data["subscriber"]["meter_id"], "VSF-REG-001")
        self.assertEqual(second.data["subscriber"]["meter_id"], "VSF-REG-002")

    def test_activation_of_a_profile_without_secret(self):
        # Profil antérieur (créé par la migration de rattrapage) : non activé.
        Subscriber.objects.create(meter=self.meter, meter_code=METER_CODE, first_name="Neema",
                                  last_name="Alfajiri", email="", whatsapp_phone="")
        refused = APIClient().post("/api/auth/subscriber/login/", LOGIN, format="json")
        self.assertEqual(refused.status_code, 401)
        # Message neutre : il ne dit pas que ce profil existe sans code.
        self.assertEqual(refused.data["detail"], "Identifiants incorrects.")
        # La création du compte ACTIVE ce profil (pas de 409, pas de doublon).
        self.assertEqual(self.register().status_code, 201)
        self.assertEqual(Subscriber.objects.filter(meter=self.meter).count(), 1)
        login = APIClient().post("/api/auth/subscriber/login/", LOGIN, format="json")
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.data["subscriber"]["first_name"], "Neema")


class CreditAlertSweepTests(TestCase):
    """Filet de sécurité périodique : un compteur silencieux est alerté quand même."""

    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.sector = Sector.objects.create(name="Goma — Karisimbi", territory="Goma")
        self.meter = Meter.objects.create(
            meter_id="VSF-SWEEP-001",
            sector=self.sector,
            owner_open_id="subscriber",
            device_status="ONLINE",
            balance_kwh=2.5,
            subscriber_code="12345678901234567890",
            subscriber_first_name="Amani",
            subscriber_last_name="Kambale",
            subscriber_email="amani.kambale@example.com",
            subscriber_phone="0993 456 789",
        )
        # Plein du cycle : 18,42 kWh. Le solde courant (2,5) représente 13,6 % → seuil 15 franchi.
        Telemetry.objects.create(
            meter=self.meter,
            message_id=str(uuid.uuid4()),
            applied_at=timezone.now() - timedelta(minutes=30),
            voltage_v=Decimal("220"), current_a=Decimal("1"), power_w=Decimal("300"),
            energy_kwh=Decimal("1"), balance_kwh=Decimal("18.42"), relay_status="ON", signal_gsm=70,
        )

    def test_sweep_alerts_silent_meter_then_never_duplicates(self):
        twilio = {
            "TWILIO_ACCOUNT_SID": "ACtest", "TWILIO_AUTH_TOKEN": "secret",
            "TWILIO_SMS_FROM": "+150****0006", "TWILIO_WHATSAPP_FROM": "+141****8886",
            "WHATSAPP_CLOUD_TOKEN": "", "WHATSAPP_PHONE_NUMBER_ID": "",
        }
        with override_settings(EMAIL_HOST_USER="alertes@gmail.com", EMAIL_HOST_PASSWORD="app-password"), \
                patch.dict(os.environ, twilio, clear=False), \
                patch("energy.notifications._post", return_value=(201, {"sid": "SM1"})) as post:
            first = sweep_credit_alerts()
            kinds = sorted(Alert.objects.filter(meter=self.meter, kind__startswith="CREDIT_SEUIL_").values_list("kind", flat=True))
            self.assertEqual(kinds, ["CREDIT_SEUIL_15"])
            # Le balayage parcourt TOUS les compteurs (dont celui semé par la migration de démo).
            self.assertEqual(first["checked"], Meter.objects.count())
            self.assertGreaterEqual(first["notified"], 1)
            to_subscriber = [message for message in mail.outbox if message.to == ["amani.kambale@example.com"]]
            self.assertEqual(len(to_subscriber), 1)
            self.assertIn("seuil 15 %", to_subscriber[0].body)
            self.assertGreaterEqual(post.call_count, 1)

            # Deuxième balayage : même cycle, aucune alerte ni envoi supplémentaires.
            calls_before = post.call_count
            outbox_before = len(mail.outbox)
            second = sweep_credit_alerts()
            self.assertEqual(second["alerts_created"], 0)
            self.assertEqual(second["notified"], 0)
            self.assertEqual(post.call_count, calls_before)
            self.assertEqual(len(mail.outbox), outbox_before)

    def test_management_command_prints_json_summary(self):
        out = StringIO()
        call_command("alert_sweep", stdout=out)
        payload = json.loads(out.getvalue().strip())
        self.assertEqual(sorted(payload), ["alerts_created", "at", "checked", "meters_gone_offline", "notified", "pending_recharges", "relay_commands_expired"])
        self.assertEqual(payload["pending_recharges"], {"rechecked": 0, "applied": 0, "failed": 0, "expired": 0})
        self.assertEqual(payload["checked"], Meter.objects.count())
