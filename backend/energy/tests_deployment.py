"""Configuration d'hébergement (production simulée par variables d'environnement).

- le contrôle de santé interne de Docker (http://127.0.0.1:8000) est accepté même quand
  DJANGO_ALLOWED_HOSTS ne contient que le vrai domaine (il recevait 400 auparavant) ;
- /api/health/ signale une base ou un Redis injoignable (503) sans rien révéler de secret ;
- ``manage.py check --deploy`` bloque une mise en ligne sur SQLite, sans domaine, et avertit
  si Redis manque ou si les paiements sont encore en mode test.
"""
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import SystemCheckError
from django.test import SimpleTestCase, TestCase, override_settings

from .checks import production_infrastructure


class HealthEndpointTests(TestCase):
    @override_settings(ALLOWED_HOSTS=["compteur.exemple.cd", "127.0.0.1", "localhost"])
    def test_docker_healthcheck_host_is_accepted(self):
        response = self.client.get("/api/health/", HTTP_HOST="127.0.0.1:8000")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["database"], "ok")

    @override_settings(ALLOWED_HOSTS=["compteur.exemple.cd", "127.0.0.1", "localhost"])
    def test_unknown_host_is_still_refused(self):
        self.assertEqual(self.client.get("/api/health/", HTTP_HOST="pirate.exemple.com").status_code, 400)

    def test_unreachable_redis_degrades_health(self):
        with patch.dict(os.environ, {"REDIS_URL": "redis://127.0.0.1:1/0"}):
            response = self.client.get("/api/health/")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["realtime"], "indisponible")
        self.assertNotIn("127.0.0.1:1", response.content.decode())

    def test_without_redis_health_reports_single_process_mode(self):
        with patch.dict(os.environ, {"REDIS_URL": ""}):
            self.assertEqual(self.client.get("/api/health/").json()["realtime"], "local")


class AsgiEntryPointTests(SimpleTestCase):
    def test_daphne_can_load_the_application_in_a_fresh_process(self):
        # Le conteneur lance « daphne config.asgi:application » sans passer par
        # manage.py : le module doit initialiser Django lui-même avant les modèles.
        import subprocess
        import sys

        from django.conf import settings

        env = {k: v for k, v in os.environ.items() if k != "DJANGO_SETTINGS_MODULE"}
        env["DJANGO_TESTING"] = "true"
        result = subprocess.run(
            [sys.executable, "-c", "import config.asgi as a; print(type(a.application).__name__)"],
            cwd=settings.BASE_DIR, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr[-800:])
        self.assertIn("ProtocolTypeRouter", result.stdout)


class SettingsHostsTests(SimpleTestCase):
    def test_settings_always_accept_internal_hosts(self):
        from django.conf import settings
        self.assertTrue("*" in settings.ALLOWED_HOSTS or "127.0.0.1" in settings.ALLOWED_HOSTS)

    def test_https_origin_is_derived_from_the_domain_when_not_given(self):
        # Hors docker-compose : DJANGO_CSRF_TRUSTED_ORIGINS oublié, back-office quand même joignable.
        code = ("import os,json,django;os.environ['DJANGO_SETTINGS_MODULE']='config.settings';django.setup();"
                "from django.conf import settings;print(json.dumps(settings.CSRF_TRUSTED_ORIGINS))")
        env = {**os.environ, "DJANGO_TESTING": "", "DJANGO_DEBUG": "false", "DJANGO_HTTPS": "true",
               "DJANGO_SECRET_KEY": "s" * 60, "DJANGO_ALLOWED_HOSTS": "compteur.exemple.cd",
               "DJANGO_CSRF_TRUSTED_ORIGINS": "", "DATABASE_URL": "", "PYTHONWARNINGS": "ignore"}
        out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True,
                             cwd=str(Path(__file__).resolve().parents[1]), timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr[-600:])
        self.assertEqual(json.loads(out.stdout.strip().splitlines()[-1]), ["https://compteur.exemple.cd"])


PROD = {"REDIS_URL": "redis://redis:6379/0", "PAWAPAY_ENV": "production", "PAWAPAY_API_TOKEN": "jeton-reel",
        "PAWAPAY_SANDBOX_TOKEN": "", "FLUTTERWAVE_SECRET_KEY": "FLWSECK-reelle-X"}
