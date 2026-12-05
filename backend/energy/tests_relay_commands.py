"""Commandes de relais : identifiant unique, idempotence, statuts complets, historique.

Chaque test suit le vrai parcours : demande de l'abonné par l'API, puis télémétrie signée
du compteur (envoi, accusé de réception, exécution), ou silence du compteur (échec,
expiration par le balayage périodique).
"""
import uuid
from datetime import timedelta
from io import StringIO

from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import Alert, RelayCommand, RelayCommandEvent
from .relay_commands import COMMAND_MAX_DELIVERIES, COMMAND_RATE_LIMIT, COMMAND_TIMEOUT, COMMAND_TTL, expire_overdue
from .services import desired_relay_state
from .tests_iot import IotTestCase, reading


class RelayCommandTestCase(IotTestCase):
    def setUp(self):
        super().setUp()
        self.meter.owner_open_id = "abonne-relais"
        self.meter.save(update_fields=["owner_open_id"])
        self.api = APIClient()
        self.api.force_authenticate(User.objects.create_user(username="abonne-relais"))

    def request(self, state, key=None):
        headers = {"HTTP_IDEMPOTENCY_KEY": key} if key else {}
        return self.api.post("/api/relay/commands/", {"desired_state": state}, format="json", **headers)

    def statuses(self, command):
        return list(command.events.values_list("status", flat=True))


class IdentifierTests(RelayCommandTestCase):
    def test_each_command_has_a_unique_identifier_sent_to_the_meter(self):
        first = self.request("OFF").json()
        second = self.request("ON").json()
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(str(uuid.UUID(first["id"])), first["id"])  # UUID valide
        self.meter.refresh_from_db()
        reply = self.send(reading(relay=False, message_id="m1")).json()
        self.assertEqual(reply["relay_command"]["command_id"], second["id"])

    def test_the_database_refuses_a_duplicate_identifier(self):
        command = RelayCommand.objects.create(meter=self.meter, requested_state="OFF", requested_by="x", status="APPLIED")
        with self.assertRaises(IntegrityError), transaction.atomic():
            RelayCommand.objects.create(meter=self.meter, requested_state="ON", requested_by="x", status="APPLIED",
                                        uuid=command.uuid)


class IdempotencyTests(RelayCommandTestCase):
    def test_same_key_returns_the_same_command_without_creating_another(self):
        first = self.request("OFF", key="clic-1")
        retry = self.request("OFF", key="clic-1")
        self.assertEqual((first.status_code, retry.status_code), (202, 200))
        self.assertEqual(first.json()["id"], retry.json()["id"])
        self.assertFalse(retry.json()["created"])
        self.assertEqual(RelayCommand.objects.filter(meter=self.meter).count(), 1)

    def test_same_key_for_another_order_is_refused(self):
        self.request("OFF", key="clic-2")
        response = self.request("ON", key="clic-2")
        self.assertEqual(response.status_code, 422)
        self.assertIn("idempotency_key", response.json())
        self.assertEqual(RelayCommand.objects.filter(meter=self.meter).count(), 1)

    def test_double_click_without_key_does_not_duplicate_the_order(self):
        first = self.request("OFF").json()
        second = self.request("OFF")
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json()["id"], first["id"])
        self.assertEqual(RelayCommand.objects.filter(meter=self.meter).count(), 1)

    def test_malformed_key_is_refused(self):
        response = self.request("OFF", key="clé avec espaces")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(RelayCommand.objects.exists())

    def test_meter_side_repeated_ack_does_not_change_anything(self):
        command_id = self.request("OFF").json()["id"]
        self.send(reading(relay=True, message_id="s1"))
        self.send(reading(relay=False, message_id="s2", command_acks=[command_id]))
        self.send(reading(relay=False, message_id="s3", command_acks=[command_id]))  # accusé répété
        command = RelayCommand.objects.get(uuid=command_id)
        self.assertEqual(command.status, "APPLIED")
        self.assertEqual(self.statuses(command).count("APPLIED"), 1)


