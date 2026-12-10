"""Fiabilité de la base de données.

- contraintes d'intégrité (CHECK, UNIQUE) refusées PAR LA BASE, même hors de l'API ;
- relations : historique financier protégé (PROTECT), piste d'audit conservée (SET_NULL) ;
- CRUD complet par l'API, vérifié dans la base (ce qui est écrit, modifié, supprimé) ;
- sauvegarde vérifiée, restauration contrôlée, fichier altéré détecté, rotation ;
- purge des sessions expirées, purge des données de démonstration ;
- back-office : pages accessibles, historiques non modifiables.
"""
import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path

from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from .accounts import issue_admin_token, issue_reseller_tokens, issue_subscriber_tokens, reseller_user, set_secret, subscriber_user
from .backups import BackupError, create_backup, list_backups, read_manifest, restore_backup
from .models import (Alert, AuthSession, BudgetSetting, Broadcast, EnergyPlan, ManualToken, Meter, NewsArticle,
                     NotificationLog, Recharge, RelayCommand, Reseller, ResellerSale, Sector, Subscriber, Telemetry)
from .services import issue_manual_token
from .tests import METER_CODE, TEST_PIN
from .tests_api import bearer


def make_meter(meter_id="VSF-DB-001", code=METER_CODE, **extra):
    sector, _ = Sector.objects.get_or_create(name="Goma — Katindo", defaults={"territory": "Goma"})
    return Meter.objects.create(meter_id=meter_id, sector=sector, subscriber_code=code, balance_kwh=Decimal("10"), **extra)