POSTGRES = {"default": {"ENGINE": "django.db.backends.postgresql", "NAME": "vse"}}


@override_settings(DEBUG=False, DATABASES=POSTGRES, ALLOWED_HOSTS=["compteur.exemple.cd", "127.0.0.1"],
                   CSRF_TRUSTED_ORIGINS=["https://compteur.exemple.cd"], HTTPS=True)
class ProductionChecksTests(SimpleTestCase):
    def ids(self, **env):
        with patch.dict(os.environ, {**PROD, **env}):
            return {problem.id for problem in production_infrastructure(None)}

    def test_complete_production_configuration_passes(self):
        self.assertEqual(self.ids(), set())

    @override_settings(DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": "db.sqlite3"}})
    def test_sqlite_is_refused_in_production(self):
        self.assertIn("energy.E005", self.ids())

    @override_settings(ALLOWED_HOSTS=["127.0.0.1", "localhost"])
    def test_missing_domain_is_refused(self):
        self.assertIn("energy.E006", self.ids())

    @override_settings(CSRF_TRUSTED_ORIGINS=[])
    def test_missing_https_origin_is_reported(self):
        self.assertIn("energy.W003", self.ids())

    def test_missing_redis_and_test_payments_are_reported(self):
        self.assertIn("energy.W002", self.ids(REDIS_URL=""))
        self.assertIn("energy.W004", self.ids(PAWAPAY_ENV="sandbox"))
        self.assertIn("energy.W004", self.ids(FLUTTERWAVE_SECRET_KEY="FLWSECK_TEST-x"))

    def test_unconfigured_payment_provider_is_not_called_test_mode(self):
        # Flutterwave réel seul : PawaPay désactivé, ce n'est pas un « bac à sable ».
        self.assertEqual(self.ids(PAWAPAY_API_TOKEN="", PAWAPAY_ENV="sandbox"), set())

    def test_no_payment_provider_is_reported(self):
        found = self.ids(PAWAPAY_API_TOKEN="", FLUTTERWAVE_SECRET_KEY="")
        self.assertIn("energy.W005", found)
        self.assertNotIn("energy.W004", found)

    def test_several_processes_require_redis(self):
        # Verrouillages et WebSocket par processus : 4 processus sans Redis = 4 × 5 essais.
        self.assertIn("energy.E007", self.ids(WEB_CONCURRENCY="4", REDIS_URL=""))
        self.assertNotIn("energy.E007", self.ids(WEB_CONCURRENCY="1", REDIS_URL=""))
        self.assertNotIn("energy.E007", self.ids(WEB_CONCURRENCY="4"))

    @override_settings(DATABASES={"default": {**POSTGRES["default"], "OPTIONS": {"pool": {"max_size": 10}}}})
    def test_pool_larger_than_postgresql_is_reported(self):
        self.assertNotIn("energy.W006", self.ids(WEB_CONCURRENCY="4"))  # 4 × 10 + 10 ≤ 100
        self.assertIn("energy.W006", self.ids(WEB_CONCURRENCY="12"))    # 130 > 100
        self.assertNotIn("energy.W006", self.ids(WEB_CONCURRENCY="12", POSTGRES_MAX_CONNECTIONS="200"))

    @override_settings(DEBUG=True)
    def test_development_is_not_concerned(self):
        self.assertEqual(self.ids(REDIS_URL=""), set())


class DeployCommandTests(TestCase):
    # Configuration SQLite déclarée explicitement : le test garde son sens quand la suite
    # tourne elle-même sur PostgreSQL (DJANGO_TEST_DATABASE_URL).
    @override_settings(DEBUG=False, HTTPS=False,
                       DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": "db.sqlite3"}})
    def test_check_deploy_blocks_an_unsafe_launch(self):
        with patch.dict(os.environ, {"REDIS_URL": ""}), self.assertRaises(SystemCheckError) as raised:
            call_command("check", deploy=True, fail_level="ERROR", stdout=open(os.devnull, "w"), stderr=open(os.devnull, "w"))
        self.assertIn("energy.E002", str(raised.exception))  # HTTPS obligatoire
        self.assertIn("energy.E005", str(raised.exception))  # SQLite refusée