class StatusTests(RelayCommandTestCase):
    def test_pending_sent_received_executed(self):
        command_id = self.request("OFF").json()["id"]
        command = RelayCommand.objects.get(uuid=command_id)
        self.assertEqual(command.status, "PENDING")
        self.send(reading(relay=True, message_id="t1"))
        command.refresh_from_db()
        self.assertEqual(command.status, "SENT")
        # Le firmware accuse réception, mais attend avant d'ouvrir le relais.
        self.send(reading(relay=True, message_id="t2", command_received=[command_id]))
        command.refresh_from_db()
        self.assertEqual(command.status, "RECEIVED")
        self.assertIsNotNone(command.received_at)
        self.send(reading(relay=False, message_id="t3", command_acks=[command_id]))
        command.refresh_from_db()
        self.assertEqual(command.status, "APPLIED")
        # Reçue puis retransmise jusqu'à l'exécution (un compteur redémarré l'aurait oubliée).
        self.assertEqual(self.statuses(command), ["CREATED", "SENT", "RECEIVED", "SENT", "APPLIED"])

    def test_failed_after_several_deliveries(self):
        command_id = self.request("OFF").json()["id"]
        for index in range(COMMAND_MAX_DELIVERIES):
            self.send(reading(relay=True, message_id=f"f{index}"))
        RelayCommand.objects.filter(uuid=command_id).update(sent_at=timezone.now() - COMMAND_TIMEOUT - timedelta(seconds=1))
        self.send(reading(relay=True, message_id="f-last"))
        command = RelayCommand.objects.get(uuid=command_id)
        self.assertEqual(command.status, "FAILED")
        self.assertTrue(Alert.objects.filter(meter=self.meter, kind="COMMANDE_NON_EXECUTEE").exists())

    def test_expired_when_the_meter_comes_back_too_late(self):
        command_id = self.request("OFF").json()["id"]
        RelayCommand.objects.filter(uuid=command_id).update(expires_at=timezone.now() - timedelta(seconds=1))
        reply = self.send(reading(relay=True, message_id="e1")).json()
        command = RelayCommand.objects.get(uuid=command_id)
        self.assertEqual(command.status, "EXPIRED")
        self.assertIsNone(reply["relay_command"])  # une coupure expirée n'est plus envoyée
        self.assertTrue(Alert.objects.filter(meter=self.meter, kind="COMMANDE_EXPIREE").exists())
        self.meter.refresh_from_db()
        self.assertEqual(desired_relay_state(self.meter), "ON")

    def test_silent_meter_commands_expire_through_the_periodic_sweep(self):
        command_id = self.request("OFF").json()["id"]
        RelayCommand.objects.filter(uuid=command_id).update(expires_at=timezone.now() - timedelta(seconds=1))
        out = StringIO()
        call_command("alert_sweep", stdout=out)
        self.assertIn('"relay_commands_expired": 1', out.getvalue())
        self.assertEqual(RelayCommand.objects.get(uuid=command_id).status, "EXPIRED")
        self.assertEqual(expire_overdue(), [])  # déjà traitée : rien de plus

    def test_new_order_supersedes_the_one_in_progress(self):
        first = self.request("OFF").json()["id"]
        self.request("ON")
        self.assertEqual(RelayCommand.objects.get(uuid=first).status, "SUPERSEDED")

    def test_a_command_is_valid_for_the_documented_delay(self):
        command = RelayCommand.objects.get(uuid=self.request("OFF").json()["id"])
        self.assertAlmostEqual((command.expires_at - command.created_at).total_seconds(),
                               COMMAND_TTL.total_seconds(), delta=5)

    def test_database_allows_only_one_command_in_progress(self):
        RelayCommand.objects.create(meter=self.meter, requested_state="OFF", requested_by="x", status="SENT")
        with self.assertRaises(IntegrityError), transaction.atomic():
            RelayCommand.objects.create(meter=self.meter, requested_state="ON", requested_by="x", status="RECEIVED")


