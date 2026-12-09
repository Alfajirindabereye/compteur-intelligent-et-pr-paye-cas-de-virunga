"""Messages de diffusion (rédaction IA + validation admin) et anti-fraude token."""

from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .broadcasts import template_draft
from .models import Alert, Meter, Sector
from .services import issue_manual_token


class BroadcastTests(TestCase):
    def setUp(self):
        self.himbi = Sector.objects.create(name="Goma — Himbi", territory="Goma")
        self.kiwanja = Sector.objects.create(name="Rutshuru — Kiwanja", territory="Rutshuru")
        self.meter = Meter.objects.create(meter_id="VSF-BC-001", sector=self.himbi, owner_open_id="meter-VSF-BC-001")
        Meter.objects.create(meter_id="VSF-BC-002", sector=self.kiwanja, owner_open_id="meter-VSF-BC-002")
        self.admin = APIClient()
        self.admin.force_authenticate(User.objects.create_user(username="admin", is_staff=True))
        self.subscriber = APIClient()
        self.subscriber.force_authenticate(User.objects.create_user(username="meter-VSF-BC-001"))
        self.other = APIClient()
        self.other.force_authenticate(User.objects.create_user(username="meter-VSF-BC-002"))
        self.start = timezone.now() + timedelta(days=1)

    def draft(self, **extra):
        payload = {"kind": "COUPURE", "raw_input": "Remplacement du transformateur de l'avenue du Lac",
                   "sector_id": self.himbi.id, "starts_at": self.start.isoformat(),
                   "ends_at": (self.start + timedelta(hours=4)).isoformat(), **extra}
        return self.admin.post("/api/admin/broadcasts/", payload, format="json")

    def test_ai_drafts_then_admin_validates_before_subscribers_see_it(self):
        response = self.draft()
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["status"], "DRAFT")
        self.assertEqual(response.data["drafted_by_engine"], "modele")  # pas de clé IA en test
        self.assertIn("Goma — Himbi", response.data["title"])
        self.assertIn("transformateur", response.data["body"])
        # Un brouillon n'est jamais visible par les abonnés.
        self.assertEqual(self.subscriber.get("/api/broadcasts/").data["broadcasts"], [])

        edited = self.admin.patch(f"/api/admin/broadcasts/{response.data['id']}/",
                                  {"body": response.data["body"] + "\nContact : agence de Himbi."}, format="json")
        self.assertEqual(edited.status_code, 200)
        published = self.admin.post(f"/api/admin/broadcasts/{response.data['id']}/action/", {"action": "publish"}, format="json")
        self.assertEqual(published.data["status"], "PUBLISHED")
        self.assertEqual(published.data["published_by"], "admin")

        visible = self.subscriber.get("/api/broadcasts/").data["broadcasts"]
        self.assertEqual(len(visible), 1)
        self.assertIn("agence de Himbi", visible[0]["body"])
        self.assertNotIn("raw_input", visible[0])
        # Ciblage par secteur : un abonné de Kiwanja ne voit pas l'avis de Himbi.
        self.assertEqual(self.other.get("/api/broadcasts/").data["broadcasts"], [])
        # L'avis figure aussi dans l'instantané du tableau de bord.
        self.assertEqual(self.subscriber.get("/api/dashboard/").data["broadcasts"][0]["id"], response.data["id"])

        # Publié = figé ; archivé = retiré de la vue abonné.
        locked = self.admin.patch(f"/api/admin/broadcasts/{response.data['id']}/", {"body": "x" * 30}, format="json")
        self.assertEqual(locked.status_code, 409)
        self.admin.post(f"/api/admin/broadcasts/{response.data['id']}/action/", {"action": "archive"}, format="json")
        self.assertEqual(self.subscriber.get("/api/broadcasts/").data["broadcasts"], [])

    def test_network_wide_message_and_validation(self):
        response = self.draft(sector_id=None, kind="MAINTENANCE", starts_at=None, ends_at=None)
        self.assertEqual(response.status_code, 201)
        self.assertIn("tout le réseau", response.data["title"])
        self.admin.post(f"/api/admin/broadcasts/{response.data['id']}/action/", {"action": "publish"}, format="json")
        self.assertEqual(len(self.other.get("/api/broadcasts/").data["broadcasts"]), 1)
        bad = self.draft(ends_at=(self.start - timedelta(hours=1)).isoformat())
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(self.draft(raw_input="court").status_code, 400)

    def test_only_admins_manage_broadcasts(self):
        self.assertEqual(self.subscriber.get("/api/admin/broadcasts/").status_code, 403)
        self.assertEqual(self.subscriber.post("/api/admin/broadcasts/", {}, format="json").status_code, 403)
        self.assertEqual(APIClient().get("/api/broadcasts/").status_code, 401)

    def test_template_never_invents_a_period(self):
        title, body = template_draft("COUPURE", "Travaux sur la ligne", "Goma — Himbi", None, None)
        self.assertIn("est prévue", body)
        self.assertNotRegex(body, r"\d{1,2} h")


