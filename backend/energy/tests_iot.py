"""Communication IoT (audit du 4 décembre 2026).

- communication fiable : rejeu refusé, mesure en retard sans effet sur l'état courant ;
- identification : clé propre d'un compteur, clé commune alors refusée pour lui ;
- coupure GSM : renvoi par lots, horloge recalée et mesures ré-horodatées ;
- accusés des commandes : par identifiant, échec après plusieurs transmissions ;
- synchronisation : heure serveur dans chaque réponse ;
- hors ligne : battement de cœur = télémétrie seule, détection sans trafic, retour signalé.
"""
import json
import tempfile
import uuid
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.utils import timezone

from .device_storage import FlashQueue, Forwarder, TransportError
from .models import Alert, Meter, Recharge, RelayCommand, Sector
from .services import COMMAND_TIMEOUT, check_heartbeats, sign_body

KEY = "cle-commune-des-compteurs-de-test-0123456789abcd"


def reading(meter_id="VSF-IOT-001", when=None, relay=True, **extra):
    return {
        # message_id : UUID (contrat du compteur) ; un libellé lisible est converti en UUID stable.
        "message_id": str(uuid.uuid5(uuid.NAMESPACE_URL, extra.pop("message_id", str(uuid.uuid4())))),
        "meter_id": meter_id,
        "device_timestamp": (when or timezone.now()).isoformat(),
        "voltage": 220.0, "current": 1.0, "power": 200.0 if relay else 0.0, "energy_consumed": 10.0,
        "balance_kwh": 8.0, "relay_status": relay, "signal_strength": 70, "device_status": "ONLINE",
        "firmware_version": "test-1", **extra,
    }


class IotTestCase(TestCase):
    def setUp(self):
        # Dans setUp (un décorateur sur la classe de base ne s'appliquerait pas aux sous-classes).
        patcher = patch.dict("os.environ", {"VIRUNGA_IOT_HMAC_SECRET": KEY})
        patcher.start()
        self.addCleanup(patcher.stop)
        cache.clear()
        sector = Sector.objects.create(name="Goma — IoT", territory="Goma")
        self.meter = Meter.objects.create(meter_id="VSF-IOT-001", sector=sector, subscriber_code="31313131313131313131",
                                          balance_kwh=Decimal("8"), device_status="OFFLINE")

    def send(self, payload, key=KEY, path="/api/iot/telemetry"):
        raw = json.dumps(payload).encode()
        return self.client.post(path, raw, content_type="application/json", HTTP_X_VIRUNGA_SIGNATURE=sign_body(raw, key))


class ReliabilityTests(IotTestCase):
    def test_reply_carries_server_time_and_replay_is_refused(self):
        payload = reading()
        first = self.send(payload)
        self.assertEqual(first.status_code, 202)
        self.assertIn("server_time", first.json())
        self.assertEqual(self.send(payload).status_code, 409)

    def test_late_reading_is_kept_but_does_not_rewind_live_state(self):
        now = timezone.now()
        self.send(reading(when=now, relay=False, balance_kwh=3.0, message_id="recent"))
        late = self.send(reading(when=now - timedelta(minutes=2), relay=True, balance_kwh=7.0, message_id="late"))
        self.assertEqual(late.status_code, 202)
        self.meter.refresh_from_db()
        self.assertEqual(self.meter.balance_kwh, Decimal("3.000"))
        self.assertTrue(self.meter.telemetry.filter(message_id=str(uuid.uuid5(uuid.NAMESPACE_URL, "late"))).exists())

    def test_clock_error_answers_server_time(self):
        response = self.send(reading(when=timezone.now() - timedelta(hours=1)))
        self.assertEqual(response.status_code, 400)
        self.assertIn("server_time", response.json())


class IdentityTests(IotTestCase):
    def test_own_key_replaces_the_shared_key(self):
        out = StringIO()
        call_command("provision_meter_key", "--meter", self.meter.meter_id, stdout=out)
        own_key = out.getvalue().strip().splitlines()[-1]
        self.assertEqual(len(own_key), 48)
        self.assertEqual(self.send(reading(message_id="a"), key=KEY).status_code, 401)  # clé commune refusée
        self.assertEqual(self.send(reading(message_id="b"), key=own_key).status_code, 202)

    def test_rotation_requires_explicit_flag(self):
        call_command("provision_meter_key", "--meter", self.meter.meter_id, stdout=StringIO())
        with self.assertRaisesMessage(CommandError, "--rotate"):
            call_command("provision_meter_key", "--meter", self.meter.meter_id, stdout=StringIO())


class CommandAckTests(IotTestCase):
    def test_command_is_tracked_then_acknowledged_by_id(self):
        command = RelayCommand.objects.create(meter=self.meter, requested_state="OFF", requested_by="abonne")
        self.meter.relay_status = "OFF"
        self.meter.save(update_fields=["relay_status"])
        reply = self.send(reading(relay=True, message_id="r1")).json()
        self.assertEqual(reply["relay_command"]["command_id"], str(command.uuid))  # identifiant unique transmis au compteur
        command.refresh_from_db()
        self.assertEqual((command.status, command.delivery_count), ("SENT", 1))
        self.assertIsNotNone(command.sent_at)
        self.send(reading(relay=True, message_id="r2", command_acks=[str(command.id)]))
        command.refresh_from_db()
        self.assertEqual(command.status, "APPLIED")

    def test_command_never_executed_fails_with_an_alert(self):
        command = RelayCommand.objects.create(meter=self.meter, requested_state="OFF", requested_by="abonne",
                                              sent_at=timezone.now() - COMMAND_TIMEOUT - timedelta(seconds=1),
                                              delivery_count=3)
        self.meter.relay_status = "OFF"
        self.meter.save(update_fields=["relay_status"])
        self.send(reading(relay=True, message_id="stuck"))
        command.refresh_from_db()
        self.assertEqual(command.status, "FAILED")
        self.assertTrue(Alert.objects.filter(meter=self.meter, kind="COMMANDE_NON_EXECUTEE").exists())


