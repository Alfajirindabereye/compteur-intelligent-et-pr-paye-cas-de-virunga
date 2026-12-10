"""Sécurité des accès (lot C) : routes publiques, IDOR, sessions, blocage, code oublié.

- chaque route ``/api/`` est parcourue AUTOMATIQUEMENT : hors de la courte liste publique,
  un visiteur anonyme est refusé (401/403), en GET comme en POST ; une route ajoutée plus
  tard est donc testée sans rien écrire ;
- un abonné A n'atteint jamais les données de l'abonné B (403/404), un revendeur ne voit
  que ses ventes ;
- « Se souvenir de moi » : décoché = cookie de session, coché = 30 jours ; HttpOnly, Lax ;
- 5 échecs bloquent 15 min, même pour un nom inconnu, avec un message neutre ;
- chaque connexion ouvre une session neuve, la déconnexion la détruit ;
- « Code oublié » : lien à usage unique, qui expire, envoyé seulement aux contacts enregistrés.
"""
import os
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from django.urls import URLPattern, URLResolver, get_resolver
from django.utils import timezone
from rest_framework.test import APIClient

from config.asgi import application

from .code_reset import make_reset_token
from .models import Alert, AuthSession, Meter, Recharge, Reseller, Sector, Subscriber

# Routes ouvertes sans connexion, et pourquoi.
PUBLIC_ROUTES = {
    "api/health/": "supervision (Docker)",
    "api/iot/telemetry": "compteur, signature HMAC obligatoire",
    "api/iot/telemetry/batch": "compteur, signature HMAC obligatoire",
    "api/auth/subscriber/login/": "connexion",
    "api/auth/subscriber/register/": "inscription",
    "api/auth/subscriber/code-oublie/": "code oublié",
    "api/auth/subscriber/nouveau-code/": "code oublié (lien signé)",
    "api/auth/token/refresh/": "session : cookie HTTP-only",
    "api/auth/subscriber/logout/": "déconnexion",
    "api/auth/admin/login/": "connexion du personnel",
    "api/auth/admin/refresh/": "session : cookie HTTP-only",
    "api/auth/admin/logout/": "déconnexion",
    "api/auth/reseller/register/": "inscription revendeur",
    "api/auth/reseller/login/": "connexion revendeur",
    "api/auth/reseller/refresh/": "session : cookie HTTP-only",
    "api/auth/reseller/logout/": "déconnexion",
    "api/payments/flutterwave/webhook/": "webhook signé (verif-hash)",
    "api/payments/flutterwave/verify/": "retour de paiement, revérifié auprès du prestataire",
    "api/payments/pawapay/callback/": "webhook, revérifié auprès de PawaPay",
    "api/webhooks/whatsapp/": "accusés de réception signés (X-Hub-Signature-256)",
    "api/webhooks/twilio/status/": "accusés de réception signés (X-Twilio-Signature)",
    "api/news/": "actualités de la page d'accueil (lecture seule)",
    "api/news/<pk>/": "actualités de la page d'accueil (lecture seule)",
    "api/schema/": "documentation OpenAPI (développement, ou DJANGO_API_DOCS=true)",
    "api/docs/": "documentation OpenAPI (développement, ou DJANGO_API_DOCS=true)",
}
SAMPLE_VALUES = {"pk": "1", "deposit_id": "x", "alert_id": "1", "broadcast_id": "1", "reseller_id": "1",
                 "kind": "document", "meter_code": "11112222333344445555", "recharge_id": "1", "format": "json"}


def api_routes():
    """Toutes les routes /api/ : (motif lisible, adresse d'essai)."""
    found = []

    def walk(patterns, prefix):
        for entry in patterns:
            if isinstance(entry, URLResolver):
                walk(entry.url_patterns, prefix + str(entry.pattern).lstrip("^").rstrip("$"))
            elif isinstance(entry, URLPattern):
                raw = (prefix + str(entry.pattern).lstrip("^").rstrip("$")).replace("\\.", ".")
                if not raw.startswith("api/"):
                    continue
                readable, url = raw, raw
                for name, value in SAMPLE_VALUES.items():
                    for pattern in (f"(?P<{name}>[^/.]+)", f"(?P<{name}>[a-z0-9]+)", f"<int:{name}>", f"<str:{name}>", f"<{name}>"):
                        readable = readable.replace(pattern, f"<{name}>")
                        url = url.replace(pattern, value)
                if "(" in url or "<" in url:
                    continue  # variante de format DRF (.json) : couverte par la route principale
                found.append((readable, "/" + url))

    walk(get_resolver().url_patterns, "")
    return found


class AnonymousAccessTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_every_private_route_refuses_an_anonymous_visitor(self):
        routes = api_routes()
        self.assertGreater(len(routes), 40)
        checked = 0
        for readable, url in routes:
            base = readable.split(".<format>")[0].rstrip("/?") + "/"
            if readable in PUBLIC_ROUTES or base in PUBLIC_ROUTES:
                continue  # route publique (ou sa variante de format .json)
            for method in ("get", "post"):
                with self.subTest(route=readable, method=method):
                    response = getattr(APIClient(), method)(url, {}, format="json")
                    self.assertIn(response.status_code, (401, 403), f"{method.upper()} {url} -> {response.status_code}")
                    checked += 1
        self.assertGreater(checked, 50)

    def test_public_list_has_no_stale_entry(self):
        readable = {route for route, _ in api_routes()}
        self.assertEqual(sorted(set(PUBLIC_ROUTES) - readable), [])

    def test_telemetry_without_signature_is_refused(self):
        response = APIClient().post("/api/iot/telemetry", {"meter_id": "VSF-X"}, format="json")
        self.assertEqual(response.status_code, 401)

    def test_websocket_refuses_an_anonymous_connection(self):
        async def connect(path):
            communicator = WebsocketCommunicator(application, path)
            connected, code = await communicator.connect()
            await communicator.disconnect()
            return connected, code

        for path in ("/ws/telemetry/", "/ws/telemetry/?token=faux"):
            with self.subTest(path=path):
                connected, code = async_to_sync(connect)(path)
                self.assertFalse(connected)
                self.assertEqual(code, 4401)

    def test_no_dev_preview_or_auto_login_remains(self):
        from pathlib import Path

        root = Path(__file__).resolve().parents[2]
        home = (root / "client" / "src" / "pages" / "Home.tsx").read_text(encoding="utf-8")
        self.assertNotIn('get("ui")', home)
        self.assertNotIn("previewDashboard", home)
        for migration in ("0010_backfill_subscribers_demo_pin.py", "0014_identity_backfill_demo_reseller.py"):
            text = (Path(__file__).parent / "migrations" / migration).read_text(encoding="utf-8")
            self.assertNotIn("make_password(", text, migration)


def _register(client, meter_code, last_name, secret, email=""):
    return client.post("/api/auth/subscriber/register/", {
        "last_name": last_name, "middle_name": "", "first_name": "Neema", "meter_code": meter_code,
        "city": "Goma", "locality": "Himbi", "avenue": "du Lac", "parcel_number": "12", "landmark": "",
        "phone": "0993 456 789", "responsible_1_name": "R1", "phone_2": "0970 111 222", "responsible_2_name": "R2",
        "email": email, "sector": "Goma — Karisimbi", "secret_code": secret,
    }, format="json")