class ConstraintTests(TestCase):
    """Chaque cas viole UNE règle : la base doit refuser l'écriture."""

    def setUp(self):
        self.meter = make_meter()

    def assertRejected(self, create):
        with self.assertRaises(IntegrityError), transaction.atomic():
            create()

    def test_meter_rules(self):
        for field, value in (("relay_status", "PEUT-ETRE"), ("device_status", "EN_PANNE"), ("balance_kwh", Decimal("-1")),
                             ("signal_gsm", 150), ("energy_kwh", Decimal("-5"))):
            with self.subTest(field=field):
                self.assertRejected(lambda: Meter.objects.filter(pk=self.meter.pk).update(**{field: value}))
        other = make_meter("VSF-DB-002", code="11112222333344445555")
        Meter.objects.filter(pk=self.meter.pk).update(owner_open_id="meter-X")
        self.assertRejected(lambda: Meter.objects.filter(pk=other.pk).update(owner_open_id="meter-X"))
        # Plusieurs compteurs sans propriétaire restent possibles (valeur vide exclue).
        Meter.objects.filter(pk=other.pk).update(owner_open_id="")

    def test_telemetry_rules(self):
        base = dict(meter=self.meter, applied_at=timezone.now(), voltage_v=220, current_a=1, power_w=200, energy_kwh=1,
                    balance_kwh=5, relay_status="ON", signal_gsm=80)
        Telemetry.objects.create(message_id="ok", **base)
        self.assertRejected(lambda: Telemetry.objects.create(message_id="ok", **base))  # rejeu
        for field, value in (("relay_status", "X"), ("energy_kwh", -1), ("signal_gsm", -3)):
            with self.subTest(field=field):
                self.assertRejected(lambda: Telemetry.objects.create(message_id=f"bad-{field}", **{**base, field: value}))

    def test_recharge_rules(self):
        base = dict(meter=self.meter, source=Recharge.SOURCE_APP, energy_kwh=Decimal("1"), applied_at=timezone.now())
        self.assertRejected(lambda: Recharge.objects.create(**{**base, "energy_kwh": Decimal("0")}))
        self.assertRejected(lambda: Recharge.objects.create(**{**base, "status": "PERDU"}))
        self.assertRejected(lambda: Recharge.objects.create(**{**base, "source": "CADEAU"}))
        self.assertRejected(lambda: Recharge.objects.create(**{**base, "applied_at": None}))  # APPLIED sans date
        Recharge.objects.create(**{**base, "provider_reference": "ref-1"})
        self.assertRejected(lambda: Recharge.objects.create(**{**base, "provider_reference": "ref-1"}))  # double crédit
        Recharge.objects.create(**{**base, "status": Recharge.STATUS_PENDING, "applied_at": None})  # en attente : permis

    def test_plan_budget_token_alert_relay_rules(self):
        self.assertRejected(lambda: EnergyPlan.objects.create(meter=self.meter, mode="WINDOW", target_kwh=1, start_hour=22, end_hour=18))
        self.assertRejected(lambda: EnergyPlan.objects.create(meter=self.meter, mode="DAILY", target_kwh=1, start_hour=8, end_hour=9))
        self.assertRejected(lambda: EnergyPlan.objects.create(meter=self.meter, mode="WINDOW", target_kwh=1, start_hour=None, end_hour=9))
        self.assertRejected(lambda: EnergyPlan.objects.create(meter=self.meter, target_kwh=0))
        self.assertRejected(lambda: BudgetSetting.objects.create(meter=self.meter, limit_kwh=10, warning_percentage=0))
        self.assertRejected(lambda: ManualToken.objects.create(meter=self.meter, token="t0", sequence=0, energy_kwh=1, issued_at=timezone.now()))
        self.assertRejected(lambda: Alert.objects.create(meter=self.meter, kind="X", severity="GRAVE", message="x"))
        RelayCommand.objects.create(meter=self.meter, requested_state="OFF", requested_by="test")
        self.assertRejected(lambda: RelayCommand.objects.create(meter=self.meter, requested_state="ON", requested_by="test"))
        self.assertRejected(lambda: RelayCommand.objects.create(meter=self.meter, requested_state="MI", requested_by="t",
                                                                status=RelayCommand.APPLIED))

    def test_subscriber_reseller_broadcast_rules(self):
        base = dict(meter=self.meter, meter_code=METER_CODE, last_name="A", first_name="B", whatsapp_phone="+243990000001")
        self.assertRejected(lambda: Subscriber.objects.create(**{**base, "whatsapp_phone_2": "+243990000001"}))
        with self.assertRaises(ValidationError):
            Subscriber.objects.create(**{**base, "meter_code": "99998888777766665555"})  # autre compteur
        reseller = Reseller.objects.get(reseller_code="REV-DEMO01")
        self.assertRejected(lambda: Reseller.objects.filter(pk=reseller.pk).update(status="VIP"))
        self.assertRejected(lambda: Reseller.objects.filter(pk=reseller.pk).update(latitude=Decimal("95")))
        now = timezone.now()
        self.assertRejected(lambda: Broadcast.objects.create(raw_input="x", title="t", body="b", created_by="a",
                                                             starts_at=now, ends_at=now - timedelta(hours=1)))
        self.assertRejected(lambda: Broadcast.objects.create(raw_input="x", title="t", body="b", created_by="a",
                                                             status="PUBLISHED"))  # publié sans date
        self.assertRejected(lambda: AuthSession.objects.create(jti="j", username="u", expires_at=now, revoked_reason="oubli"))

    def test_sale_and_token_must_target_the_same_meter(self):
        other = make_meter("VSF-DB-002", code="11112222333344445555")
        token, payload = issue_manual_token(other, Decimal("2"))
        reseller = Reseller.objects.get(reseller_code="REV-DEMO01")
        with self.assertRaises(ValidationError):
            ResellerSale.objects.create(reseller=reseller, meter=self.meter, manual_token=ManualToken.objects.get(token=token),
                                        amount_cdf=5000, energy_kwh=2)


class RelationTests(TestCase):
    def test_financial_history_protects_the_meter(self):
        meter = make_meter()
        Recharge.objects.create(meter=meter, source=Recharge.SOURCE_APP, energy_kwh=1, applied_at=timezone.now())
        with self.assertRaises(ProtectedError):
            meter.delete()
        self.assertTrue(Meter.objects.filter(pk=meter.pk).exists())

    def test_sector_with_meters_cannot_be_deleted(self):
        meter = make_meter()
        with self.assertRaises(ProtectedError):
            meter.sector.delete()

    def test_audit_log_survives_and_measures_follow_the_meter(self):
        meter = make_meter()
        Telemetry.objects.create(meter=meter, message_id="m1", applied_at=timezone.now(), voltage_v=220, current_a=1,
                                 power_w=200, energy_kwh=1, balance_kwh=5, relay_status="ON", signal_gsm=80)
        log = NotificationLog.objects.create(meter=meter, purpose="ALERTE", channel="email", provider="smtp",
                                             recipient="a@b.cd", status="SENT")
        meter.delete()  # aucun historique financier : suppression permise
        self.assertFalse(Telemetry.objects.filter(message_id="m1").exists())  # mesures : CASCADE
        log.refresh_from_db()
        self.assertIsNone(log.meter_id)  # piste d'audit : SET_NULL
        self.assertEqual(log.recipient, "a@b.cd")


