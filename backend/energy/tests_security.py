"""Tests de non-régression de la Priorité 1 (sécurité et robustesse).

- paiement validé par le PIN (et soumis au même verrouillage que la connexion) ;
- signature IoT calculée sur le corps BRUT, avec clé propre au compteur ;
- séries de consommation en heure locale (Africa/Kigali = heure de Goma) ;
- reçu : identifiant non numérique -> 404 (et non 500) ;
- WebSocket : un abonné ne reçoit que les signaux de SON compteur ;
- balayage heartbeat limité à un passage toutes les 15 s.
"""
import os
from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from config.asgi import application

from .accounts import issue_subscriber_tokens
from .models import Meter, Recharge, Sector, Subscriber, Telemetry
from .services import check_heartbeats, notify_telemetry_refresh
from .tests import IOT_SECRET, METER_CODE, TEST_PIN, encode_payload, make_payload, signed_headers
from .consumption import hourly_series


class SecurityBaseTest(TestCase):
    def setUp(self):
        cache.clear()
        self.sector = Sector.objects.create(name="Goma — Karisimbi", territory="Goma")
        self.meter = Meter.objects.create(meter_id="VSF-000001", sector=self.sector, owner_open_id="meter-VSF-000001",
                                          device_status="ONLINE", balance_kwh=18.42, subscriber_code=METER_CODE)
        self.account = Subscriber.objects.create(meter=self.meter, meter_code=METER_CODE, first_name="Amani",
                                                 last_name="Kambale", email="", whatsapp_phone="",
                                                 secret_hash=make_password(TEST_PIN))
        self.user = User.objects.create_user(username="meter-VSF-000001")
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def post_telemetry(self, body: bytes, signature_headers: dict):
        with patch.dict(os.environ, {"VIRUNGA_IOT_HMAC_SECRET": IOT_SECRET}):
            return APIClient().post("/api/iot/telemetry", body, content_type="application/json", **signature_headers)