class SubscriberIdorTests(TestCase):
    """L'abonné A ne lit ni ne modifie rien de l'abonné B."""

    def setUp(self):
        cache.clear()
        sector = Sector.objects.create(name="Goma — Karisimbi", territory="Goma")
        self.meter_a = Meter.objects.create(meter_id="VSF-IDOR-A", sector=sector, subscriber_code="10000000000000000001")
        self.meter_b = Meter.objects.create(meter_id="VSF-IDOR-B", sector=sector, subscriber_code="20000000000000000002")
        login_a = _register(APIClient(), "10000000000000000001", "Akilimali", "Abc#1234")
        _register(APIClient(), "20000000000000000002", "Bahati", "Bcd#2345")
        self.meter_b.refresh_from_db()
        self.client_a = APIClient()
        self.client_a.credentials(HTTP_AUTHORIZATION=f"Bearer {login_a.data['access_token']}")
        self.recharge_b = Recharge.objects.create(meter=self.meter_b, source=Recharge.SOURCE_APP, energy_kwh=5,
                                                  status=Recharge.STATUS_APPLIED, applied_at=timezone.now(),
                                                  provider_reference="dep-b-1")
        self.alert_b = Alert.objects.create(meter=self.meter_b, kind="CREDIT_SEUIL_15", severity="WARNING", message="B")

    def test_a_cannot_download_the_receipt_of_b(self):
        self.assertIn(self.client_a.get(f"/api/receipts/{self.recharge_b.id}/").status_code, (403, 404))

    def test_a_cannot_acknowledge_an_alert_of_b(self):
        self.assertEqual(self.client_a.post(f"/api/alerts/{self.alert_b.id}/ack/").status_code, 404)
        self.alert_b.refresh_from_db()
        self.assertIsNone(self.alert_b.acknowledged_at)

    def test_a_cannot_follow_a_payment_of_b(self):
        self.assertEqual(self.client_a.get("/api/payments/pawapay/status/dep-b-1/").status_code, 404)

    def test_a_only_ever_sees_its_own_meter(self):
        for url in ("/api/dashboard/", f"/api/dashboard/?meter_id={self.meter_b.meter_id}",
                    f"/api/consumption/?meter_id={self.meter_b.meter_id}", "/api/devices/", "/api/profile/"):
            with self.subTest(url=url):
                response = self.client_a.get(url)
                self.assertEqual(response.status_code, 200)
                body = str(response.data)
                self.assertNotIn("VSF-IDOR-B", body)
                self.assertNotIn("Bahati", body)

    def test_a_cannot_send_a_relay_command_to_b(self):
        response = self.client_a.post("/api/relay/commands/", {"meter_id": "VSF-IDOR-B", "desired_state": "OFF"}, format="json")
        if response.status_code in (200, 201):
            self.assertEqual(response.data.get("meter_id", "VSF-IDOR-A"), "VSF-IDOR-A")
        self.assertFalse(self.meter_b.relay_commands.exists())

    def test_a_subscriber_token_does_not_open_the_admin_or_reseller_spaces(self):
        for url in ("/api/admin/overview/", "/api/admin/resellers/", "/api/admin/notifications/", "/api/reseller/me/"):
            with self.subTest(url=url):
                self.assertEqual(self.client_a.get(url).status_code, 403)


class ResellerIdorTests(TestCase):
    def setUp(self):
        cache.clear()
        sector = Sector.objects.create(name="Goma — Katindo", territory="Goma")
        self.meter = Meter.objects.create(meter_id="VSF-RV-1", sector=sector, subscriber_code="30000000000000000003",
                                          owner_open_id="meter-VSF-RV-1", balance_kwh=2)
        Subscriber.objects.create(meter=self.meter, meter_code="30000000000000000003", last_name="Kambale", first_name="Amani",
                                  whatsapp_phone="+243990000001", city="Goma", locality="Katindo")
        self.client_a = self._reseller("Mumbere", "Rva#2026", "0993 222 331")
        self.client_b = self._reseller("Kavira", "Rvb#2026", "0993 222 332")

    def _reseller(self, last_name, secret, phone):
        from django.core.files.uploadedfile import SimpleUploadedFile

        response = APIClient().post("/api/auth/reseller/register/", {
            "last_name": last_name, "first_name": "Furaha", "phone": phone, "business_name": f"Boutique {last_name}",
            "business_doc_type": "RCCM", "business_doc_number": f"CD/GOM/{last_name}",
            "business_doc_file": SimpleUploadedFile("rccm.pdf", b"%PDF-1.4\n%%EOF", content_type="application/pdf"),
            "shop_city": "Goma", "shop_locality": "Katindo", "shop_avenue": "Mapendo", "shop_number": "8",
            "sales_zone": "Katindo", "secret_code": secret,
        }, format="multipart")
        self.assertEqual(response.status_code, 201, response.data)
        Reseller.objects.filter(last_name=last_name).update(status=Reseller.STATUS_APPROVED)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access_token']}")
        return client

    def test_a_reseller_only_sees_its_own_sales(self):
        with patch("energy.resellers.run_in_background", lambda *a, **k: None):
            sale = self.client_a.post("/api/reseller/sales/", {"meter_code": "30000000000000000003", "amount_cdf": 5000,
                                                              "secret_code": "Rva#2026"}, format="json")
        self.assertEqual(sale.status_code, 201, sale.data)
        self.assertEqual(len(self.client_a.get("/api/reseller/sales/").data["sales"]), 1)
        self.assertEqual(len(self.client_b.get("/api/reseller/sales/").data["sales"]), 0)

    def test_a_reseller_cannot_read_admin_files_or_subscriber_data(self):
        reseller = Reseller.objects.get(last_name="Kavira")
        for url in (f"/api/admin/resellers/{reseller.id}/files/document/", "/api/dashboard/", "/api/admin/resellers/"):
            with self.subTest(url=url):
                self.assertEqual(self.client_a.get(url).status_code, 403)


