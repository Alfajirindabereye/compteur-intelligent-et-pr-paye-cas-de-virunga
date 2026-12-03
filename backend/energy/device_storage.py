"""Store & forward du compteur (logique « firmware » utilisée par le simulateur).

Un compteur ESP32 + GSM perd régulièrement le réseau. Pour ne perdre aucune mesure :

1. **Écriture avant envoi** : chaque mesure est d'abord écrite en mémoire non volatile
   (``FlashQueue`` : journal sur fichier, l'équivalent de la flash SPIFFS/LittleFS de
   l'ESP32), PUIS envoyée. Une coupure de courant pendant l'envoi ne perd rien.
2. **Pointeur de lecture** : les mesures confirmées par le serveur sont effacées en
   avançant un pointeur (comme un tampon circulaire en flash) ; le fichier est compacté
   de temps en temps, pas à chaque envoi (usure de la flash).
3. **Capacité bornée** : au-delà de ``capacity`` mesures, les plus anciennes sont
   abandonnées et comptées (la mémoire d'un compteur est finie).
4. **Renvoi par lots** au retour du réseau (``/api/iot/telemetry/batch``, 200 au plus
   par requête), dans l'ordre chronologique, avec l'horodatage d'origine de la mesure.
5. **Reprise sur erreur** : réseau coupé, délai dépassé ou 5xx → la mesure reste en
   mémoire et l'essai suivant attend de plus en plus longtemps (backoff exponentiel
   plafonné, avec gigue). 401/404 (clé ou compteur mal configurés) → rien n'est
   effacé non plus : ce sont des erreurs de configuration, pas des mesures fausses.
6. **État persistant** (``DeviceState`` : l'équivalent de l'EEPROM) : solde local,
   énergie cumulée, relais et crédits déjà intégrés survivent à un redémarrage, ce qui
   évite d'appliquer deux fois une recharge.
"""
import json
import os
import random
from collections import deque
from datetime import datetime, timedelta
from itertools import islice
from pathlib import Path

BATCH_SIZE = 200            # = BATCH_MAX_RECORDS côté serveur
LIVE_WINDOW = timedelta(minutes=8)   # au-delà, une mesure passe par le lot (serveur : 10 min en direct)
BACKOFF_MAX_SECONDS = 300.0


def _atomic_write(path: Path, text: str) -> None:
    """Écrit un fichier sans jamais laisser une version à moitié écrite (coupure de courant)."""
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


class FlashQueue:
    """File de mesures persistante, bornée, effacée par pointeur de lecture."""

    def __init__(self, path: Path, capacity: int = 17_280):
        self.path = Path(path)
        self.ptr_path = self.path.with_name(self.path.name + ".ptr")
        self.capacity = max(1, capacity)
        self.items: deque[dict] = deque()
        self.head = 0          # lignes du fichier déjà confirmées / abandonnées
        self.dropped = 0       # mesures perdues faute de place depuis le démarrage
        self.corrupted = 0     # lignes illisibles trouvées au démarrage (écriture interrompue)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._load()

    def __len__(self) -> int:
        return len(self.items)

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            skip = int(self.ptr_path.read_text(encoding="utf-8").strip() or 0)
        except (OSError, ValueError):
            skip = 0
        with open(self.path, encoding="utf-8", errors="replace") as handle:
            for number, line in enumerate(handle):
                if number < skip or not line.strip():
                    continue
                try:
                    self.items.append(json.loads(line))
                except ValueError:
                    self.corrupted += 1  # dernière ligne tronquée par une coupure de courant
        while len(self.items) > self.capacity:
            self.items.popleft()
            self.dropped += 1
        self._compact()  # repart d'un fichier propre (supprime une éventuelle ligne tronquée)

    def _save_ptr(self) -> None:
        _atomic_write(self.ptr_path, str(self.head))

    def _compact(self) -> None:
        _atomic_write(self.path, "".join(json.dumps(item, separators=(",", ":")) + "\n" for item in self.items))
        self.head = 0
        self._save_ptr()

    def append(self, record: dict) -> None:
        with open(self.path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, separators=(",", ":")) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        self.items.append(record)
        if len(self.items) > self.capacity:
            self.items.popleft()
            self.dropped += 1
            self.head += 1
            self._save_ptr()

    def peek(self, count: int) -> list[dict]:
        return list(islice(self.items, 0, count))

    def drop(self, count: int) -> None:
        count = min(count, len(self.items))
        for _ in range(count):
            self.items.popleft()
        self.head += count
        if not self.items or self.head >= max(1000, len(self.items)):
            self._compact()
        else:
            self._save_ptr()


