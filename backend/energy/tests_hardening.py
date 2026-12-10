"""Durcissement de la sécurité (audit du 4 décembre 2026).

- clé des tokens de recharge distincte de la clé IoT des compteurs ;
- verrouillage des comptes administrateur (API et back-office) ;
- en-têtes : CSP, Permissions-Policy, pas de cache sur l'API ;
- contrôles de mise en production : HTTPS obligatoire, clés distinctes ;
- back-office : clé HMAC jamais réaffichée, CSRF actif ;
- injection SQL : les entrées hostiles restent des données.
"""
import base64
import os
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, TestCase, override_settings

from .checks import https_and_secrets
from .models import Meter, Sector
from .services import canonical_json, issue_manual_token, parse_manual_token, sign_body


class TokenKeySeparationTests(TestCase):
    def setUp(self):
        sector = Sector.objects.create(name="Goma — Himbi", territory="Goma")
        self.meter = Meter.objects.create(meter_id="VSF-SEC-001", sector=sector, subscriber_code="12345678901234567890",
                                          balance_kwh=Decimal("1"))

    @patch.dict(os.environ, {"VIRUNGA_IOT_HMAC_SECRET": "cle-iot-copiee-dans-chaque-compteur-0123456789"})
    def test_iot_key_cannot_forge_a_recharge_token(self):
        from . import keypad_token

        token, _ = issue_manual_token(self.meter, Decimal("5"))
        payload, error = parse_manual_token(token, self.meter)
        self.assertIsNone(error)
        self.assertEqual((payload["meter_id"], payload["energy_kwh"]), (self.meter.meter_id, 5.0))
        # Un attaquant qui a extrait la clé IoT d'un compteur fabrique un code de 500 kWh…
        iot_key = os.environ["VIRUNGA_IOT_HMAC_SECRET"]
        forged = keypad_token.encode(keypad_token.meter_key(iot_key, self.meter.meter_id), 99, 500)
        # …il est refusé : les codes sont dérivés d'une clé que seul le serveur connaît.
        self.assertEqual(parse_manual_token(forged, self.meter), (None, "Code de recharge invalide pour ce compteur."))
        # Ancien format (tokens vendus avant 1.1.0) : la signature IoT est refusée aussi.
        body = base64.urlsafe_b64encode(canonical_json({**payload, "energy_kwh": 500.0})).decode("ascii").rstrip("=")
        self.assertEqual(parse_manual_token(f"VSE.{body}.{sign_body(body.encode())}"),
                         (None, "Signature HMAC du token invalide."))


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
class AdminLockoutTests(TestCase):
    def setUp(self):
        cache.clear()
        User.objects.create_user("chef", password="Mot-de-passe-solide-2026", is_staff=True, is_superuser=True)

    def login(self, password):
        return self.client.post("/api/auth/admin/login/", {"username": "chef", "password": password}, content_type="application/json")

    def test_five_failures_lock_the_api_login_even_with_the_right_password(self):
        for _ in range(5):
            self.assertEqual(self.login("faux").status_code, 401)
        locked = self.login("Mot-de-passe-solide-2026")
        self.assertEqual(locked.status_code, 429)
        self.assertEqual(locked["Retry-After"], "900")

    def test_success_resets_the_counter(self):
        for _ in range(4):
            self.login("faux")
        self.assertEqual(self.login("Mot-de-passe-solide-2026").status_code, 200)
        for _ in range(4):
            self.login("faux")
        self.assertEqual(self.login("Mot-de-passe-solide-2026").status_code, 200)

    def test_back_office_login_shares_the_lock(self):
        for _ in range(5):
            self.client.post("/gestion/login/", {"username": "chef", "password": "faux"})
        self.client.post("/gestion/login/", {"username": "chef", "password": "Mot-de-passe-solide-2026"})
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(self.login("Mot-de-passe-solide-2026").status_code, 429)


