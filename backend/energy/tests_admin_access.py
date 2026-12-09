"""Accès administrateur discret (correction du 9 décembre 2026, point 6).

- adresse du back-office réglable par ADMIN_URL_PATH (défaut « gestion/ »), refusée si
  elle entre en conflit avec une route de l'application ;
- messages neutres (« Identifiants incorrects. ») sur l'API et le back-office ;
- blocage après 5 essais, sans révéler si le compte existe ;
- noindex/nofollow sur les espaces privés ; robots.txt et sitemap.xml ne citent que
  les pages publiques ;
- session du back-office fermée après 30 minutes d'inactivité ;
- les adresses abonné (/) et revendeur (/revendeur) ne changent pas.
"""
import importlib

from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.test import TestCase, override_settings
from django.urls import clear_url_caches

from config import settings as project_settings

PASSWORD = "Mot-de-passe-solide-2026"


def reload_urls():
    import config.urls

    clear_url_caches()
    importlib.reload(config.urls)
    clear_url_caches()


class AdminUrlPathSettingTests(TestCase):
    def test_default_and_normalisation(self):
        parse = project_settings._admin_url_path
        self.assertEqual(parse(None), "gestion/")
        self.assertEqual(parse(""), "gestion/")
        self.assertEqual(parse("/console-7f3k/"), "console-7f3k/")
        self.assertEqual(parse("exploitation/vse"), "exploitation/vse/")

    def test_refuses_reserved_or_unsafe_paths(self):
        parse = project_settings._admin_url_path
        for bad in ("api", "/api/x/", "admin", "ws/", "static", "revendeur", "a b", "../x", "x?y", "é"):
            with self.subTest(bad=bad), self.assertRaises(ImproperlyConfigured):
                parse(bad)

    def test_default_is_gestion(self):
        self.assertEqual(settings.ADMIN_URL_PATH, "gestion/")


class CustomAdminUrlTests(TestCase):
    """Le back-office suit ADMIN_URL_PATH ; l'ancienne adresse retombe sur l'application."""

    def setUp(self):
        self.addCleanup(reload_urls)  # retour à « gestion/ » pour les autres tests
        with override_settings(ADMIN_URL_PATH="console-7f3k/"):
            reload_urls()
        override = override_settings(ADMIN_URL_PATH="console-7f3k/")
        override.enable()
        self.addCleanup(override.disable)

    def test_back_office_moves_to_the_configured_path(self):
        response = self.client.get("/console-7f3k/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/console-7f3k/login/", response["Location"])
        self.assertEqual(self.client.get("/console-7f3k/login/").status_code, 200)

    def test_old_path_is_no_longer_the_back_office(self):
        response = self.client.get("/gestion/")
        # Servi par la page de l'application (ou 404 sans build) : jamais la connexion Django.
        self.assertNotEqual(response.status_code, 302)
        body = b"".join(response.streaming_content) if response.streaming else response.content
        self.assertNotIn(b"csrfmiddlewaretoken", body)

    def test_configured_path_is_noindex(self):
        response = self.client.get("/console-7f3k/login/")
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")


class NeutralMessagesAndLockTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        User.objects.create_user("chef", password=PASSWORD, is_staff=True)
        User.objects.create_user("simple", password=PASSWORD, is_staff=False)

    def api_login(self, username, password):
        return self.client.post("/api/auth/admin/login/", {"username": username, "password": password}, content_type="application/json")

    def test_api_gives_the_same_message_whatever_the_cause(self):
        for username, password in (("chef", "faux"), ("inconnu", PASSWORD), ("simple", "faux")):
            with self.subTest(username=username):
                response = self.api_login(username, password)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.json()["detail"], "Identifiants incorrects.")
        # Bon mot de passe d'un compte hors personnel : aucun jeton, renvoyé vers son tableau de bord.
        simple = self.api_login("simple", PASSWORD)
        self.assertEqual(simple.status_code, 200)
        self.assertEqual(simple.json(), {"redirect": "/"})

    def test_api_lock_message_is_neutral(self):
        for _ in range(5):
            self.api_login("chef", "faux")
        locked = self.api_login("chef", PASSWORD)
        self.assertEqual(locked.status_code, 429)
        self.assertEqual(locked.json()["detail"], "Trop d'essais. Réessayez dans 15 minutes.")
        # Un compte qui n'existe pas se bloque de la même façon : rien n'est révélé.
        for _ in range(5):
            self.api_login("inconnu", "faux")
        self.assertEqual(self.api_login("inconnu", "faux").status_code, 429)

    def test_back_office_login_message_is_neutral(self):
        for username, password in (("chef", "faux"), ("simple", PASSWORD)):
            with self.subTest(username=username):
                response = self.client.post(f"/{settings.ADMIN_URL_PATH}login/", {"username": username, "password": password})
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "Identifiants incorrects.")
                self.assertNotIn("_auth_user_id", self.client.session)

    def test_back_office_locked_account_gets_the_same_message(self):
        for _ in range(5):
            self.client.post(f"/{settings.ADMIN_URL_PATH}login/", {"username": "chef", "password": "faux"})
        response = self.client.post(f"/{settings.ADMIN_URL_PATH}login/", {"username": "chef", "password": PASSWORD})
        self.assertContains(response, "Identifiants incorrects.")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_login_page_title_is_neutral(self):
        response = self.client.get(f"/{settings.ADMIN_URL_PATH}login/")
        self.assertContains(response, "<title>Connexion | Virunga Smart Energy</title>", html=False)
        self.assertNotContains(response, "VSE gestion")
        self.assertNotContains(response, "Virunga Smart Energy — gestion")


class IndexingTests(TestCase):
    def test_private_spaces_are_noindex(self):
        for path in ("/admin", "/api/health/", f"/{settings.ADMIN_URL_PATH}login/"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path)["X-Robots-Tag"], "noindex, nofollow")

    def test_public_pages_stay_indexable(self):
        for path in ("/", "/revendeur"):
            with self.subTest(path=path):
                self.assertNotIn("X-Robots-Tag", self.client.get(path))

    def test_robots_txt_lists_no_admin_address(self):
        response = self.client.get("/robots.txt")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("text/plain"))
        body = response.content.decode()
        self.assertIn("Disallow: /api/", body)
        self.assertIn("Sitemap: http://testserver/sitemap.xml", body)
        self.assertNotIn("gestion", body)
        self.assertNotIn("/admin", body)

    def test_sitemap_lists_public_pages_only(self):
        response = self.client.get("/sitemap.xml")
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertIn("<loc>http://testserver/</loc>", body)
        self.assertIn("<loc>http://testserver/revendeur</loc>", body)
        self.assertNotIn("admin", body)
        self.assertNotIn("gestion", body)


class IdleTimeoutTests(TestCase):
    def test_back_office_session_expires_after_inactivity(self):
        self.assertEqual(settings.SESSION_COOKIE_AGE, 30 * 60)
        self.assertTrue(settings.SESSION_SAVE_EVERY_REQUEST)  # chaque page prolonge la session
        self.assertTrue(settings.SESSION_EXPIRE_AT_BROWSER_CLOSE)

    def test_session_is_renewed_on_activity(self):
        User.objects.create_superuser("chef", password=PASSWORD)
        self.client.login(username="chef", password=PASSWORD)
        self.client.get(f"/{settings.ADMIN_URL_PATH}")
        self.assertLessEqual(self.client.session.get_expiry_age(), 30 * 60)