class SessionTests(TestCase):
    """« Se souvenir de moi », session neuve à la connexion, déconnexion réelle."""

    LOGIN = {"last_name": "Akilimali", "first_name": "Neema", "secret_code": "Abc#1234"}

    def setUp(self):
        cache.clear()
        sector = Sector.objects.create(name="Goma — Karisimbi", territory="Goma")
        Meter.objects.create(meter_id="VSF-SES-1", sector=sector, subscriber_code="40000000000000000004")
        _register(APIClient(), "40000000000000000004", "Akilimali", "Abc#1234", email="neema@example.com")

    def login(self, client=None, **extra):
        return (client or APIClient()).post("/api/auth/subscriber/login/", {**self.LOGIN, **extra}, format="json")

    def test_unticked_box_gives_a_browser_session_cookie(self):
        response = self.login()
        cookie = response.cookies["vse_refresh"]
        self.assertEqual(cookie["max-age"], "")
        self.assertEqual(cookie["expires"], "")
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Lax")
        self.assertFalse(response.data["remember"])

    def test_ticked_box_gives_a_30_day_cookie(self):
        cookie = self.login(remember=True).cookies["vse_refresh"]
        self.assertEqual(cookie["max-age"], 30 * 24 * 3600)
        self.assertTrue(cookie["httponly"])
        session = AuthSession.objects.filter(username="meter-VSF-SES-1", revoked_at__isnull=True).latest("id")
        self.assertGreater(session.expires_at, timezone.now() + timedelta(days=29))

    def test_cookie_is_secure_in_production(self):
        with self.settings(HTTPS=True):
            self.assertTrue(self.login().cookies["vse_refresh"]["secure"])

    def test_secret_never_appears_in_a_cookie_or_the_response(self):
        response = self.login(remember=True)
        self.assertNotIn("Abc#1234", str(response.cookies))
        self.assertNotIn("Abc#1234", str(response.data))
        self.assertNotIn("refresh_token", response.data)

    def test_a_new_login_revokes_the_previous_session_of_this_browser(self):
        client = APIClient()
        first = self.login(client)
        old_cookie = first.cookies["vse_refresh"].value
        self.login(client)
        replay = APIClient()
        replay.cookies["vse_refresh"] = old_cookie
        self.assertEqual(replay.post("/api/auth/token/refresh/", {}, format="json").status_code, 401)

    def test_logout_destroys_the_session(self):
        client = APIClient()
        cookie = self.login(client).cookies["vse_refresh"].value
        logout = client.post("/api/auth/subscriber/logout/")
        self.assertEqual(logout.cookies["vse_refresh"].value, "")
        replay = APIClient()
        replay.cookies["vse_refresh"] = cookie
        self.assertEqual(replay.post("/api/auth/token/refresh/", {}, format="json").status_code, 401)

    def test_secret_is_stored_hashed(self):
        from django.conf import settings
        from django.contrib.auth.hashers import check_password

        account = Subscriber.objects.get(meter__meter_id="VSF-SES-1")
        self.assertNotIn("Abc#1234", account.secret_hash)
        self.assertTrue(check_password("Abc#1234", account.secret_hash))
        # Les tests utilisent un hacheur rapide ; hors tests, c'est le hacheur fort de Django.
        self.assertIn("$", account.secret_hash)
        self.assertTrue(settings.PASSWORD_HASHERS)