class CrudThroughApiTests(TestCase):
    """Chaque opération de l'API est vérifiée dans la base, pas seulement dans la réponse."""

    def setUp(self):
        self.meter = make_meter()
        self.account = Subscriber.objects.create(meter=self.meter, meter_code=METER_CODE, last_name="Kambale", first_name="Amani",
                                                 whatsapp_phone="+243990000001", secret_hash=make_password(TEST_PIN))
        user = subscriber_user(self.meter)
        self.subscriber = bearer(issue_subscriber_tokens(user, self.meter)[0])
        self.admin = bearer(issue_admin_token(User.objects.create_user("chef", password="x-solide-1", is_staff=True)))

    def test_budget_create_read_update_delete(self):
        self.assertEqual(self.subscriber.post("/api/budget/", {"limit_kwh": "12.5"}, format="json").status_code, 200)
        self.assertEqual(BudgetSetting.objects.get(meter=self.meter).limit_kwh, Decimal("12.5"))
        self.assertEqual(self.subscriber.get("/api/budget/").data["limit_kwh"], 12.5)
        self.subscriber.post("/api/budget/", {"limit_kwh": 20, "warning_percentage": 90}, format="json")
        budget = BudgetSetting.objects.get(meter=self.meter)
        self.assertEqual((budget.limit_kwh, budget.warning_percentage), (Decimal("20"), 90))
        self.assertEqual(BudgetSetting.objects.filter(meter=self.meter).count(), 1)  # pas de doublon
        self.assertEqual(self.subscriber.delete("/api/budget/").status_code, 204)
        self.assertFalse(BudgetSetting.objects.filter(meter=self.meter).exists())
        self.assertEqual(self.subscriber.get("/api/budget/").data["limit_kwh"], 0)
        self.assertEqual(self.subscriber.delete("/api/budget/").status_code, 204)  # idempotent

    def test_energy_plan_create_read_update_delete(self):
        created = self.subscriber.post("/api/energy-plans/", {"mode": "WINDOW", "target_kwh": 2, "start_hour": 18, "end_hour": 22},
                                       format="json")
        self.assertEqual(created.status_code, 201, created.data)
        plan = EnergyPlan.objects.get(meter=self.meter)
        self.assertEqual((plan.mode, plan.start_hour, plan.end_hour), ("WINDOW", 18, 22))
        self.assertEqual(len(self.subscriber.get("/api/energy-plans/").data["plans"]), 1)
        self.subscriber.patch(f"/api/energy-plans/{plan.id}/", {"mode": "DAILY", "target_kwh": 6}, format="json")
        plan.refresh_from_db()
        self.assertEqual((plan.mode, plan.target_kwh, plan.start_hour), ("DAILY", Decimal("6"), None))
        self.assertEqual(self.subscriber.delete(f"/api/energy-plans/{plan.id}/").status_code, 204)
        self.assertFalse(EnergyPlan.objects.filter(pk=plan.id).exists())
        self.assertEqual(self.subscriber.delete(f"/api/energy-plans/{plan.id}/").status_code, 404)

    def test_profile_read_update_keeps_meter_copy_in_sync(self):
        self.assertEqual(self.subscriber.get("/api/profile/").data["phone"], "+243990000001")
        self.subscriber.post("/api/profile/", {"email": "amani@exemple.cd", "phone": "0993 111 222", "address": "Av. Lac"}, format="json")
        self.account.refresh_from_db()
        self.meter.refresh_from_db()
        self.assertEqual((self.account.email, self.account.whatsapp_phone), ("amani@exemple.cd", "+243993111222"))
        self.assertEqual((self.meter.subscriber_email, self.meter.subscriber_phone, self.meter.subscriber_address),
                         ("amani@exemple.cd", "+243993111222", "Av. Lac"))

    def test_alert_read_and_acknowledge(self):
        alert = Alert.objects.create(meter=self.meter, kind="SOLDE_BAS", severity="WARNING", message="Solde bas")
        self.assertIn(alert.id, [a["id"] for a in self.subscriber.get("/api/dashboard/").data["alerts"]])
        self.assertEqual(self.subscriber.post(f"/api/alerts/{alert.id}/ack/").status_code, 200)
        alert.refresh_from_db()
        self.assertIsNotNone(alert.acknowledged_at)
        self.assertNotIn(alert.id, [a["id"] for a in self.subscriber.get("/api/dashboard/").data["alerts"]])

    def test_relay_command_replaces_the_pending_one(self):
        self.subscriber.post("/api/relay/commands/", {"desired_state": "OFF"}, format="json")
        self.subscriber.post("/api/relay/commands/", {"desired_state": "ON"}, format="json")
        self.assertEqual(list(RelayCommand.objects.filter(meter=self.meter).values_list("requested_state", "status")),
                         [("ON", "PENDING"), ("OFF", "SUPERSEDED")])

    def test_token_issue_apply_creates_recharge_and_balance(self):
        issued = self.admin.post("/api/recharges/manual/issue/", {"meter_id": self.meter.meter_id, "energy_kwh": 3}, format="json")
        self.assertEqual(issued.status_code, 201)
        applied = self.subscriber.post("/api/recharges/manual/apply/", {"token": issued.data["token"]}, format="json")
        self.assertEqual(applied.status_code, 202)
        self.meter.refresh_from_db()
        self.assertEqual(self.meter.balance_kwh, Decimal("13"))
        recharge = Recharge.objects.get(meter=self.meter)
        self.assertEqual((recharge.source, recharge.status, recharge.energy_kwh), ("SAISIE_MANUELLE", "APPLIED", Decimal("3")))
        self.assertIsNotNone(ManualToken.objects.get(meter=self.meter).used_at)

    def test_news_full_crud_by_admin(self):
        created = self.admin.post("/api/news/", {"title": "Travaux", "summary": "Poste Himbi", "category": "Réseau",
                                                 "territory": "Goma"}, format="json")
        article_id = created.data["id"]
        self.admin.patch(f"/api/news/{article_id}/", {"is_published": True}, format="json")
        self.assertTrue(NewsArticle.objects.get(pk=article_id).is_published)
        self.assertEqual(self.subscriber.get(f"/api/news/{article_id}/").status_code, 200)
        self.assertEqual(self.admin.delete(f"/api/news/{article_id}/").status_code, 204)
        self.assertFalse(NewsArticle.objects.filter(pk=article_id).exists())

    def test_broadcast_draft_edit_delete(self):
        draft = self.admin.post("/api/admin/broadcasts/", {"kind": "COUPURE", "raw_input": "coupure Katindo samedi 8h-14h"}, format="json")
        item_id = draft.data["id"]
        self.admin.patch(f"/api/admin/broadcasts/{item_id}/", {"title": "Coupure à Katindo samedi"}, format="json")
        self.assertEqual(Broadcast.objects.get(pk=item_id).title, "Coupure à Katindo samedi")
        self.assertEqual(self.admin.delete(f"/api/admin/broadcasts/{item_id}/").status_code, 204)
        self.assertFalse(Broadcast.objects.filter(pk=item_id).exists())

    def test_reseller_sale_and_review(self):
        reseller = Reseller.objects.get(reseller_code="REV-DEMO01")
        reseller_user(reseller)
        set_secret(reseller, "Rev#2026")
        reseller.save()
        client = bearer(issue_reseller_tokens(reseller)[0])
        sold = client.post("/api/reseller/sales/", {"meter_code": METER_CODE, "amount_cdf": 5000, "send_whatsapp": False,
                                                    "secret_code": "Rev#2026"}, format="json")
        self.assertEqual(sold.status_code, 201, sold.data)
        sale = ResellerSale.objects.get(reseller=reseller)
        self.assertEqual((sale.meter_id, sale.amount_cdf, sale.manual_token.meter_id), (self.meter.meter_id, 5000, self.meter.meter_id))
        self.assertEqual(len(client.get("/api/reseller/sales/").data["sales"]), 1)
        reviewed = self.admin.post(f"/api/admin/resellers/{reseller.id}/review/", {"action": "suspend", "reason": "Contrôle"}, format="json")
        self.assertEqual(reviewed.status_code, 200)
        reseller.refresh_from_db()
        self.assertEqual((reseller.status, reseller.reviewed_by), ("SUSPENDED", "chef"))