class OfflineDetectionTests(IotTestCase):
    def test_only_telemetry_counts_as_a_heartbeat(self):
        self.send(reading(message_id="hb"))
        self.meter.refresh_from_db()
        self.assertEqual(self.meter.device_status, "ONLINE")
        Meter.objects.filter(pk=self.meter.pk).update(last_seen_at=timezone.now() - timedelta(minutes=10))
        # Une recharge modifie le compteur mais ne prouve pas qu'il communique.
        Recharge.objects.create(meter=self.meter, source=Recharge.SOURCE_APP, energy_kwh=1, applied_at=timezone.now())
        self.meter.refresh_from_db()
        self.meter.save()
        self.assertEqual([m.pk for m in check_heartbeats(force=True)], [self.meter.pk])

    @patch("energy.services.HEARTBEAT_TIMEOUT", timedelta(seconds=120))  # défaut, quel que soit le .env
    def test_alert_sweep_detects_silence_without_any_traffic(self):
        Meter.objects.filter(pk=self.meter.pk).update(device_status="ONLINE", last_seen_at=timezone.now() - timedelta(minutes=5))
        out = StringIO()
        call_command("alert_sweep", stdout=out)
        self.assertIn(self.meter.meter_id, json.loads(out.getvalue())["meters_gone_offline"])
        self.assertTrue(Alert.objects.filter(meter=self.meter, kind="PERTE_COMMUNICATION").exists())

    @patch("energy.services.HEARTBEAT_TIMEOUT", timedelta(seconds=360))
    def test_demo_threshold_from_env_keeps_a_slow_meter_online(self):
        # Démo Wokwi : VIRUNGA_HEARTBEAT_TIMEOUT_SECONDS=360, un envoi toutes les 3 à 4 min réelles.
        Meter.objects.filter(pk=self.meter.pk).update(device_status="ONLINE", last_seen_at=timezone.now() - timedelta(minutes=4))
        self.assertNotIn(self.meter.pk, [m.pk for m in check_heartbeats(force=True)])
        Meter.objects.filter(pk=self.meter.pk).update(last_seen_at=timezone.now() - timedelta(minutes=7))
        self.assertIn(self.meter.pk, [m.pk for m in check_heartbeats(force=True)])

    def test_return_online_closes_the_loss_alert(self):
        Meter.objects.filter(pk=self.meter.pk).update(device_status="ONLINE", last_seen_at=timezone.now() - timedelta(minutes=30))
        check_heartbeats(force=True)
        self.send(reading(message_id="back"))
        self.assertFalse(Alert.objects.filter(meter=self.meter, kind="PERTE_COMMUNICATION", acknowledged_at__isnull=True).exists())
        restored = Alert.objects.get(meter=self.meter, kind="COMMUNICATION_RETABLIE")
        self.assertIn("30 min", restored.message)
        self.meter.refresh_from_db()
        self.assertEqual(self.meter.device_status, "ONLINE")


class StoreAndForwardClockTests(TestCase):
    """Le compteur à l'horloge dérivée se recale au lieu de perdre ses mesures."""

    def test_skewed_records_are_restamped_and_resent(self):
        directory = Path(tempfile.mkdtemp())
        queue = FlashQueue(directory / "q.jsonl")
        server_now = timezone.now()
        queue.append({"message_id": "x", "device_timestamp": (server_now - timedelta(minutes=30)).isoformat()})
        sent = []

        def send(kind, body):
            stamp = timezone.datetime.fromisoformat(body["device_timestamp"])
            if abs((stamp - server_now).total_seconds()) > 600:
                raise TransportError("HTTP 400", status=400, retry=False,
                                     body={"errors": {"non_field_errors": ["Message trop ancien (plus de 10 minutes)."]},
                                           "server_time": server_now.isoformat()})
            sent.append(body)
            return 202, {"accepted": True, "server_time": server_now.isoformat()}

        corrections = []
        forwarder = Forwarder(queue, send, "VSF-X", on_server_time=lambda t: corrections.append(t) or 1800.0)
        forwarder.flush(0.0, server_now - timedelta(minutes=30))
        self.assertEqual(len(sent), 1)  # renvoyée après ré-horodatage, et non écartée
        self.assertEqual(len(queue), 0)
        self.assertTrue(corrections)


class StaleLossAlertTests(IotTestCase):
    def test_any_accepted_reading_closes_a_stale_loss_alert(self):
        # Compteur déjà ONLINE mais alerte de perte restée ouverte (ancienne version, sweep manqué).
        Meter.objects.filter(pk=self.meter.pk).update(device_status="ONLINE", last_seen_at=timezone.now())
        Alert.objects.create(meter=self.meter, kind="PERTE_COMMUNICATION", severity="CRITICAL", message="ancienne")
        self.assertEqual(self.send(reading(message_id="stale")).status_code, 202)
        self.assertFalse(Alert.objects.filter(meter=self.meter, kind="PERTE_COMMUNICATION", acknowledged_at__isnull=True).exists())

    def test_stale_alert_is_closed_without_a_recovery_notice(self):
        Meter.objects.filter(pk=self.meter.pk).update(device_status="ONLINE", last_seen_at=timezone.now())
        Alert.objects.create(meter=self.meter, kind="PERTE_COMMUNICATION", severity="CRITICAL", message="ancienne")
        self.send(reading(message_id="quiet"))
        self.assertFalse(Alert.objects.filter(meter=self.meter, kind="COMMUNICATION_RETABLIE").exists())