class HistoryTests(RelayCommandTestCase):
    def test_every_operation_is_recorded_and_readable_by_the_subscriber(self):
        command_id = self.request("OFF").json()["id"]
        self.send(reading(relay=True, message_id="h1"))
        self.send(reading(relay=False, message_id="h2", command_acks=[command_id]))
        response = self.api.get("/api/relay/commands/")
        self.assertEqual(response.status_code, 200)
        [item] = response.json()["commands"]
        self.assertEqual(item["id"], command_id)
        self.assertEqual([event["status"] for event in item["events"]], ["CREATED", "SENT", "APPLIED"])
        self.assertTrue(all(event["at"] and event["detail"] for event in item["events"]))
        self.assertIn("pagination", response.json())

    def test_retransmissions_are_logged_up_to_the_limit(self):
        command_id = self.request("OFF").json()["id"]
        for index in range(COMMAND_MAX_DELIVERIES + 3):
            self.send(reading(relay=True, message_id=f"r{index}"))
        command = RelayCommand.objects.get(uuid=command_id)
        self.assertEqual(command.delivery_count, COMMAND_MAX_DELIVERIES + 3)
        self.assertEqual(self.statuses(command).count("SENT"), COMMAND_MAX_DELIVERIES)

    def test_subscriber_sees_only_its_own_commands(self):
        other = User.objects.create_user(username="autre-abonne")
        RelayCommand.objects.create(meter=self.meter, requested_state="OFF", requested_by="abonne-relais")
        client = APIClient()
        client.force_authenticate(other)
        self.assertIn(client.get("/api/relay/commands/").status_code, (403, 404))

    def test_dashboard_shows_the_last_command_even_when_it_failed(self):
        command_id = self.request("OFF").json()["id"]
        RelayCommand.objects.filter(uuid=command_id).update(status="FAILED")
        snapshot = self.api.get("/api/dashboard/").json()
        self.assertIsNone(snapshot["relay_command"])
        self.assertEqual((snapshot["last_relay_command"]["id"], snapshot["last_relay_command"]["status"]),
                         (command_id, "FAILED"))

    def test_history_rows_are_never_edited_from_the_back_office(self):
        from django.contrib.admin.sites import site
        command = RelayCommand.objects.get(uuid=self.request("OFF").json()["id"])
        admin = site._registry[RelayCommand]
        self.assertFalse(admin.has_change_permission(None, command))
        self.assertFalse(admin.has_delete_permission(None, command))
        self.assertEqual(RelayCommandEvent.objects.filter(command=command).count(), 1)


