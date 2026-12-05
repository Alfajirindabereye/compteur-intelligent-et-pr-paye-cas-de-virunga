"""Communication réelle appareil ↔ serveur, par HTTP (tests d'intégration).

Le simulateur de compteur (``manage.py simulate_meter``, même logique que le firmware ESP32 +
GSM : octets signés HMAC, mémoire flash, accusés) est lancé contre un VRAI serveur HTTP de
test (``LiveServerTestCase``) : rien n'est simulé côté réseau ni côté vues. On vérifie que :

- les mesures signées sont acceptées et stockées, le compteur passe en ligne ;
- une recharge faite côté serveur arrive au compteur, est créditée une seule fois et accusée ;
- l'ordre de relais de l'abonné est exécuté par le compteur puis accusé par son identifiant ;
- un compteur qui signe avec une mauvaise clé est refusé et ne perd pas ses mesures ;
- une alerte de perte de communication est close dès que le compteur parle à nouveau.
"""
import json
import tempfile
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command
from django.test import LiveServerTestCase
from django.utils import timezone

from .models import Alert, Meter, Recharge, RelayCommand, Sector, Telemetry
from .relay_commands import create_command as create_relay_command

KEY = "cle-commune-des-compteurs-http-0123456789abcdef"
METER = "VSF-HTTP-001"


class DeviceOverHttpTests(LiveServerTestCase):
    # Adresse IPv4 explicite : sous Windows, « localhost » tente d'abord IPv6 (≈ 2 s par requête).
    host = "127.0.0.1"

    def setUp(self):
        env = patch.dict("os.environ", {"VIRUNGA_IOT_HMAC_SECRET": KEY})
        env.start()
        self.addCleanup(env.stop)
        storage = tempfile.TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        self.storage = Path(storage.name)
        sector = Sector.objects.create(name="Goma — HTTP", territory="Goma")
        self.meter = Meter.objects.create(meter_id=METER, sector=sector, balance_kwh=10, relay_status="ON",
                                          device_status="OFFLINE")

    def run_device(self, count=3):
        """Fait tourner le compteur simulé : ``count`` mesures envoyées par HTTP au serveur de test."""
        out, err = StringIO(), StringIO()
        call_command("simulate_meter", meter=METER, count=count, interval=0.05, base_url=self.live_server_url,
                     storage_dir=str(self.storage), no_seed_history=True, stdout=out, stderr=err)
        return out.getvalue(), err.getvalue()

    def device_state(self):
        return json.loads((self.storage / f"{METER}.state.json").read_text(encoding="utf-8"))

    def test_signed_readings_are_accepted_and_the_meter_comes_online(self):
        out, _ = self.run_device(count=3)
        self.assertEqual(out.count("accepted=True"), 3, out)
        self.assertEqual(Telemetry.objects.filter(meter_id=METER).count(), 3)
        self.meter.refresh_from_db()
        self.assertEqual(self.meter.device_status, "ONLINE")
        self.assertIsNotNone(self.meter.last_seen_at)

    def test_server_recharge_reaches_the_device_once_and_is_acknowledged(self):
        recharge = Recharge.objects.create(meter=self.meter, source="SAISIE_MANUELLE", energy_kwh=5,
                                           status=Recharge.STATUS_APPLIED, applied_at=timezone.now())
        Meter.objects.filter(pk=METER).update(balance_kwh=15)  # recharge appliquée côté serveur : 10 + 5
        out, _ = self.run_device(count=4)
        # Crédité UNE fois (livraison « au moins une fois » + idempotence côté compteur)…
        self.assertEqual(out.count(f"(recharge {recharge.id})"), 1, out)
        # …puis accusé : le serveur ne le propose plus.
        recharge.refresh_from_db()
        self.assertIsNotNone(recharge.delivered_at)
        # Le compteur arrive au même solde que le serveur, sans double crédit (pas 20 kWh).
        self.assertAlmostEqual(self.device_state()["balance_kwh"], 15, delta=0.01)

    def test_subscriber_relay_order_is_executed_and_acknowledged(self):
        command, _ = create_relay_command(self.meter, "OFF", "abonne")
        self.run_device(count=4)
        command.refresh_from_db()
        self.assertEqual(command.status, RelayCommand.APPLIED)
        self.meter.refresh_from_db()
        self.assertEqual(self.meter.relay_status, "OFF")
        self.assertFalse(self.device_state()["relay_status"])
        # Le compteur a reçu l'identifiant unique et l'a rappelé dans son accusé.
        self.assertIn(str(command.uuid), self.device_state()["executed_commands"])
        self.assertEqual([(event.status, event.detail) for event in command.events.all()][1:],
                         [("SENT", "Transmise au compteur."), ("APPLIED", "Exécution accusée par le compteur.")])

    def test_wrong_key_is_refused_and_readings_stay_in_flash(self):
        Meter.objects.filter(pk=METER).update(hmac_secret="cle-propre-du-compteur-0123456789abcdef-xyz")
        with patch("energy.management.commands.simulate_meter.meter_secret", return_value="mauvaise-cle-" * 4):
            out, err = self.run_device(count=2)
        self.assertEqual(Telemetry.objects.filter(meter_id=METER).count(), 0)
        self.assertNotIn("accepted=True", out)
        self.assertIn("401", err)
        queue = (self.storage / f"{METER}.queue.jsonl").read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(queue), 2)  # rien de perdu : renvoyé quand la clé sera corrigée

    def test_contact_closes_the_communication_loss_alert(self):
        Alert.objects.create(meter=self.meter, kind="PERTE_COMMUNICATION", severity="CRITICAL", message="perte")
        self.run_device(count=2)
        self.assertFalse(Alert.objects.filter(meter=self.meter, kind="PERTE_COMMUNICATION",
                                              acknowledged_at__isnull=True).exists())
        self.assertTrue(Alert.objects.filter(meter=self.meter, kind="COMMUNICATION_RETABLIE").exists())