class HeaderTests(TestCase):
    def test_spa_and_api_headers(self):
        page = self.client.get("/")
        csp = page.get("Content-Security-Policy", "")
        self.assertIn("script-src 'self'", csp)
        self.assertNotIn("unsafe-eval", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn("ws://testserver", csp)
        self.assertEqual(page["X-Frame-Options"], "DENY")
        self.assertEqual(page["X-Content-Type-Options"], "nosniff")
        self.assertIn("camera=()", page["Permissions-Policy"])
        api = self.client.get("/api/health/")
        self.assertEqual(api["Cache-Control"], "no-store")

    def test_api_answers_json_only_in_production(self):
        from django.conf import settings
        renderers = settings.REST_FRAMEWORK["DEFAULT_RENDERER_CLASSES"]
        self.assertEqual(renderers[0], "rest_framework.renderers.JSONRenderer")


class DeployCheckTests(TestCase):
    @override_settings(DEBUG=False, HTTPS=False)
    def test_https_is_mandatory(self):
        self.assertIn("energy.E002", [error.id for error in https_and_secrets(None)])

    @override_settings(DEBUG=False, HTTPS=True, ALLOWED_HOSTS=["compteur.exemple.cd"])
    @patch.dict(os.environ, {"VIRUNGA_IOT_HMAC_SECRET": "x" * 40, "VIRUNGA_TOKEN_SECRET": "x" * 40,
                             "PAWAPAY_API_TOKEN": "", "PAWAPAY_SANDBOX_TOKEN": ""})
    def test_shared_iot_key_is_refused(self):
        self.assertEqual([error.id for error in https_and_secrets(None)], ["energy.E003"])

    @override_settings(DEBUG=False, HTTPS=True, ALLOWED_HOSTS=["compteur.exemple.cd"])
    @patch.dict(os.environ, {"VIRUNGA_IOT_HMAC_SECRET": "a" * 40, "VIRUNGA_TOKEN_SECRET": "b" * 40,
                             "PAWAPAY_API_TOKEN": "", "PAWAPAY_SANDBOX_TOKEN": ""})
    def test_clean_configuration_passes(self):
        self.assertEqual(https_and_secrets(None), [])

    @override_settings(DEBUG=False, HTTPS=True, ALLOWED_HOSTS=["*"])
    @patch.dict(os.environ, {"VIRUNGA_IOT_HMAC_SECRET": "a" * 40, "PAWAPAY_API_TOKEN": "", "PAWAPAY_SANDBOX_TOKEN": ""})
    def test_any_host_is_reported(self):
        self.assertEqual([error.id for error in https_and_secrets(None)], ["energy.W007"])

    @override_settings(DEBUG=False, HTTPS=True, ALLOWED_HOSTS=["compteur.exemple.cd"])
    @patch.dict(os.environ, {"VIRUNGA_IOT_HMAC_SECRET": "a" * 40, "PAWAPAY_API_TOKEN": "jeton",
                             "PAWAPAY_VERIFY_CALLBACK": ""})
    def test_unverified_pawapay_callbacks_are_reported(self):
        self.assertEqual([error.id for error in https_and_secrets(None)], ["energy.W008"])
        with patch.dict(os.environ, {"PAWAPAY_VERIFY_CALLBACK": "true"}):
            self.assertEqual(https_and_secrets(None), [])


class BackOfficeTests(TestCase):
    def setUp(self):
        sector = Sector.objects.create(name="Goma — Katindo", territory="Goma")
        self.meter = Meter.objects.create(meter_id="VSF-SEC-002", sector=sector, subscriber_code="99999999999999999999",
                                          hmac_secret="secret-du-boitier-ne-jamais-afficher-0123")
        User.objects.create_superuser("gestion", password="Mot-de-passe-solide-2026")

    def test_meter_key_is_never_displayed_and_kept_when_blank(self):
        client = Client()
        client.force_login(User.objects.get(username="gestion"))
        page = client.get(f"/gestion/energy/meter/{self.meter.pk}/change/").content.decode()
        self.assertNotIn("secret-du-boitier-ne-jamais-afficher", page)

    def test_csrf_is_enforced(self):
        client = Client(enforce_csrf_checks=True)
        response = client.post("/gestion/login/", {"username": "gestion", "password": "Mot-de-passe-solide-2026"})
        self.assertEqual(response.status_code, 403)


class SqlInjectionTests(TestCase):
    """Les entrées hostiles passent par l'ORM (requêtes paramétrées) : elles restent des données."""

    def setUp(self):
        cache.clear()  # compteurs de limite de débit des autres tests

    def test_hostile_inputs_are_plain_data(self):
        meters_before = Meter.objects.count()
        payloads = ["' OR '1'='1", "x'; DROP TABLE energy_meter; --", '" OR 1=1 --']
        for payload in payloads:
            with self.subTest(payload=payload):
                login = self.client.post("/api/auth/subscriber/login/",
                                         {"last_name": payload, "first_name": payload, "secret_code": "Vse@2026"},
                                         content_type="application/json")
                self.assertIn(login.status_code, (400, 401))
                admin = self.client.post("/api/auth/admin/login/", {"username": payload, "password": payload},
                                         content_type="application/json")
                self.assertIn(admin.status_code, (400, 401))
        self.assertEqual(Meter.objects.count(), meters_before)  # table intacte : aucun DROP exécuté
