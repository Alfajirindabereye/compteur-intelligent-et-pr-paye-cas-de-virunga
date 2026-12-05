"""Conformité du firmware ESP32 (firmware/) avec le serveur.

Les trames de ``firmware/test/natif/trames/`` sont les octets EXACTS produits et signés par le
code C++ du compteur (écrites par ``firmware/test/natif/lancer.py``). Elles sont rejouées ici
telles quelles : si le firmware et Django divergent (format JSON, horodatage, signature), ce
test échoue. On vérifie aussi ``manage.py firmware_config``, qui prépare la configuration du
boîtier.
"""
import re
import tempfile
from datetime import datetime, timezone as dt_timezone
from decimal import Decimal
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from . import keypad_token
from .models import Alert, Meter, Sector, Telemetry
from .services import issue_manual_token, meter_token_key

TRAMES = Path(settings.BASE_DIR).parent / "firmware" / "test" / "natif" / "trames"
CLE_FIRMWARE = "cle-iot-de-test-du-firmware-0123456789"  # kHmacKey de test_protocole.cpp
MIDI = datetime(2026, 12, 5, 12, 0, 0, tzinfo=dt_timezone.utc)  # kNoon


class FirmwareFramesTests(TestCase):
    def setUp(self):
        cache.clear()
        sector = Sector.objects.create(name="Goma — firmware", territory="Goma")
        self.meter = Meter.objects.create(meter_id="VSE-TEST-001", sector=sector, subscriber_code="42424242424242424242",
                                          balance_kwh=Decimal("12"), hmac_secret=CLE_FIRMWARE)

    def post_frame(self, name, path, now, signature=None):
        body = (TRAMES / f"{name}.json").read_bytes()
        signature = signature or (TRAMES / f"{name}.sig").read_text(encoding="ascii").strip()
        with patch("django.utils.timezone.now", return_value=now):
            return self.client.post(path, body, content_type="application/json", HTTP_X_VIRUNGA_SIGNATURE=signature)

    def test_live_reading_signed_by_the_firmware_is_accepted(self):
        reply = self.post_frame("mesure", "/api/iot/telemetry", MIDI.replace(second=2))
        self.assertEqual(reply.status_code, 202, reply.content)
        body = reply.json()
        self.assertEqual(body["keypad_acks"], [42])  # séquence saisie au clavier, accusée
        self.assertIn("server_time", body)
        reading = Telemetry.objects.get(meter=self.meter)
        self.assertEqual(str(reading.message_id), "10111213-1415-4617-9819-1a1b1c1d1e1f")
        self.assertEqual(reading.applied_at, MIDI)
        self.meter.refresh_from_db()
        self.assertEqual(self.meter.balance_kwh, Decimal("12.500"))
        self.assertTrue(Alert.objects.filter(meter=self.meter, kind="BOITIER_OUVERT").exists())
        # Rejeu de la même trame : refusé (anti-rejeu par message_id).
        self.assertEqual(self.post_frame("mesure", "/api/iot/telemetry", MIDI.replace(second=3)).status_code, 409)

    def test_backlog_batch_signed_by_the_firmware_is_accepted(self):
        reply = self.post_frame("lot", "/api/iot/telemetry/batch", MIDI)
        self.assertEqual(reply.status_code, 202, reply.content)
        self.assertEqual((reply.json()["stored"], reply.json()["rejected"]), (3, 0))
        self.assertEqual(Telemetry.objects.filter(meter=self.meter).count(), 3)

    def test_altered_signature_is_refused(self):
        signature = (TRAMES / "mesure.sig").read_text(encoding="ascii").strip()
        forged = ("0" if signature[0] != "0" else "1") + signature[1:]
        self.assertEqual(self.post_frame("mesure", "/api/iot/telemetry", MIDI, signature=forged).status_code, 401)

    def test_firmware_clock_far_off_gets_server_time_to_resync(self):
        reply = self.post_frame("mesure", "/api/iot/telemetry", MIDI.replace(hour=13))
        self.assertEqual(reply.status_code, 400)
        self.assertFalse(reply.json()["accepted"])
        self.assertIn("trop ancien", reply.content.decode())  # texte cherché par vse_protocole.cpp
        self.assertIn("server_time", reply.json())


class FirmwareConfigCommandTests(TestCase):
    def setUp(self):
        sector = Sector.objects.create(name="Goma — mise en service", territory="Goma")
        self.meter = Meter.objects.create(meter_id="VSE-GOM-000101", sector=sector,
                                          subscriber_code="51515151515151515151")
        self.output = Path(tempfile.mkdtemp()) / "config_compteur.h"

    def run_command(self, *extra):
        out = StringIO()
        call_command("firmware_config", "--meter", self.meter.meter_id, "--output", str(self.output), *extra,
                     stdout=out, stderr=StringIO())
        return self.output.read_text(encoding="utf-8"), out.getvalue()

    def test_header_carries_own_key_server_and_keypad_key(self):
        header, out = self.run_command("--server", "https://compteur.exemple.cd", "--apn", "orange.net")
        self.meter.refresh_from_db()
        self.assertGreaterEqual(len(self.meter.hmac_secret), 32)  # clé propre créée
        self.assertIn(f'#define VSE_HMAC_KEY "{self.meter.hmac_secret}"', header)
        self.assertIn('#define VSE_SERVER_HOST "compteur.exemple.cd"', header)
        self.assertIn("#define VSE_SERVER_PORT 443", header)
        self.assertIn("#define VSE_USE_TLS 1", header)
        self.assertIn('#define VSE_APN "orange.net"', header)
        self.assertIn("clé propre créée", out)
        # La clé des codes écrite dans le boîtier décode bien les codes vendus pour CE compteur.
        octets = bytes(int(valeur, 16) for valeur in re.findall(r"0x([0-9a-f]{2})", header))
        self.assertEqual(octets, meter_token_key(self.meter))
        code, issued = issue_manual_token(self.meter, Decimal("5"))
        self.assertEqual(keypad_token.decode(octets, code), (issued["sequence"], Decimal("5.000")))

    def test_existing_key_is_kept_and_plain_http_is_allowed_for_a_lab_server(self):
        self.meter.hmac_secret = "cle-deja-installee-0123456789-0123456789"
        self.meter.save(update_fields=["hmac_secret"])
        header, _ = self.run_command("--server", "http://192.168.1.20:8000")
        self.assertIn('"cle-deja-installee-0123456789-0123456789"', header)
        self.assertIn("#define VSE_SERVER_PORT 8000", header)
        self.assertIn("#define VSE_USE_TLS 0", header)

    def test_bad_input_is_refused(self):
        with self.assertRaises(CommandError):
            self.run_command("--server", "compteur.exemple.cd")  # sans http(s)://
        with self.assertRaises(CommandError):
            self.run_command("--server", "https://compteur.exemple.cd", "--apn", 'internet"\n#define X')
        with self.assertRaises(CommandError):
            call_command("firmware_config", "--meter", "INCONNU", "--server", "https://a.cd",
                         "--output", str(self.output), stdout=StringIO())
