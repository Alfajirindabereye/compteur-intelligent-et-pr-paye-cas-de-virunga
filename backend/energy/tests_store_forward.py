"""Store & forward : mesures gardées par le compteur pendant une coupure réseau.

Côté serveur : lot signé ``/api/iot/telemetry/batch``, horodatage d'origine conservé,
doublons sans effet, état courant jamais remplacé par un vieux relevé.
Côté compteur : file persistante (flash), état local (EEPROM), reprise sur erreur.
"""
import json
import os
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .device_storage import BATCH_SIZE, DeviceState, FlashQueue, Forwarder, TransportError, backoff_delay
from .models import Meter, Recharge, Sector, Telemetry
from .tests import IOT_SECRET, encode_payload, make_payload, signed_headers

METER = "VSF-000001"


class BatchIngestTests(TestCase):
    def setUp(self):
        cache.clear()
        sector = Sector.objects.create(name="Goma — Karisimbi", territory="Goma")
        self.meter = Meter.objects.create(meter_id=METER, sector=sector, device_status="ONLINE", balance_kwh=18.42)

    def post(self, path, body_obj, secret=IOT_SECRET):
        body = encode_payload(body_obj)
        with patch.dict(os.environ, {"VIRUNGA_IOT_HMAC_SECRET": IOT_SECRET}):
            return APIClient().post(path, body, content_type="application/json", **signed_headers(body, secret))

    def batch(self, records, secret=IOT_SECRET):
        return self.post("/api/iot/telemetry/batch", {"meter_id": METER, "records": records}, secret)

    def test_live_endpoint_keeps_device_timestamp_not_reception_time(self):
        measured = timezone.now() - timedelta(minutes=4)  # horloge du compteur décalée / envoi retardé
        payload = make_payload(device_timestamp=measured.isoformat())
        self.assertEqual(self.post("/api/iot/telemetry", payload).status_code, 202)
        row = Telemetry.objects.get(message_id=payload["message_id"])
        self.assertEqual(row.applied_at, measured)
        self.assertGreater(row.synced_at - row.applied_at, timedelta(minutes=3))

    def test_live_endpoint_still_refuses_old_measure(self):
        payload = make_payload(device_timestamp=(timezone.now() - timedelta(minutes=30)).isoformat())
        response = self.post("/api/iot/telemetry", payload)
        self.assertEqual(response.status_code, 400)

    def test_batch_stores_hours_old_measures_at_their_original_time(self):
        now = timezone.now()
        stamps = [now - timedelta(hours=3) + timedelta(minutes=minute) for minute in range(0, 180, 30)]
        records = [make_payload(device_timestamp=stamp.isoformat(), energy_consumed=10 + index * 0.2, balance_kwh=18.0 - index * 0.2)
                   for index, stamp in enumerate(stamps)]
        response = self.batch(list(reversed(records)))  # ordre d'arrivée quelconque
        self.assertEqual(response.status_code, 202, response.data)
        self.assertEqual((response.data["stored"], response.data["duplicate"], response.data["rejected"]), (6, 0, 0))
        saved = list(Telemetry.objects.filter(meter=self.meter).order_by("applied_at").values_list("applied_at", flat=True))
        self.assertEqual(saved, stamps)
        # La plus récente devient l'état courant (solde rapporté par le compteur).
        self.meter.refresh_from_db()
        self.assertEqual(float(self.meter.balance_kwh), 17.0)
        self.assertTrue(response.data["live_state_updated"])

    def test_old_batch_never_overwrites_newer_live_state(self):
        self.assertEqual(self.post("/api/iot/telemetry", make_payload(balance_kwh=12.0, energy_consumed=20.0)).status_code, 202)
        old = make_payload(device_timestamp=(timezone.now() - timedelta(hours=2)).isoformat(), balance_kwh=15.0, energy_consumed=19.0)
        response = self.batch([old])
        self.assertEqual(response.data["stored"], 1)
        self.assertFalse(response.data["live_state_updated"])
        self.meter.refresh_from_db()
        self.assertEqual(float(self.meter.balance_kwh), 12.0)
        self.assertEqual(float(self.meter.energy_kwh), 20.0)

    def test_resent_batch_is_idempotent_and_invalid_items_are_isolated(self):
        stamp = (timezone.now() - timedelta(hours=1)).isoformat()
        good = make_payload(device_timestamp=stamp)
        self.batch([good])
        too_old = make_payload(device_timestamp=(timezone.now() - timedelta(days=8)).isoformat())
        other_meter = make_payload(meter_id="VSF-AUTRE")
        incoherent = make_payload(power=29000.0)
        response = self.batch([good, too_old, other_meter, incoherent, make_payload()])
        self.assertEqual(response.status_code, 202)
        self.assertEqual((response.data["stored"], response.data["duplicate"], response.data["rejected"]), (1, 1, 3))
        self.assertEqual(Telemetry.objects.filter(meter=self.meter).count(), 2)

    def test_batch_requires_signature_and_bounds(self):
        self.assertEqual(self.batch([make_payload()], secret="mauvais").status_code, 401)
        self.assertEqual(self.batch([]).status_code, 400)
        self.assertEqual(self.batch([make_payload() for _ in range(201)]).status_code, 400)
        unknown = self.post("/api/iot/telemetry/batch", {"meter_id": "INCONNU", "records": [make_payload(meter_id="INCONNU")]})
        self.assertEqual(unknown.status_code, 404)

    def test_batch_returns_pending_credits_and_accepts_acks(self):
        recharge = Recharge.objects.create(meter=self.meter, source="SAISIE_MANUELLE",
                                           energy_kwh=5, status=Recharge.STATUS_APPLIED, applied_at=timezone.now())
        response = self.batch([make_payload()])
        self.assertEqual([credit["id"] for credit in response.data["credits"]], [recharge.id])
        acked = self.batch([make_payload(credit_acks=[recharge.id])])
        self.assertEqual(acked.data["credits"], [])