class RelayStateTests(RelayCommandTestCase):
    """Coupure / rétablissement : état réel, état voulu, raison, protection du relais."""

    def test_dashboard_shows_the_measured_state_until_the_meter_executes(self):
        self.send(reading(relay=True, message_id="d0"))
        self.request("OFF")
        # Dès l'acceptation, avant toute mesure : voulu et raison cohérents.
        meter = self.api.get("/api/dashboard/").json()["meter"]
        self.assertEqual((meter["relay_status"], meter["relay_desired"], meter["relay_reason"]),
                         (True, False, "ISOLEMENT_ABONNE"))
        self.send(reading(relay=True, message_id="d1"))  # ordre reçu, pas encore exécuté
        meter = self.api.get("/api/dashboard/").json()["meter"]
        self.assertEqual((meter["relay_status"], meter["relay_desired"], meter["relay_reason"]),
                         (True, False, "ISOLEMENT_ABONNE"))
        self.send(reading(relay=False, power=0.0, message_id="d2"))
        meter = self.api.get("/api/dashboard/").json()["meter"]
        self.assertEqual((meter["relay_status"], meter["relay_desired"]), (False, False))

    def test_empty_credit_is_the_reason_and_restore_is_refused(self):
        self.meter.balance_kwh = 0
        self.meter.save(update_fields=["balance_kwh"])
        self.send(reading(relay=False, power=0.0, balance_kwh=0.0, message_id="z1"))
        self.assertEqual(self.api.get("/api/dashboard/").json()["meter"]["relay_reason"], "SOLDE_EPUISE")
        self.assertEqual(self.request("ON").status_code, 409)

    def test_a_failed_cut_is_no_longer_imposed_by_an_automatic_order(self):
        command_id = self.request("OFF").json()["id"]
        for index in range(COMMAND_MAX_DELIVERIES):
            self.send(reading(relay=True, message_id=f"g{index}"))
        RelayCommand.objects.filter(uuid=command_id).update(sent_at=timezone.now() - COMMAND_TIMEOUT - timedelta(seconds=1))
        reply = self.send(reading(relay=True, message_id="g-last")).json()
        self.assertEqual(RelayCommand.objects.get(uuid=command_id).status, "FAILED")
        self.assertIsNone(reply["relay_command"])  # ni la commande, ni un ordre « automatique » déguisé
        self.meter.refresh_from_db()
        self.assertEqual((self.meter.relay_status, desired_relay_state(self.meter)), ("ON", "ON"))

    def test_too_many_commands_are_refused_to_protect_the_relay(self):
        for index in range(COMMAND_RATE_LIMIT):
            self.assertIn(self.request("OFF" if index % 2 == 0 else "ON").status_code, (202,))
        refused = self.request("OFF" if COMMAND_RATE_LIMIT % 2 == 0 else "ON")
        self.assertEqual(refused.status_code, 429)
        self.assertIn("relais", refused.json()["detail"])
        # Un renvoi de la demande en cours (idempotent) n'est pas une nouvelle commande.
        self.assertEqual(self.request("ON" if COMMAND_RATE_LIMIT % 2 == 0 else "OFF").status_code, 200)


class DataMigrationTests(TransactionTestCase):
    """Migration 0026 sur une base qui contient déjà des commandes (développement, production)."""

    before = [("energy", "0025_mark_seeded_demo_meter")]
    after = [("energy", "0026_relay_command_lifecycle")]

    def tearDown(self):
        MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())

    def test_existing_commands_get_an_identifier_a_status_and_a_history_then_roll_back(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.before)
        old = executor.loader.project_state(self.before).apps
        sector = old.get_model("energy", "Sector").objects.create(name="Migration 0026")
        meter = old.get_model("energy", "Meter").objects.create(meter_id="VSF-MIG-26", sector=sector)
        Command = old.get_model("energy", "RelayCommand")
        now = timezone.now()
        sent = Command.objects.create(meter=meter, requested_state="OFF", requested_by="a", status="PENDING",
                                      sent_at=now, delivery_count=2)
        done = Command.objects.create(meter=meter, requested_state="ON", requested_by="a", status="APPLIED",
                                      acknowledged_at=now)

        executor = MigrationExecutor(connection)
        executor.migrate(self.after)
        new = executor.loader.project_state(self.after).apps
        Command = new.get_model("energy", "RelayCommand")
        rows = {row.pk: row for row in Command.objects.all()}
        self.assertEqual(rows[sent.pk].status, "SENT")  # déjà transmise : « envoyée »
        self.assertEqual(len({row.uuid for row in rows.values()}), 2)
        self.assertTrue(all(row.expires_at for row in rows.values()))
        Event = new.get_model("energy", "RelayCommandEvent")
        self.assertEqual(list(Event.objects.filter(command_id=sent.pk).values_list("status", flat=True)), ["CREATED", "SENT"])
        self.assertEqual(list(Event.objects.filter(command_id=done.pk).values_list("status", flat=True)), ["CREATED", "APPLIED"])

        # Retour arrière : les statuts nouveaux redeviennent des statuts connus de 0025.
        executor = MigrationExecutor(connection)
        executor.migrate(self.before)
        old = executor.loader.project_state(self.before).apps
        self.assertEqual(old.get_model("energy", "RelayCommand").objects.get(pk=sent.pk).status, "PENDING")
