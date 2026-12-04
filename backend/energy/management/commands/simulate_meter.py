"""Simulateur logiciel de compteur Virunga Smart Energy.

SIMULATEUR — données de démonstration identifiables (le compteur créé est
marqué ``is_demo=True`` et l'interface affiche le mode DEMO).

Ce simulateur utilise le PIPELINE RÉEL : il envoie une télémétrie conforme au
contrat du prompt via HTTPS POST signé (HMAC-SHA256) vers ``/api/iot/telemetry``
toutes les 5 secondes, exactement comme le ferait un compteur ESP32 + GSM.
"""
import json
import math
import os
import random
import time
import urllib.error
import urllib.request
import uuid
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from energy.device_storage import DeviceState, FlashQueue, Forwarder, TransportError, classify_http_error
from energy.models import Meter, Recharge, Sector
from energy.services import meter_secret, sign_body

FIRMWARE_VERSION = "1.0.0"


def seed_demo_history(meter: Meter, hours: int = 168) -> int:
    """Pré-remplit un historique de consommation DEMO (7 jours par défaut).

    Données produites par le simulateur officiel, identifiables via
    ``meter.is_demo`` (l'interface affiche le mode DEMO). Le flux temps réel,
    lui, passe par le pipeline réel (HTTPS POST signé). Le profil de charge
    varie jour/nuit et marque un pic en fin de semaine (vendredi soir et
    week-end), ce qui alimente les camemberts journalier et hebdomadaire.
    """
    from decimal import Decimal
    from energy.models import Telemetry

    now = timezone.now()
    if meter.telemetry.filter(applied_at__gte=now - timedelta(hours=2)).exists():
        return 0  # historique récent déjà présent : ne pas dupliquer

    # Première passe : calculer la consommation simulée heure par heure.
    deltas = []
    for index in range(hours):
        applied_at = now - timedelta(hours=hours - index)
        hour = applied_at.hour
        # Profil de charge réaliste : creux la nuit, pointe le soir.
        cycle = math.sin((hour - 6) / 24 * 2 * math.pi)
        # Fin de semaine plus chargée (vendredi soir et week-end).
        weekend_boost = 1.22 if applied_at.weekday() >= 4 and hour >= 16 else 1.0
        power = max(60.0, 480.0 * (0.55 + 0.45 * cycle) * weekend_boost + random.uniform(-25, 25))
        deltas.append(power / 1000.0)  # 1 heure en kWh

    # L'historique rejoué doit RATTRAPER l'état réel du compteur : l'énergie
    # cumulée démarre 7 jours en arrière et finit à la valeur actuelle, et la
    # balance démarre d'autant plus haut pour finir à la valeur actuelle.
    # Sans cela, le jour courant mélange deux séries (seed + temps réel) et le
    # camembert hebdomadaire afficherait une valeur aberrante.
    total_energy = sum(deltas)
    energy_cumulated = max(float(meter.energy_kwh) - total_energy, 0.0)
    balance = float(meter.balance_kwh) + total_energy

    rows = []
    for index in range(hours):
        applied_at = now - timedelta(hours=hours - index)
        energy_delta = deltas[index]
        energy_cumulated += energy_delta
        balance = max(balance - energy_delta, 0.0)
        voltage = round(220.4 + random.uniform(-3.5, 3.5), 2)
        current = round((energy_delta * 1000.0) / max(voltage, 1), 3)
        rows.append(Telemetry(
            meter=meter,
            message_id=str(uuid.uuid4()),
            applied_at=applied_at,
            voltage_v=Decimal(str(voltage)),
            current_a=Decimal(str(current)),
            power_w=Decimal(str(round(energy_delta * 1000.0, 1))),
            energy_kwh=Decimal(str(round(energy_cumulated, 4))),
            balance_kwh=Decimal(str(round(balance, 3))),
            relay_status="ON" if balance > 0 else "OFF",
            signal_gsm=random.randint(55, 90),
        ))
    Telemetry.objects.bulk_create(rows)

    # Le temps réel reprend exactement là où l'historique se termine.
    meter.energy_kwh = Decimal(str(round(energy_cumulated, 3)))
    meter.balance_kwh = Decimal(str(round(balance, 3)))
    meter.save(update_fields=["energy_kwh", "balance_kwh"])
    return len(rows)