class FlashQueueTests(TestCase):
    def test_measures_survive_restart_and_pointer_skips_sent_ones(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "m.queue.jsonl"
            queue = FlashQueue(path, capacity=100)
            for index in range(5):
                queue.append({"n": index})
            queue.drop(2)
            reborn = FlashQueue(path, capacity=100)  # redémarrage / coupure de courant
            self.assertEqual([item["n"] for item in reborn.peek(10)], [2, 3, 4])

    def test_truncated_last_line_is_discarded(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "m.queue.jsonl"
            queue = FlashQueue(path)
            queue.append({"n": 1})
            with open(path, "a", encoding="utf-8") as handle:
                handle.write('{"n": 2, "volt')  # écriture interrompue par la coupure
            reborn = FlashQueue(path)
            self.assertEqual(reborn.peek(10), [{"n": 1}])
            self.assertEqual(reborn.corrupted, 1)
            reborn.append({"n": 3})
            self.assertEqual(FlashQueue(path).peek(10), [{"n": 1}, {"n": 3}])

    def test_capacity_drops_oldest_and_counts_them(self):
        with TemporaryDirectory() as folder:
            queue = FlashQueue(Path(folder) / "m.queue.jsonl", capacity=3)
            for index in range(5):
                queue.append({"n": index})
            self.assertEqual([item["n"] for item in queue.peek(10)], [2, 3, 4])
            self.assertEqual(queue.dropped, 2)
            self.assertEqual([item["n"] for item in FlashQueue(Path(folder) / "m.queue.jsonl", capacity=3).peek(10)], [2, 3, 4])

    def test_device_state_round_trip(self):
        with TemporaryDirectory() as folder:
            eeprom = DeviceState(Path(folder) / "m.state.json")
            self.assertIsNone(eeprom.load())
            eeprom.save({"energy_kwh": 1.5, "balance_kwh": 7.25, "relay_status": False, "applied_credits": {4, 2}, "voltage": 220})
            self.assertEqual(eeprom.load(), {"energy_kwh": 1.5, "balance_kwh": 7.25, "relay_status": False, "applied_credits": {2, 4},
                                        "clock_offset": 0.0, "executed_commands": []})


class ForwarderTests(TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.queue = FlashQueue(Path(self.folder.name) / "m.queue.jsonl")
        self.calls = []
        self.network_up = True
        self.status_error = None

    def tearDown(self):
        self.folder.cleanup()

    def send(self, kind, body):
        if not self.network_up:
            raise TransportError("réseau coupé")
        if self.status_error:
            raise TransportError("refus", status=self.status_error)
        self.calls.append((kind, len(body["records"]) if kind == "batch" else 1))
        return 202, {"accepted": True, "stored": len(body.get("records", [])), "credits": [], "relay_command": None}

    def record(self, minutes_ago=0):
        return make_payload(device_timestamp=(timezone.now() - timedelta(minutes=minutes_ago)).isoformat())

    def test_outage_keeps_measures_then_sends_them_in_batches(self):
        forwarder = Forwarder(self.queue, self.send, METER, base_delay=5)
        self.network_up = False
        for index in range(450):
            self.queue.append(self.record(minutes_ago=450 - index))
        self.assertIsNone(forwarder.flush(0, timezone.now()))
        self.assertEqual(len(self.queue), 450)
        self.assertFalse(forwarder.ready(1))  # backoff : pas de nouvel essai immédiat
        self.network_up = True
        replies = forwarder.flush(10_000, timezone.now())
        self.assertEqual(len(replies), 3)
        self.assertEqual(self.calls, [("batch", BATCH_SIZE), ("batch", BATCH_SIZE), ("batch", 50)])
        self.assertEqual(len(self.queue), 0)
        self.assertEqual(forwarder.failures, 0)

    def test_single_fresh_measure_uses_live_endpoint(self):
        forwarder = Forwarder(self.queue, self.send, METER)
        self.queue.append(self.record())
        forwarder.flush(0, timezone.now())
        self.assertEqual(self.calls, [("single", 1)])

    def test_configuration_errors_keep_measures(self):
        forwarder = Forwarder(self.queue, self.send, METER)
        self.queue.append(self.record())
        for status in (401, 404, 503):
            self.status_error = status
            self.assertIsNone(forwarder.flush(10_000 * status, timezone.now()))
            self.assertEqual(len(self.queue), 1)

    def test_already_received_measure_is_dropped(self):
        forwarder = Forwarder(self.queue, self.send, METER)
        self.queue.append(self.record())
        self.status_error = 409
        self.assertEqual(forwarder.flush(0, timezone.now()), [])
        self.assertEqual(len(self.queue), 0)

    def test_backoff_grows_and_is_capped(self):
        with patch("energy.device_storage.random.uniform", return_value=1.0):
            self.assertEqual([backoff_delay(n, 5) for n in (1, 2, 3, 4)], [5, 10, 20, 40])
            self.assertEqual(backoff_delay(20, 5), 300)


class EndToEndStoreForwardTests(TestCase):
    """Le vrai Forwarder envoie au vrai backend (client de test) après une coupure."""

    def setUp(self):
        cache.clear()
        sector = Sector.objects.create(name="Goma", territory="Goma")
        self.meter = Meter.objects.create(meter_id=METER, sector=sector, device_status="ONLINE", balance_kwh=18.42)

    def test_outage_of_one_hour_loses_nothing(self):
        def send(kind, body):
            raw = json.dumps(body).encode()
            path = "/api/iot/telemetry" if kind == "single" else "/api/iot/telemetry/batch"
            with patch.dict(os.environ, {"VIRUNGA_IOT_HMAC_SECRET": IOT_SECRET}):
                response = APIClient().post(path, raw, content_type="application/json", **signed_headers(raw))
            if response.status_code >= 300:
                raise TransportError(f"HTTP {response.status_code}", status=response.status_code)
            return response.status_code, response.data

        with TemporaryDirectory() as folder:
            queue = FlashQueue(Path(folder) / "q.jsonl")
            now = timezone.now()
            for index in range(720):  # 1 h à 5 s
                queue.append(make_payload(device_timestamp=(now - timedelta(seconds=5 * (720 - index))).isoformat(),
                                          energy_consumed=10 + index * 0.001, balance_kwh=18 - index * 0.001))
            replies = Forwarder(queue, send, METER).flush(0, now)
        self.assertEqual(sum(reply["stored"] for reply in replies), 720)
        self.assertEqual(Telemetry.objects.filter(meter=self.meter).count(), 720)
        first = Telemetry.objects.filter(meter=self.meter).order_by("applied_at").first()
        self.assertLess(first.applied_at, now - timedelta(minutes=59))
        self.meter.refresh_from_db()
        self.assertAlmostEqual(float(self.meter.balance_kwh), 18 - 719 * 0.001, places=3)
