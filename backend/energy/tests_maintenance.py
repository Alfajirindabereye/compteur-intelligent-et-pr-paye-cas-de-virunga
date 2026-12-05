"""Maintenance : version cohérente, migrations complètes et RÉVERSIBLES.

Revenir à une version stable suppose que la base puisse suivre le code dans les deux sens :
chaque migration est annulée puis réappliquée ici (procédure : docs/EXPLOITATION.md).
"""
import json
from io import StringIO
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder
from django.test import SimpleTestCase, TransactionTestCase

from .version import __version__

ROOT = Path(settings.BASE_DIR).parent


class VersionTests(SimpleTestCase):
    def test_backend_and_interface_share_one_version(self):
        package = ROOT / "package.json"
        if not package.exists():  # image Docker d'exécution : seul le backend est présent
            self.skipTest("package.json absent")
        self.assertEqual(json.loads(package.read_text(encoding="utf-8"))["version"], __version__)

    def test_changelog_describes_the_current_version(self):
        changelog = ROOT / "CHANGELOG.md"
        if not changelog.exists():
            self.skipTest("CHANGELOG.md absent")
        self.assertIn(f"## [{__version__}]", changelog.read_text(encoding="utf-8"))

    def test_api_and_health_report_the_same_version(self):
        from .health import VERSION
        self.assertEqual(VERSION, __version__)
        self.assertEqual(settings.SPECTACULAR_SETTINGS["VERSION"], __version__)


class MigrationTests(TransactionTestCase):
    def test_no_model_change_is_missing_a_migration(self):
        call_command("makemigrations", "energy", check=True, dry_run=True, stdout=StringIO())

    def test_every_migration_can_be_undone_and_replayed(self):
        latest = MigrationRecorder(connection).migration_qs.filter(app="energy").order_by("-id").first().name
        call_command("migrate", "energy", "zero", verbosity=0)
        self.assertNotIn("energy_meter", connection.introspection.table_names())
        call_command("migrate", "energy", verbosity=0)
        self.assertIn("energy_meter", connection.introspection.table_names())
        self.assertTrue(MigrationRecorder(connection).migration_qs.filter(app="energy", name=latest).exists())