class DeviceState:
    """État local du compteur gardé en mémoire non volatile (EEPROM)."""

    FIELDS = ("energy_kwh", "balance_kwh", "relay_status", "applied_credits")

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def load(self) -> dict | None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not all(field in data for field in self.FIELDS):
            return None
        data["applied_credits"] = set(data["applied_credits"])
        return data

    def save(self, state: dict) -> None:
        data = {field: state[field] for field in self.FIELDS}
        data["applied_credits"] = sorted(data["applied_credits"])
        _atomic_write(self.path, json.dumps(data))


class TransportError(Exception):
    """Échec d'envoi. ``retry`` : garder les mesures et réessayer plus tard."""

    def __init__(self, message: str, status: int | None = None, retry: bool = True):
        super().__init__(message)
        self.status = status
        self.retry = retry


def classify_http_error(status: int) -> bool:
    """Vrai si l'erreur HTTP justifie de garder les mesures pour un nouvel essai."""
    # 5xx, 408 (délai), 429 (débit) : passagers. 401/403/404 : configuration (clé, compteur
    # inconnu) — on garde aussi les mesures, elles seront acceptées une fois corrigé.
    return status >= 500 or status in (401, 403, 404, 408, 429)


def backoff_delay(failures: int, base: float) -> float:
    """Délai avant l'essai suivant : base × 2^(échecs-1), plafonné, avec gigue ±20 %."""
    if failures <= 0:
        return 0.0
    delay = min(base * (2 ** (failures - 1)), BACKOFF_MAX_SECONDS)
    return delay * random.uniform(0.8, 1.2)


def _is_live(record: dict, now: datetime) -> bool:
    try:
        stamp = datetime.fromisoformat(record["device_timestamp"])
    except (KeyError, ValueError):
        return False
    return now - stamp <= LIVE_WINDOW


class Forwarder:
    """Vide la file vers le serveur ; ``send(path, record_or_batch)`` rend (statut, corps JSON).

    ``send`` lève ``TransportError`` en cas d'échec. Rend la liste des réponses reçues
    (à appliquer au compteur : crédits, ordre de relais), ou ``None`` si l'envoi a échoué.
    """

    def __init__(self, queue: FlashQueue, send, meter_id: str, base_delay: float = 5.0, log=None):
        self.queue = queue
        self.send = send
        self.meter_id = meter_id
        self.base_delay = base_delay
        self.failures = 0
        self.next_attempt = 0.0
        self.log = log or (lambda message: None)

    def ready(self, now_monotonic: float) -> bool:
        return now_monotonic >= self.next_attempt

    def flush(self, now_monotonic: float, now: datetime) -> list[dict] | None:
        replies: list[dict] = []
        backlog_before = len(self.queue)
        while self.queue:
            if len(self.queue) == 1 and _is_live(self.queue.peek(1)[0], now):
                record = self.queue.peek(1)[0]
                try:
                    status, body = self.send("single", record)
                except TransportError as exc:
                    if exc.status in (400, 409):
                        # 409 : déjà reçue (réponse perdue) ; 400 : mesure invalide, inutile de renvoyer.
                        self.log(f"Mesure {record.get('message_id')} écartée par le serveur (HTTP {exc.status}).")
                        self.queue.drop(1)
                        continue
                    return self._failed(exc, now_monotonic)
                self.queue.drop(1)
                replies.append(body)
                continue
            chunk = self.queue.peek(BATCH_SIZE)
            try:
                status, body = self.send("batch", {"meter_id": self.meter_id, "records": chunk})
            except TransportError as exc:
                if exc.status == 400:
                    self.log(f"Lot de {len(chunk)} mesure(s) refusé comme mal formé : écarté.")
                    self.queue.drop(len(chunk))
                    continue
                return self._failed(exc, now_monotonic)
            self.queue.drop(len(chunk))
            for result in body.get("results") or []:
                if result.get("status") == "rejected":
                    self.log(f"Mesure en attente rejetée : {result.get('errors')}")
            replies.append(body)
        if backlog_before > 1:
            self.log(f"Réseau rétabli : {backlog_before} mesure(s) en attente transmises.")
        self.failures = 0
        self.next_attempt = 0.0
        return replies

    def _failed(self, exc: TransportError, now_monotonic: float):
        self.failures += 1
        delay = backoff_delay(self.failures, self.base_delay)
        self.next_attempt = now_monotonic + delay
        self.log(f"Envoi impossible ({exc}) : {len(self.queue)} mesure(s) gardée(s) en mémoire, "
                 f"nouvel essai dans {delay:.0f} s (échec n° {self.failures}).")
        return None