def build_payload(meter_id: str, state: dict, now=None) -> dict:
    """Construit un payload conforme au contrat de télémétrie (``now`` : horloge du compteur)."""
    payload = {
        "message_id": str(uuid.uuid4()),
        "meter_id": meter_id,
        "device_timestamp": (now or timezone.now()).isoformat(),
        "voltage": round(state["voltage"], 2),
        "current": round(state["current"], 3),
        "power": round(state["power"], 1),
        "energy_consumed": round(state["energy_kwh"], 4),
        "balance_kwh": round(state["balance_kwh"], 3),
        "relay_status": state["relay_status"],
        "signal_strength": state["signal_strength"],
        "device_status": "ONLINE",
        "firmware_version": FIRMWARE_VERSION,
    }
    # Accusé de réception des crédits déjà intégrés au solde local.
    if state.get("applied_credits"):
        payload["credit_acks"] = sorted(state["applied_credits"])
    # Accusé de réception des commandes de relais exécutées (identifiants reçus du serveur).
    if state.get("executed_commands"):
        payload["command_acks"] = list(state["executed_commands"])
    return payload



class Command(BaseCommand):
    help = "Simulateur de compteur : envoie une télémétrie signée toutes les 5 secondes via le pipeline réel."

    def add_arguments(self, parser):
        parser.add_argument("--meter", default="VSE-000001", help="Identifiant du compteur simulé.")
        parser.add_argument("--interval", type=float, default=5.0, help="Intervalle entre deux envois (secondes).")
        parser.add_argument("--count", type=int, default=0, help="Nombre de mesures (0 = illimité).")
        parser.add_argument("--base-url", default=os.getenv("VSE_BASE_URL", "http://127.0.0.1:8000"), help="URL du backend Django.")
        parser.add_argument("--initial-balance", type=float, default=18.42, help="Solde initial du compteur simulé (kWh).")
        parser.add_argument("--no-seed-history", action="store_true", help="Ne pas pré-remplir l'historique de démonstration (7 jours).")
        parser.add_argument("--storage-dir", default=str(settings.BASE_DIR / "var" / "meters"),
                            help="Mémoire non volatile simulée (file de mesures + état local du compteur).")
        parser.add_argument("--buffer-capacity", type=int, default=17_280,
                            help="Mesures gardées au plus pendant une coupure (17 280 = 24 h à 5 s).")
        parser.add_argument("--outage-start", type=float, default=0.0,
                            help="Démonstration : coupure réseau simulée N secondes après le démarrage (0 = aucune).")
        parser.add_argument("--outage-duration", type=float, default=60.0, help="Durée de la coupure simulée (secondes).")
        parser.add_argument("--clock-skew", type=float, default=0.0,
                            help="Démonstration : horloge du compteur décalée de N secondes (ex. -1800). Elle se recale "
                                 "sur l'heure du serveur dès la première réponse.")

    def handle(self, *args, **options):
        meter_id = options["meter"]
        interval = options["interval"]
        count = options["count"]
        base_url = options["base_url"].rstrip("/")
        endpoint = f"{base_url}/api/iot/telemetry"
        initial_balance = options["initial_balance"]

        # Le compteur simulé est créé (ou réactivé) avec is_demo=True, identifiable.
        sector, _ = Sector.objects.get_or_create(name="Goma — Démonstration", defaults={"territory": "Goma"})
        existing = Meter.objects.filter(pk=meter_id).first()
        meter, created = Meter.objects.update_or_create(
            meter_id=meter_id,
            # device_status n'est pas forcé ici : c'est la première télémétrie acceptée qui
            # remet le compteur en ligne (battement de cœur réel).
            defaults={
                "sector": sector,
                "is_demo": True,
                "firmware_version": FIRMWARE_VERSION,
                "subscriber_first_name": "Ndabereye",
                "subscriber_last_name": "ALFAJIRI",
                "balance_kwh": float(existing.balance_kwh) if existing and existing.balance_kwh > 0 else initial_balance,
            },
        )
        if not meter_secret(meter):
            self.stderr.write(self.style.ERROR("Aucune clé HMAC (ni clé propre du compteur, ni VIRUNGA_IOT_HMAC_SECRET) : "
                                               "le backend rejettera les payloads."))
            return
        self.stdout.write(self.style.SUCCESS(f"[SIMULATEUR DEMO] Compteur {meter_id} {'créé' if created else 'existant'} (is_demo=True) — envoi vers {endpoint} toutes les {interval}s"))

        if not options["no_seed_history"]:
            seeded = seed_demo_history(meter)
            if seeded:
                self.stdout.write(self.style.SUCCESS(f"[SIMULATEUR DEMO] Historique de démonstration généré : {seeded} points horaires (7 jours) pour le graphique et les camemberts."))
            else:
                self.stdout.write(self.style.WARNING("[SIMULATEUR DEMO] Historique déjà présent (2 h récentes) : aucune duplication."))

        # Mémoire non volatile du compteur : file de mesures (flash) et état local (EEPROM).
        storage = Path(options["storage_dir"])
        safe_id = "".join(char if char.isalnum() or char in "-_" else "_" for char in meter_id)
        queue = FlashQueue(storage / f"{safe_id}.queue.jsonl", capacity=options["buffer_capacity"])
        eeprom = DeviceState(storage / f"{safe_id}.state.json")
        if len(queue) or queue.corrupted:
            self.stdout.write(self.style.WARNING(
                f"[FLASH] {len(queue)} mesure(s) non transmise(s) retrouvée(s) après redémarrage"
                + (f", {queue.corrupted} ligne(s) tronquée(s) écartée(s)" if queue.corrupted else "") + "."))

        saved = eeprom.load()
        if saved:
            # Le compteur est l'autorité de son solde local : il repart de son EEPROM,
            # pas du serveur (qui ignore ce qui a été consommé pendant la coupure).
            state = {**saved, "relay_status": bool(saved["relay_status"])}
            self.stdout.write(self.style.SUCCESS(f"[EEPROM] État local rechargé : solde {state['balance_kwh']:.3f} kWh."))
        else:
            # Premier démarrage : état connu du backend. Les recharges pas encore transmises
            # sont exclues du solde local : elles arriveront dans `credits` (sinon comptées deux fois).
            meter.refresh_from_db()
            undelivered = sum(
                float(recharge.energy_kwh)
                for recharge in meter.recharges.filter(status=Recharge.STATUS_APPLIED, delivered_at__isnull=True)
            )
            state = {
                "energy_kwh": float(meter.energy_kwh),
                "balance_kwh": max(float(meter.balance_kwh) - undelivered, 0.0),
                "relay_status": meter.relay_status == "ON",
                # Crédits intégrés au solde local et pas encore confirmés par le backend.
                "applied_credits": set(),
            }
        state.setdefault("clock_offset", 0.0)
        state.setdefault("executed_commands", [])
        state.update({"voltage": 220.4, "current": 2.31, "power": 508.2, "signal_strength": 76})
        eeprom.save(state)
        skew = timedelta(seconds=options["clock_skew"])

        def device_now():
            # Horloge du boîtier : heure réelle + dérive simulée + correction apprise du serveur.
            return timezone.now() + skew + timedelta(seconds=state["clock_offset"])

        def on_server_time(server_time) -> float:
            delta = (server_time - device_now()).total_seconds()
            if abs(delta) < 2:  # écart négligeable (temps de transmission)
                return 0.0
            state["clock_offset"] += delta
            self.stderr.write(self.style.WARNING(f"[HORLOGE] Recalée sur le serveur : {delta:+.0f} s."))
            return delta

        started = time.monotonic()
        outage_start, outage_end = options["outage_start"], options["outage_start"] + options["outage_duration"]

        def network_down() -> bool:
            elapsed = time.monotonic() - started
            return bool(options["outage_start"]) and outage_start <= elapsed < outage_end

        def send(kind: str, body: dict):
            if network_down():
                raise TransportError("réseau GSM indisponible (coupure simulée)")
            # Comme le firmware : on signe exactement les octets envoyés.
            raw = json.dumps(body).encode("utf-8")
            url = endpoint if kind == "single" else f"{endpoint}/batch"
            request = urllib.request.Request(
                url, data=raw, method="POST",
                headers={"Content-Type": "application/json", "X-Virunga-Signature": sign_body(raw, meter_secret(meter))},
            )
            try:
                with urllib.request.urlopen(request, timeout=10) as response:
                    return response.status, json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                text = exc.read().decode("utf-8", "replace")
                try:
                    body = json.loads(text)
                except ValueError:
                    body = {}
                raise TransportError(f"HTTP {exc.code} {text[:200]}", status=exc.code, retry=classify_http_error(exc.code),
                                     body=body if isinstance(body, dict) else {}) from exc
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError, ValueError) as exc:
                raise TransportError(str(getattr(exc, "reason", exc))) from exc

        forwarder = Forwarder(queue, send, meter_id, base_delay=interval,
                              log=lambda message: self.stderr.write(self.style.WARNING(f"[BUFFER] {message}")),
                              on_server_time=on_server_time)

        def apply_reply(body: dict) -> str:
            # Le compteur applique ce que le backend lui renvoie : crédit des recharges et ordre
            # de relais. Un crédit est appliqué une seule fois (par identifiant), puis accusé dans
            # la télémétrie suivante ; le backend le renvoie tant qu'il n'a pas reçu l'accusé.
            line = ""
            listed = set()
            for credit in body.get("credits") or []:
                listed.add(credit["id"])
                if credit["id"] not in state["applied_credits"]:
                    state["applied_credits"].add(credit["id"])
                    state["balance_kwh"] += float(credit["energy_kwh"])
                    line += f" credit=+{credit['energy_kwh']} kWh (recharge {credit['id']})"
            state["applied_credits"] &= listed  # les autres sont confirmés
            command = body.get("relay_command")
            if command:
                state["relay_status"] = command.get("desired_state") == "ON"
                command_id = str(command.get("command_id") or "")
                # Commande de l'abonné exécutée : accusée par son identifiant dans les mesures suivantes
                # (les 5 dernières suffisent : le serveur ignore un accusé déjà traité).
                if command_id and not command_id.startswith("auto-") and command_id not in state["executed_commands"]:
                    state["executed_commands"] = (state["executed_commands"] + [command_id])[-5:]
                line += f" relay_command={command}"
            return line

        measured = 0
        was_down = False
        try:
            while count == 0 or measured < count:
                measured += 1
                # Variation réaliste de la charge (profil sinusoïdal + bruit)
                t = time.time()
                power = 350 + 280 * (0.5 + 0.5 * math.sin(t / 30.0)) + random.uniform(-25, 25)
                voltage = 220.4 + random.uniform(-4, 4)
                # Relais ouvert : la tension reste présente en amont, mais aucune charge n'est alimentée.
                if not state["relay_status"]:
                    power = 0.0
                current = power / max(voltage, 1)
                state["power"] = max(power, 0)
                state["voltage"] = max(voltage, 0)
                state["current"] = max(current, 0)
                # W -> kWh : diviser par 1000 (sinon la consommation explose)
                consumed = state["power"] * (interval / 3600.0) / 1000.0
                state["energy_kwh"] += consumed
                # Consommation débitée du solde ; coupure locale immédiate si épuisé, même hors
                # réseau. Le rétablissement, lui, vient du backend (relay_command) après une recharge.
                state["balance_kwh"] = max(state["balance_kwh"] - consumed, 0)
                if state["balance_kwh"] <= 0:
                    state["relay_status"] = False
                state["signal_strength"] = max(20, min(95, state["signal_strength"] + random.randint(-3, 3)))

                # Écriture en mémoire non volatile AVANT l'envoi : rien n'est perdu si le
                # réseau ou l'alimentation tombe pendant la transmission.
                queue.append(build_payload(meter_id, state, device_now()))
                if network_down() and not was_down:
                    self.stderr.write(self.style.WARNING("[DEMO] Coupure réseau simulée : les mesures sont stockées en flash."))
                was_down = network_down()

                if forwarder.ready(time.monotonic()):
                    replies = forwarder.flush(time.monotonic(), device_now())
                    if replies is not None:
                        line = "".join(apply_reply(body) for body in replies)
                        last = replies[-1] if replies else {}
                        summary = (f"lot stored={last.get('stored')} duplicate={last.get('duplicate')}"
                                   if "stored" in last else f"accepted={last.get('accepted')}")
                        self.stdout.write(self.style.SUCCESS(f"[{measured}] {summary}{line}"))
                else:
                    self.stderr.write(self.style.WARNING(
                        f"[{measured}] Hors ligne : {len(queue)} mesure(s) en flash, {queue.dropped} perdue(s) faute de place."))
                eeprom.save(state)
                time.sleep(interval)
        except KeyboardInterrupt:
            self.stdout.write(self.style.WARNING(f"\nSimulateur arrêté ({len(queue)} mesure(s) gardée(s) en flash)."))
        finally:
            eeprom.save(state)