class PaymentPinTests(SecurityBaseTest):
    def initiate(self, pin):
        return self.client.post("/api/payments/initiate/",
                                {"provider": "pawapay", "amount_cdf": 5000, "phone_number": "0993456789", "network": "ORANGE_COD", "secret_code": pin}, format="json")

    def test_payment_requires_a_pin(self):
        response = self.client.post("/api/payments/initiate/", {"provider": "pawapay", "amount_cdf": 5000, "phone_number": "0993456789", "network": "ORANGE_COD"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("secret_code", response.data)

    def test_wrong_pin_creates_no_pending_recharge(self):
        response = self.initiate("Bad#9999")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.data["remaining_attempts"], 4)
        self.assertFalse(Recharge.objects.filter(meter=self.meter).exists())

    def test_correct_pin_reaches_the_provider_step(self):
        with patch.dict(os.environ, {"PAWAPAY_API_TOKEN": "", "PAWAPAY_SANDBOX_TOKEN": ""}, clear=False):
            response = self.initiate(TEST_PIN)
        # Sans clé PawaPay : 503 explicite (jamais de succès simulé), mais le PIN est passé.
        self.assertEqual(response.status_code, 503)
        # Prestataire indisponible : aucune recharge « fantôme » n'est créée.
        self.assertFalse(Recharge.objects.filter(meter=self.meter).exists())

    def test_payment_pin_failures_share_the_login_lockout(self):
        for _ in range(5):
            self.initiate("Bad#9999")
        self.assertEqual(self.initiate(TEST_PIN).status_code, 423)
        login = APIClient().post("/api/auth/subscriber/login/", {"meter_code": METER_CODE, "secret_code": TEST_PIN}, format="json")
        self.assertEqual(login.status_code, 423)


class RawBodySignatureTests(SecurityBaseTest):
    def test_signature_covers_the_exact_bytes_sent(self):
        # Format « firmware » : espaces et ordre de clés libres. Seuls les octets signés comptent.
        body = encode_payload(make_payload()).replace(b'":', b'": ')
        self.assertEqual(self.post_telemetry(body, signed_headers(body)).status_code, 202)

    def test_any_byte_change_breaks_the_signature(self):
        body = encode_payload(make_payload(balance_kwh=5.0))
        tampered = body.replace(b'"balance_kwh": 5.0', b'"balance_kwh": 500.0')
        self.assertNotEqual(body, tampered)
        self.assertEqual(self.post_telemetry(tampered, signed_headers(body)).status_code, 401)

    def test_meter_with_its_own_key_rejects_the_global_key(self):
        self.meter.hmac_secret = "cle-propre-au-boitier"
        self.meter.save(update_fields=["hmac_secret"])
        body = encode_payload(make_payload())
        self.assertEqual(self.post_telemetry(body, signed_headers(body, IOT_SECRET)).status_code, 401)
        body = encode_payload(make_payload())
        self.assertEqual(self.post_telemetry(body, signed_headers(body, "cle-propre-au-boitier")).status_code, 202)


class LocalTimeSeriesTests(SecurityBaseTest):
    def test_hourly_series_spreads_gap_energy_instead_of_a_spike(self):
        base = datetime(2026, 8, 25, 6, 30, tzinfo=dt_timezone.utc)
        rows = [SimpleNamespace(applied_at=base, energy_kwh=Decimal("10")),
                SimpleNamespace(applied_at=base + timedelta(hours=4), energy_kwh=Decimal("14"))]
        points = hourly_series(rows, start=base - timedelta(hours=1), end=base + timedelta(hours=6))
        self.assertEqual([point["label"] for point in points],
                         ["07:00", "08:00", "09:00", "10:00", "11:00", "12:00", "13:00", "14:00"])  # heure de Goma
        self.assertTrue(points[0]["no_data"])
        self.assertEqual([point["kwh"] for point in points[2:6]], [1.0, 1.0, 1.0, 1.0])
        self.assertTrue(all(point.get("estimated") for point in points[2:6]))
        self.assertTrue(points[6]["no_data"] and points[7]["no_data"])
        self.assertEqual(sum(point["kwh"] for point in points), 4.0)

    def test_hourly_series_uses_goma_local_time(self):
        local = timezone.make_aware(datetime(2026, 11, 26, 7, 30))  # 07:30 à Goma (UTC+2)
        row = Telemetry.objects.create(meter=self.meter, message_id="tz-1", applied_at=local, voltage_v=220,
                                       current_a=1, power_w=200, energy_kwh=1, balance_kwh=5,
                                       relay_status="ON", signal_gsm=50)
        row.refresh_from_db()  # relu depuis la base : datetime en UTC
        self.assertEqual(hourly_series([row])[0]["label"], "07:00")


class ReceiptIdTests(SecurityBaseTest):
    def test_non_numeric_receipt_id_is_404_not_500(self):
        response = self.client.get("/api/receipts/abc/")
        self.assertEqual(response.status_code, 404)


class WebSocketIsolationTests(SecurityBaseTest):
    def test_subscriber_only_receives_signals_for_their_own_meter(self):
        other = Meter.objects.create(meter_id="VSF-000002", sector=self.sector, device_status="ONLINE")
        access, refresh = issue_subscriber_tokens(self.user, self.meter)

        async def run():
            mine = WebsocketCommunicator(application, f"/ws/telemetry/?token={access}")
            self.assertTrue((await mine.connect())[0])
            self.assertTrue((await mine.receive_json_from())["subscribed"])
            # Sans jeton, jeton faux ou refresh token : poignée de main refusée.
            for path in ("/ws/telemetry/", "/ws/telemetry/?token=faux", f"/ws/telemetry/?token={refresh}"):
                stranger = WebsocketCommunicator(application, path)
                self.assertFalse((await stranger.connect())[0], path)

            await sync_to_async_notify(other)
            self.assertTrue(await mine.receive_nothing(timeout=0.2))      # autre compteur : rien
            await sync_to_async_notify(self.meter)
            message = await mine.receive_json_from()
            self.assertEqual(message["meter_id"], "VSF-000001")
            await mine.disconnect()

        async_to_sync(run)()


async def sync_to_async_notify(meter):
    from asgiref.sync import sync_to_async

    await sync_to_async(notify_telemetry_refresh)(meter)


class HeartbeatSweepTests(SecurityBaseTest):
    @patch("energy.services.HEARTBEAT_TIMEOUT", timedelta(seconds=120))  # défaut, quel que soit le .env
    def test_sweep_runs_at_most_once_per_interval_unless_forced(self):
        # Battement de cœur = dernière télémétrie reçue (last_seen_at), pas updated_at.
        Meter.objects.update(last_seen_at=timezone.now())
        Meter.objects.filter(pk=self.meter.pk).update(last_seen_at=timezone.now() - timedelta(minutes=5))
        cache.set("heartbeat-sweep", 1, 15)  # un balayage vient d'avoir lieu
        self.assertEqual(check_heartbeats(), [])
        self.assertEqual(Meter.objects.get(pk=self.meter.pk).device_status, "ONLINE")
        self.assertEqual([meter.pk for meter in check_heartbeats(force=True)], [self.meter.pk])
        self.assertEqual(Meter.objects.get(pk=self.meter.pk).device_status, "OFFLINE")