class MaintenanceCommandTests(TestCase):
    def test_purge_sessions_removes_only_expired_ones(self):
        now = timezone.now()
        AuthSession.objects.create(jti="old", username="u", expires_at=now - timedelta(days=1))
        AuthSession.objects.create(jti="live", username="u", expires_at=now + timedelta(days=1))
        call_command("purge_sessions", stdout=StringIO())
        self.assertEqual(list(AuthSession.objects.values_list("jti", flat=True)), ["live"])

    def test_purge_demo_removes_protected_financial_history(self):
        demo = make_meter("VSF-DEMO-TEST", code="12121212121212121212", is_demo=True)
        Recharge.objects.create(meter=demo, source=Recharge.SOURCE_APP, energy_kwh=1, applied_at=timezone.now())
        issue_manual_token(demo, Decimal("1"))
        call_command("purge_demo", "--confirm", stdout=StringIO())
        self.assertFalse(Meter.objects.filter(is_demo=True).exists())
        self.assertFalse(Recharge.objects.filter(meter_id="VSF-DEMO-TEST").exists())


class BackupTests(TransactionTestCase):
    """Sauvegarde et restauration réelles (base de test SQLite)."""

    def setUp(self):
        self.directory = Path(tempfile.mkdtemp())
        self.meter = make_meter()
        Recharge.objects.create(meter=self.meter, source=Recharge.SOURCE_APP, energy_kwh=Decimal("4"), applied_at=timezone.now())

    def tearDown(self):
        shutil.rmtree(self.directory, ignore_errors=True)

    def test_backup_is_verified_and_restores_deleted_rows(self):
        result = create_backup(self.directory, keep=3, with_media=False)
        manifest = read_manifest(result.path)
        self.assertEqual(manifest["tables"]["energy_recharge"], 1)
        self.assertTrue(manifest["last_migration"])
        # Incident : l'historique est effacé par erreur…
        Recharge.objects.all().delete()
        self.assertEqual(Recharge.objects.count(), 0)
        # …puis restauré depuis la sauvegarde.
        restore_backup(result.path, with_media=False)
        self.assertEqual(Recharge.objects.get().energy_kwh, Decimal("4"))

    def test_altered_backup_is_refused(self):
        result = create_backup(self.directory, keep=3, with_media=False)
        # db.sqlite3.gz (SQLite) ou db.dump (PostgreSQL) selon la base des tests.
        [archive] = [p for p in result.path.iterdir() if p.name.startswith("db.")]
        archive.write_bytes(archive.read_bytes()[:-10] + b"0123456789")
        with self.assertRaises(BackupError):
            restore_backup(result.path, with_media=False)

    def test_rotation_keeps_the_most_recent(self):
        for _ in range(4):
            create_backup(self.directory, keep=2, with_media=False)
        self.assertEqual(len(list_backups(self.directory)), 2)

    def test_commands(self):
        out = StringIO()
        call_command("backup_db", "--dir", str(self.directory), "--no-media", stdout=out)
        self.assertIn("Sauvegarde vérifiée", out.getvalue())
        backup = list_backups(self.directory)[0]
        out = StringIO()
        call_command("restore_db", "--from", str(backup), stdout=out)  # sans --confirm : contrôle seulement
        self.assertIn("intègre", out.getvalue())
        self.assertEqual(Recharge.objects.count(), 1)


class AdminSiteTests(TestCase):
    def setUp(self):
        self.meter = make_meter()
        self.staff = User.objects.create_superuser("gestion", password="x-solide-1")
        self.client.force_login(self.staff)

    def test_every_admin_page_opens(self):
        for model in ("sector", "meter", "subscriber", "telemetry", "recharge", "manualtoken", "paymentevent", "alert",
                      "relaycommand", "budgetsetting", "energyplan", "newsarticle", "authsession", "reseller",
                      "resellersale", "broadcast", "notificationlog"):
            with self.subTest(model=model):
                self.assertEqual(self.client.get(f"/gestion/energy/{model}/").status_code, 200)
        self.assertEqual(self.client.get(f"/gestion/energy/meter/{self.meter.pk}/change/").status_code, 200)

    def test_history_cannot_be_edited_and_balance_is_read_only(self):
        self.assertEqual(self.client.get("/gestion/energy/recharge/add/").status_code, 403)
        response = self.client.get(f"/gestion/energy/meter/{self.meter.pk}/change/")
        self.assertNotIn('name="balance_kwh"', response.content.decode())

    def test_back_office_requires_staff(self):
        self.client.logout()
        self.assertEqual(self.client.get("/gestion/").status_code, 302)  # redirection vers la connexion