class LockoutTests(TestCase):
    def setUp(self):
        cache.clear()
        sector = Sector.objects.create(name="Goma — Karisimbi", territory="Goma")
        Meter.objects.create(meter_id="VSF-LCK-1", sector=sector, subscriber_code="50000000000000000005")
        _register(APIClient(), "50000000000000000005", "Akilimali", "Abc#1234")

    def attempt(self, last_name, code="Bad#9999", url="/api/auth/subscriber/login/"):
        return APIClient().post(url, {"last_name": last_name, "first_name": "Neema", "secret_code": code}, format="json")

    def test_known_and_unknown_names_answer_and_lock_the_same_way(self):
        for name in ("Akilimali", "Personne"):
            cache.clear()  # limite de débit par adresse (10/min) : on mesure ici le blocage du nom
            answers = [self.attempt(name) for _ in range(5)]
            with self.subTest(name=name):
                self.assertEqual([r.status_code for r in answers[:4]], [401] * 4)
                self.assertTrue(all(r.data == {"detail": "Identifiants incorrects.", "code": "secret_invalid"} for r in answers[:4]))
                self.assertEqual(answers[4].status_code, 423)
                self.assertEqual(self.attempt(name).status_code, 423)
        # Même le BON code est refusé pendant le blocage.
        self.assertEqual(self.attempt("Akilimali", "Abc#1234").status_code, 423)

    def test_reseller_login_locks_after_five_failures(self):
        answers = [self.attempt("Inconnu", url="/api/auth/reseller/login/") for _ in range(5)]
        self.assertEqual([r.status_code for r in answers], [401, 401, 401, 401, 423])

    def test_django_password_validators_are_active(self):
        from django.conf import settings

        self.assertGreaterEqual(len(settings.AUTH_PASSWORD_VALIDATORS), 4)