class TokenFraudTests(TestCase):
    def test_reusing_a_token_is_refused_and_raises_an_alert(self):
        sector = Sector.objects.create(name="Goma — Katindo", territory="Goma")
        meter = Meter.objects.create(meter_id="VSF-FR-001", sector=sector, owner_open_id="meter-VSF-FR-001", balance_kwh=1)
        token, _ = issue_manual_token(meter, 2)
        client = APIClient()
        client.force_authenticate(User.objects.create_user(username="meter-VSF-FR-001"))
        self.assertEqual(client.post("/api/recharges/manual/apply/", {"token": token}, format="json").status_code, 202)
        replay = client.post("/api/recharges/manual/apply/", {"token": token}, format="json")
        self.assertEqual(replay.status_code, 409)
        alert = Alert.objects.get(meter=meter, kind="TOKEN_REUTILISE")
        self.assertIn("Aucun crédit ajouté", alert.message)
        admin = APIClient()
        admin.force_authenticate(User.objects.create_user(username="admin", is_staff=True))
        self.assertEqual(admin.get("/api/admin/overview/").data["fraudAttempts30d"], 1)


class HealthTests(TestCase):
    def test_health_endpoint_is_public_and_checks_the_database(self):
        response = APIClient().get("/api/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["database"], "ok")
        self.assertNotIn("secret", str(response.data).lower())


class PurgeDemoTests(TestCase):
    def test_purge_demo_removes_only_demo_data_and_unblocks_deploy_check(self):
        from io import StringIO

        from django.core.management import call_command

        from .checks import demo_accounts_absent
        from .models import Meter, Reseller, Sector

        sector = Sector.objects.create(name="Secteur purge")
        Meter.objects.create(meter_id="VSF-DEMO-X", sector=sector, is_demo=True, owner_open_id="meter-VSF-DEMO-X")
        Meter.objects.create(meter_id="VSF-REEL-1", sector=sector)
        self.assertEqual(demo_accounts_absent(None)[0].id, "energy.E001")
        call_command("purge_demo", stdout=StringIO())  # sans --confirm : rien n'est supprimé
        self.assertTrue(Meter.objects.filter(meter_id="VSF-DEMO-X").exists())
        call_command("purge_demo", "--confirm", stdout=StringIO())
        self.assertFalse(Meter.objects.filter(is_demo=True).exists())
        self.assertFalse(Reseller.objects.filter(is_demo=True).exists())
        self.assertTrue(Meter.objects.filter(meter_id="VSF-REEL-1").exists())
        self.assertEqual(demo_accounts_absent(None), [])

    def test_account_seeded_by_migrations_is_purged_on_a_fresh_database(self):
        # Base neuve (production) : le compte ALFAJIRI au code public vient des
        # migrations, pas du simulateur. Il était épargné par purge_demo.
        from io import StringIO

        from django.core.management import call_command

        from .accounts import authenticate_by_name
        from .checks import demo_accounts_absent
        from .models import Meter, Subscriber

        import os
        from unittest.mock import patch

        meter = Meter.objects.get(meter_id="VSF-DEMO-ALF-001")
        self.assertTrue(meter.is_demo)
        # Les migrations ne donnent plus de code : l'ancien code public n'ouvre rien.
        account, check = authenticate_by_name(Subscriber, "ALFAJIRI", "Ndabereye", "Vse@2026")
        self.assertFalse(check.ok)
        with patch.dict(os.environ, {"VSE_DEMO_CODE_ABONNE": "Dem@2580"}):
            call_command("creer_demo", "--abonne", stdout=StringIO())
        account, check = authenticate_by_name(Subscriber, "ALFAJIRI", "Ndabereye", "Dem@2580")
        self.assertTrue(account is not None and check.ok)
        self.assertEqual(demo_accounts_absent(None)[0].id, "energy.E001")
        call_command("purge_demo", "--confirm", stdout=StringIO())
        self.assertFalse(Meter.objects.filter(meter_id="VSF-DEMO-ALF-001").exists())
        self.assertFalse(Subscriber.objects.filter(meter=meter).exists())
        account, check = authenticate_by_name(Subscriber, "ALFAJIRI", "Ndabereye", "Dem@2580")
        self.assertIsNone(account)
        self.assertEqual(demo_accounts_absent(None), [])