class CodeResetTests(TestCase):
    LOGIN = {"last_name": "Akilimali", "first_name": "Neema"}

    def setUp(self):
        cache.clear()
        # E-mail déclaré configuré : le test ne dépend pas du .env du poste (la CI n'a pas de SMTP).
        channels = patch("energy.notifications.configured_channels",
                         return_value={"email": True, "sms": False, "whatsapp": False, "telegram": False})
        channels.start()
        self.addCleanup(channels.stop)
        sector = Sector.objects.create(name="Goma — Karisimbi", territory="Goma")
        Meter.objects.create(meter_id="VSF-RST-1", sector=sector, subscriber_code="60000000000000000006")
        _register(APIClient(), "60000000000000000006", "Akilimali", "Abc#1234", email="neema@example.com")
        self.account = Subscriber.objects.get(meter__meter_id="VSF-RST-1")

    def forgot(self, meter_code):
        with patch("energy.views.run_in_background") as background:
            response = APIClient().post("/api/auth/subscriber/code-oublie/", {"meter_code": meter_code}, format="json")
        return response, background

    def test_forgot_answers_the_same_whether_the_meter_exists_or_not(self):
        known, sent = self.forgot("60000000000000000006")
        unknown, not_sent = self.forgot("69999999999999999999")
        self.assertEqual(known.status_code, 200)
        self.assertEqual(known.data, unknown.data)
        self.assertEqual(sent.call_count, 1)
        self.assertEqual(not_sent.call_count, 0)
        link = sent.call_args.args[2]
        self.assertIn("/?code-oublie=", link)

    def test_no_link_without_email_or_telegram(self):
        Meter.objects.filter(meter_id="VSF-RST-1").update(subscriber_email="")
        Subscriber.objects.filter(pk=self.account.pk).update(email="")
        response, background = self.forgot("60000000000000000006")
        self.assertEqual(response.status_code, 200)
        self.assertIn("contactez un agent ou votre revendeur", response.data["detail"])
        self.assertEqual(background.call_count, 0)

    def test_link_changes_the_code_once_and_closes_every_session(self):
        session = APIClient().post("/api/auth/subscriber/login/", {**self.LOGIN, "secret_code": "Abc#1234"}, format="json")
        token = make_reset_token(self.account)
        reset = APIClient().post("/api/auth/subscriber/nouveau-code/", {"token": token, "secret_code": "Neu#5678"}, format="json")
        self.assertEqual(reset.status_code, 200, reset.data)
        again = APIClient().post("/api/auth/subscriber/nouveau-code/", {"token": token, "secret_code": "Aut#9012"}, format="json")
        self.assertEqual(again.status_code, 400)  # usage unique
        old = APIClient().post("/api/auth/subscriber/login/", {**self.LOGIN, "secret_code": "Abc#1234"}, format="json")
        new = APIClient().post("/api/auth/subscriber/login/", {**self.LOGIN, "secret_code": "Neu#5678"}, format="json")
        self.assertEqual(old.status_code, 401)
        self.assertEqual(new.status_code, 200)
        replay = APIClient()
        replay.cookies["vse_refresh"] = session.cookies["vse_refresh"].value
        self.assertEqual(replay.post("/api/auth/token/refresh/", {}, format="json").status_code, 401)

    def test_link_expires_after_30_minutes(self):
        token = make_reset_token(self.account)
        with patch("django.core.signing.time.time", return_value=timezone.now().timestamp() + 31 * 60):
            response = APIClient().post("/api/auth/subscriber/nouveau-code/", {"token": token, "secret_code": "Neu#5678"}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_new_code_must_follow_the_rule(self):
        token = make_reset_token(self.account)
        response = APIClient().post("/api/auth/subscriber/nouveau-code/", {"token": token, "secret_code": "abcdefgh"}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_forged_link_is_refused(self):
        response = APIClient().post("/api/auth/subscriber/nouveau-code/", {"token": "faux:lien", "secret_code": "Neu#5678"}, format="json")
        self.assertEqual(response.status_code, 400)


class StaffLoginTests(TestCase):
    """Connexion « Espace personnel » : le serveur décide où aller, jamais le back-office."""

    def setUp(self):
        cache.clear()
        User.objects.create_user(username="chef", password="Mot-de-passe-solide-1", is_staff=True)

    def login(self, client=None, **extra):
        return (client or APIClient()).post("/api/auth/admin/login/",
                                            {"username": "chef", "password": "Mot-de-passe-solide-1", **extra}, format="json")

    def test_staff_goes_to_admin_and_never_to_the_back_office(self):
        from django.conf import settings

        response = self.login()
        self.assertEqual(response.data["redirect"], "/admin")
        self.assertNotIn(settings.ADMIN_URL_PATH.strip("/"), str(response.data))
        cookie = response.cookies["vse_admin_refresh"]
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["max-age"], "")

    def test_requested_admin_page_is_kept_but_outside_addresses_are_not(self):
        for requested, expected in (("/admin", "/admin"), ("/admin/revendeurs", "/admin/revendeurs"),
                                    ("https://exemple.com", "/admin"), ("//exemple.com", "/admin"),
                                    ("/gestion/", "/admin"), ("/admin//x", "/admin")):
            with self.subTest(requested=requested):
                self.assertEqual(self.login(suivant=requested).data["redirect"], expected)

    def test_refresh_then_logout(self):
        client = APIClient()
        self.login(client)
        refreshed = client.post("/api/auth/admin/refresh/")
        self.assertEqual(refreshed.status_code, 200)
        api = APIClient()
        api.credentials(HTTP_AUTHORIZATION=f"Bearer {refreshed.data['access_token']}")
        self.assertEqual(api.get("/api/admin/overview/").status_code, 200)
        client.post("/api/auth/admin/logout/")
        self.assertEqual(client.post("/api/auth/admin/refresh/").status_code, 401)

    def test_admin_refresh_cookie_does_not_open_a_subscriber_session(self):
        client = APIClient()
        cookie = self.login(client).cookies["vse_admin_refresh"].value
        other = APIClient()
        other.cookies["vse_refresh"] = cookie
        self.assertEqual(other.post("/api/auth/token/refresh/", {}, format="json").status_code, 401)


class DemoCommandTests(TestCase):
    def test_creer_demo_reads_the_code_from_the_environment_and_hashes_it(self):
        with patch.dict(os.environ, {"VSE_DEMO_CODE_REVENDEUR": "Dem#4321"}):
            call_command("creer_demo", "--revendeur", stdout=StringIO())
        reseller = Reseller.objects.get(reseller_code="REV-DEMO01")
        self.assertNotIn("Dem#4321", reseller.secret_hash)
        response = APIClient().post("/api/auth/reseller/login/",
                                    {"last_name": "KAHINDO", "first_name": "Furaha", "secret_code": "Dem#4321"}, format="json")
        self.assertEqual(response.status_code, 200)

    def test_creer_demo_refuses_a_weak_code(self):
        from django.core.management.base import CommandError

        with patch.dict(os.environ, {"VSE_DEMO_CODE_REVENDEUR": "12345678"}), self.assertRaises(CommandError):
            call_command("creer_demo", "--revendeur", stdout=StringIO())

    def test_creer_demo_asks_twice_when_no_variable_is_set(self):
        from django.core.management.base import CommandError

        env = {k: v for k, v in os.environ.items() if not k.startswith("VSE_DEMO_CODE")}
        with patch.dict(os.environ, env, clear=True), \
                patch("getpass.getpass", side_effect=["Dem#4321", "Dem#9999"]), self.assertRaises(CommandError):
            call_command("creer_demo", "--revendeur", stdout=StringIO())
