"""Cœur métier Virunga Smart Energy.

Signatures HMAC, tokens de recharge, règle de relais, détection d'anomalies,
reçus PDF, assistant contextuel et notifications temps réel.

Toutes les valeurs simulées sont produites par le simulateur (commande
``simulate_meter``) et marquées ``is_demo`` sur le compteur correspondant.
"""
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from decimal import ROUND_DOWN, Decimal

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.db.models import Max, Min, Q
from django.utils import timezone

from . import keypad_token
from .models import Alert, EnergyPlan, ManualToken, Meter, Recharge, RelayCommand

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Bornes physiques et seuils (contrat du prompt d'ingénierie)
# ---------------------------------------------------------------------------
VOLTAGE_MIN, VOLTAGE_MAX = 0.0, 300.0
CURRENT_MAX = 100.0
POWER_MAX = 30000.0
ENERGY_MAX = 1_000_000.0
OVERVOLTAGE_V = 253.0
UNDERVOLTAGE_V = 207.0
SURCONSOMMATION_W = 5000.0
LOW_BALANCE_KWH = Decimal("5")
# Compteur déclaré hors ligne après ce silence (défaut 2 min pour un envoi toutes les 5 s ;
# à adapter à l'intervalle réel du firmware : au moins 3 intervalles d'envoi).
HEARTBEAT_TIMEOUT = timedelta(seconds=int(os.getenv("VIRUNGA_HEARTBEAT_TIMEOUT_SECONDS", "120")))
# Commandes de relais (délais d'échec et d'expiration, idempotence, historique) :
# energy/relay_commands.py. Noms repris ici pour les modules qui les importaient d'ici.
from .relay_commands import COMMAND_MAX_DELIVERIES, COMMAND_TIMEOUT, COMMAND_TTL, mark_sent, settle  # noqa: E402,F401
STALE_WINDOW = timedelta(minutes=10)
FUTURE_WINDOW = timedelta(minutes=5)
ALERT_DEDUP_WINDOW = timedelta(minutes=15)
# Alertes dégressives : part du crédit restant par rapport au niveau atteint après la
# dernière recharge. Chaque seuil ne déclenche qu'une alerte par cycle de recharge.
CREDIT_THRESHOLDS = (15, 10, 5, 3, 1)
CREDIT_REFERENCE_FALLBACK_WINDOW = timedelta(days=30)
from .tariff import CDF_PER_KWH, CDF_PER_USD, USD_PER_KWH  # noqa: E402,F401  (tarif : energy/tariff.py)


# ---------------------------------------------------------------------------
# Signature HMAC du canal compteur -> backend
# ---------------------------------------------------------------------------
def canonical_json(data) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")


def iot_secret() -> str:
    return os.getenv("VIRUNGA_IOT_HMAC_SECRET", "")


def meter_secret(meter: Meter | None) -> str:
    """Clé HMAC du boîtier : la sienne si elle est provisionnée, sinon la clé globale."""
    return (meter.hmac_secret if meter is not None and meter.hmac_secret else "") or iot_secret()


def sign_body(body: bytes, secret: str | None = None) -> str:
    """Signature HMAC-SHA256 (hex) des OCTETS exacts envoyés par le compteur."""
    return hmac.new((secret if secret is not None else iot_secret()).encode(), body, hashlib.sha256).hexdigest()


def verify_signature(body: bytes, provided: str, secret: str | None = None) -> bool:
    """Vérifie la signature sur le corps BRUT reçu, jamais sur un JSON re-sérialisé.

    Re-sérialiser côté serveur (ordre des clés, format des flottants) ferait
    échouer les signatures d'un vrai ESP32 (ArduinoJson) : seul l'octet reçu fait foi.
    """
    secret = secret if secret is not None else iot_secret()
    if not secret or not provided:
        return False
    return hmac.compare_digest(sign_body(body, secret), str(provided))


# ---------------------------------------------------------------------------
# Token de recharge hors ligne (scénario B du prompt)
# ---------------------------------------------------------------------------
def _token_secret() -> str:
    """Clé des tokens de recharge : connue du SERVEUR SEUL.

    Jamais la clé IoT : celle-ci est copiée dans chaque compteur (firmware) ; un boîtier
    démonté aurait permis de fabriquer des tokens valides (recharges gratuites). Sans
    VIRUNGA_TOKEN_SECRET, une clé propre à cet usage est dérivée de DJANGO_SECRET_KEY.
    """
    configured = os.getenv("VIRUNGA_TOKEN_SECRET", "")
    if configured:
        return configured
    return hmac.new(settings.SECRET_KEY.encode(), b"virunga-manual-token-v1", hashlib.sha256).hexdigest()


def meter_token_key(meter: Meter) -> bytes:
    """Clé des codes de recharge propre à CE compteur (installée dans son firmware)."""
    return keypad_token.meter_key(_token_secret(), meter.meter_id)


def issue_manual_token(meter: Meter, energy_kwh, recharge: Recharge | None = None) -> tuple[str, dict]:
    """Émet un code de recharge de 20 chiffres, à saisir au clavier du compteur.

    Le code porte la séquence et l'énergie, authentifiées et chiffrées avec la clé du
    compteur (``keypad_token``) : le compteur le vérifie seul, sans réseau.
    Le compteur est verrouillé le temps de choisir la séquence : deux ventes simultanées
    pour le même compteur reçoivent des numéros distincts (sinon la seconde échouait sur
    la contrainte d'unicité compteur + séquence).
    """
    energy_kwh = Decimal(str(energy_kwh)).quantize(Decimal("0.001"), rounding=ROUND_DOWN)
    with transaction.atomic():
        Meter.objects.select_for_update().filter(pk=meter.pk).first()
        last = meter.manual_tokens.order_by("-sequence").first()
        sequence = (last.sequence + 1) if last else 1
        issued_at = timezone.now()
        payload = {
            "meter_id": meter.meter_id,
            "energy_kwh": float(energy_kwh),
            "sequence": sequence,
            "issued_at": issued_at.isoformat(),
        }
        token = keypad_token.encode(meter_token_key(meter), sequence, energy_kwh)
        ManualToken.objects.create(meter=meter, token=token, sequence=sequence, energy_kwh=energy_kwh, issued_at=issued_at,
                                   recharge=recharge)
    return token, payload


def parse_manual_token(token: str, meter: Meter | None = None) -> tuple[dict | None, str | None]:
    """Vérifie un code saisi au clavier : (contenu, None) s'il est valide, sinon (None, motif).

    Code de 20 chiffres : vérifié avec la clé du compteur ``meter`` (comme le ferait le
    compteur lui-même). L'ancien format ``VSE.<contenu>.<signature>`` reste accepté pour les
    tokens déjà vendus avant la version 1.1.0.
    """
    text = str(token).strip()
    if keypad_token.looks_like_keypad_code(text):
        if meter is None:
            return None, "Compteur inconnu pour ce code."
        try:
            sequence, energy_kwh = keypad_token.decode(meter_token_key(meter), text)
        except keypad_token.KeypadTokenError as error:
            return None, str(error)
        return {"meter_id": meter.meter_id, "sequence": sequence, "energy_kwh": float(energy_kwh)}, None
    parts = text.split(".")
    if len(parts) != 3 or parts[0] != "VSE":
        return None, "Code de recharge invalide : saisissez les 20 chiffres reçus."
    body, signature = parts[1], parts[2]
    expected = hmac.new(_token_secret().encode(), body.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        return None, "Signature HMAC du token invalide."
    try:
        raw = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
        payload = json.loads(raw.decode("utf-8"))
    except Exception:
        return None, "Contenu du token illisible."
    return payload, None


# ---------------------------------------------------------------------------
# Recharge et règle de relais automatique
# ---------------------------------------------------------------------------
# Commandes sans effet sur l'état voulu : remplacée (une plus récente compte), expirée (jamais
# parvenue au compteur) ou échouée (le compteur ne l'a pas exécutée ; l'imposer encore par un
# ordre automatique contredirait l'avis d'échec donné à l'abonné).
INEFFECTIVE_COMMANDS = [RelayCommand.SUPERSEDED, RelayCommand.EXPIRED, RelayCommand.FAILED]


def relay_off_reason(meter: Meter) -> str | None:
    """Pourquoi le relais doit être ouvert : ``SOLDE_EPUISE``, ``ISOLEMENT_ABONNE`` ou None.

    Le solde prime : crédit épuisé -> coupé, toujours. Sinon, un isolement demandé par
    l'abonné reste en vigueur tant qu'il n'a pas lui-même demandé le rétablissement.
    """
    if meter.balance_kwh <= 0:
        return "SOLDE_EPUISE"
    last_command = meter.relay_commands.exclude(status__in=INEFFECTIVE_COMMANDS).first()
    if last_command is not None and last_command.requested_state == RelayCommand.OFF:
        return "ISOLEMENT_ABONNE"
    return None


def desired_relay_state(meter: Meter) -> str:
    """État voulu du relais (``Meter.relay_status``), d'après relay_off_reason."""
    return RelayCommand.OFF if relay_off_reason(meter) else RelayCommand.ON


def apply_relay_rule(meter: Meter) -> str:
    """Coupure automatique si solde <= 0, rétablissement si solde > 0 (hors isolement demandé)."""
    desired = desired_relay_state(meter)
    if meter.relay_status != desired:
        meter.relay_status = desired
        meter.save(update_fields=["relay_status", "updated_at"])
    return desired


def apply_recharge(meter: Meter, source: str, energy_kwh, applied_at, provider_reference: str = "", notify: bool = True) -> Recharge:
    with transaction.atomic():
        meter = Meter.objects.select_for_update().get(pk=meter.pk)
        meter.balance_kwh += Decimal(str(energy_kwh))
        meter.save(update_fields=["balance_kwh", "updated_at"])
        recharge = Recharge.objects.create(
            meter=meter, source=source, energy_kwh=energy_kwh,
            status=Recharge.STATUS_APPLIED, applied_at=applied_at, provider_reference=provider_reference,
        )
        apply_relay_rule(meter)
    if notify:
        notify_telemetry_refresh(meter)
    return recharge


def pending_credits(meter: Meter, acked_ids=()) -> list[Recharge]:
    """Recharges appliquées côté serveur que le compteur n'a pas encore confirmées.

    Le compteur rapporte son solde local dans chaque télémétrie ; sans cette
    étape, la télémétrie suivant une recharge écraserait le solde crédité.
    Chaque crédit est renvoyé dans la réponse jusqu'à ce que le compteur
    l'accuse (``credit_acks``) : une réponse perdue ne fait donc perdre aucun
    crédit, et l'identifiant évite de l'appliquer deux fois.
    """
    undelivered = meter.recharges.filter(status=Recharge.STATUS_APPLIED, delivered_at__isnull=True)
    if acked_ids:
        undelivered.filter(id__in=list(acked_ids)).update(delivered_at=timezone.now())
    return list(undelivered.order_by("id"))


KEYPAD_REFERENCE_PREFIX = "token-seq-"


def record_keypad_tokens(meter: Meter, sequences, now=None) -> tuple[list[int], list[Alert]]:
    """Réconcilie les codes de 20 chiffres saisis au clavier du compteur. Rend (accusés, alertes).

    À appeler dans une transaction, compteur verrouillé, AVANT ``pending_credits``. Le
    compteur a déjà vérifié le code avec sa clé et crédité son solde local ; son solde
    rapporté contient donc ces kWh. Ici, sans jamais toucher au solde :

    - le code est marqué utilisé (il ne pourra plus servir, ni au clavier ni dans l'appli) ;
    - code vendu (revendeur, token manuel) : une recharge « SAISIE_MANUELLE » est inscrite à
      l'historique, déjà livrée (elle n'est donc pas renvoyée au compteur dans ``credits``) ;
    - code de secours d'un paiement en ligne : la recharge du paiement est marquée livrée ;
    - séquence jamais émise : alerte critique (un code valide pour la clé du compteur que le
      serveur n'a pas émis signifie une clé compromise).

    Idempotent : une séquence déjà réconciliée est simplement accusée de nouveau.
    """
    now = now or timezone.now()
    acked, alerts = [], []
    for sequence in sorted({int(value) for value in sequences or ()}):
        acked.append(sequence)
        token = meter.manual_tokens.filter(sequence=sequence).select_related("recharge").first()
        if token is None:
            if not meter.alerts.filter(kind="TOKEN_INCONNU", message__contains=f"n° {sequence} ").exists():
                alerts.append(Alert.objects.create(
                    meter=meter, kind="TOKEN_INCONNU", severity="CRITICAL",
                    message=(f"Le compteur a accepté au clavier le code n° {sequence} que le serveur n'a jamais émis : "
                             "clé du compteur à vérifier (compromise ?). Aucune recharge inscrite.")))
            continue
        if token.used_at is not None:
            continue
        token.used_at = now
        token.save(update_fields=["used_at"])
        if token.recharge_id is not None:
            Recharge.objects.filter(pk=token.recharge_id, delivered_at__isnull=True).update(delivered_at=now)
        else:
            Recharge.objects.create(meter=meter, source=Recharge.SOURCE_MANUAL, energy_kwh=token.energy_kwh,
                                    status=Recharge.STATUS_APPLIED, applied_at=now, delivered_at=now,
                                    provider_reference=f"{KEYPAD_REFERENCE_PREFIX}{sequence}")
    return acked, alerts


def credit_token_sequences(recharges) -> dict[int, int]:
    """Numéro du code de 20 chiffres équivalent à chaque crédit (recharge id -> séquence).

    Transmis au compteur avec le crédit : s'il a déjà reçu ces kWh par ce code (saisi au
    clavier), il accuse le crédit sans l'ajouter ; s'il reçoit d'abord le crédit, il refusera
    ensuite le code au clavier. Une même recharge n'est ainsi jamais comptée deux fois.
    """
    ids = [recharge.id for recharge in recharges]
    if not ids:
        return {}
    found = dict(ManualToken.objects.filter(recharge_id__in=ids).values_list("recharge_id", "sequence"))
    for recharge in recharges:
        reference = recharge.provider_reference or ""
        if recharge.id not in found and reference.startswith(KEYPAD_REFERENCE_PREFIX):
            suffix = reference[len(KEYPAD_REFERENCE_PREFIX):]
            if suffix.isdigit():
                found[recharge.id] = int(suffix)
    return found


def pending_recharge_by_reference(reference: str, meter: Meter | None = None) -> Recharge | None:
    queryset = Recharge.objects.filter(provider_reference=reference, status=Recharge.STATUS_PENDING)
    if meter is not None:
        queryset = queryset.filter(meter=meter)
    return queryset.first()


def payment_covers_recharge(recharge: Recharge, amount, currency) -> bool:
    """Le montant confirmé par le prestataire couvre-t-il l'énergie de la recharge ?

    Empêche de créditer une recharge sur la foi d'un paiement d'un montant
    inférieur ou d'une autre devise que celle attendue (CDF ou USD).
    """
    try:
        paid = Decimal(str(amount))
    except (ArithmeticError, ValueError, TypeError):
        return False
    rate = {"CDF": CDF_PER_KWH, "USD": USD_PER_KWH}.get(str(currency or "").upper())
    if rate is None:
        return False
    # Tolérance d'un centime : le montant USD est arrondi à 2 décimales à l'initiation.
    return paid + Decimal("0.01") >= recharge.energy_kwh * rate


def complete_pending_recharge(recharge: Recharge, applied_at=None) -> Recharge:
    """Crédite une recharge payée (une seule fois), émet son code de secours et prévient l'abonné.

    Le crédit part automatiquement vers le compteur (réponse de télémétrie). Le code de
    secours, lié à la recharge, permet de saisir le même crédit au clavier si le compteur
    reste injoignable ; ``backup_token_problem`` garantit qu'un seul des deux chemins crédite.
    """
    from .notifications import dispatch_payment_receipt

    with transaction.atomic():
        recharge = Recharge.objects.select_for_update().get(pk=recharge.pk)
        if recharge.status != Recharge.STATUS_PENDING:
            return recharge
        meter = Meter.objects.select_for_update().get(pk=recharge.meter_id)
        meter.balance_kwh += recharge.energy_kwh
        meter.save(update_fields=["balance_kwh", "updated_at"])
        recharge.status = Recharge.STATUS_APPLIED
        recharge.applied_at = applied_at or timezone.now()
        recharge.save(update_fields=["status", "applied_at"])
        apply_relay_rule(meter)
        token, _ = issue_manual_token(meter, recharge.energy_kwh, recharge=recharge)
        # Message envoyé seulement une fois le crédit ENREGISTRÉ (jamais pour un crédit annulé).
        transaction.on_commit(lambda: dispatch_payment_receipt(recharge.pk, token))
    notify_telemetry_refresh(meter)
    return recharge


def backup_token_problem(record: ManualToken) -> str:
    """Refus d'un code de secours dont le crédit a déjà atteint le compteur, sinon chaîne vide."""
    recharge = record.recharge
    if recharge is not None and recharge.delivered_at is not None:
        return ("Ce crédit a déjà été transmis automatiquement à votre compteur le "
                f"{timezone.localtime(recharge.delivered_at):%d/%m/%Y à %H:%M} : le code de secours "
                "n'est plus nécessaire. Aucun crédit ajouté.")
    return ""


# ---------------------------------------------------------------------------
# Détection d'anomalies (système automatique du prompt)
# ---------------------------------------------------------------------------
def _consumption_last_24h(meter: Meter) -> Decimal:
    # Agrégat SQL (index compteur + applied_at) : jamais les milliers de relevés en mémoire.
    since = timezone.now() - timedelta(hours=24)
    span = meter.telemetry.filter(applied_at__gte=since).aggregate(low=Min("energy_kwh"), high=Max("energy_kwh"))
    if span["low"] is None:
        return Decimal("0")
    return Decimal(str(span["high"])) - Decimal(str(span["low"]))


def credit_status(meter: Meter) -> dict:
    """Niveau du crédit prépayé en pourcentage du crédit de référence.

    La référence est le solde le plus haut observé depuis la dernière recharge
    appliquée (à défaut, sur 30 jours) : c'est le « plein » du cycle en cours.
    Elle est déduite des télémétries — aucun champ supplémentaire en base — et
    gardée en cache pour ne pas relire l'historique à chaque télémétrie.
    """
    last_recharge = meter.recharges.filter(status=Recharge.STATUS_APPLIED).order_by("-applied_at").first()
    since = last_recharge.applied_at if last_recharge else timezone.now() - CREDIT_REFERENCE_FALLBACK_WINDOW
    balance = Decimal(str(meter.balance_kwh))
    cache_key = f"credit-reference:{meter.pk}:{last_recharge.pk if last_recharge else 0}"
    reference = cache.get(cache_key)
    if reference is None:
        reference = meter.telemetry.filter(applied_at__gte=since).aggregate(peak=Max("balance_kwh"))["peak"] or Decimal("0")
    reference = max(Decimal(str(reference)), balance)
    cache.set(cache_key, str(reference), 7 * 24 * 3600)

    percent = float(balance / reference * 100) if reference > 0 else None
    crossed = [threshold for threshold in CREDIT_THRESHOLDS if percent is not None and percent <= threshold]
    return {
        "reference_kwh": float(reference),
        "percent": round(percent, 1) if percent is not None else None,
        # Seuil le plus bas franchi (le plus urgent), ou None au-dessus de 15 %.
        "threshold": min(crossed) if crossed else None,
        "crossed": crossed,  # tous les seuils franchis, du plus haut au plus bas
        "since": since,
    }


def detect_anomalies(meter: Meter, data: dict | None = None) -> list[Alert]:
    """Crée des Alert pour les anomalies détectées sur la télémétrie reçue.

    Une alerte du même type déjà ouverte (non acquittée) depuis moins de
    ``ALERT_DEDUP_WINDOW`` n'est pas recréée : évite le bruit à chaque
    télémétrie de 5 secondes. Sans ``data`` (ex. changement de plafond), seuls
    le solde et le budget sont réévalués.
    """
    data = data or {}
    created: list[Alert] = []
    voltage = data.get("voltage")
    power = data.get("power")
    dedup_threshold = timezone.now() - ALERT_DEDUP_WINDOW
    # Pas de doublon tant qu'une alerte du même type est ouverte, ni dans les 15 minutes
    # qui suivent (sinon une alerte acquittée renaîtrait à la télémétrie suivante).
    open_kinds = set(
        meter.alerts.filter(Q(acknowledged_at__isnull=True) | Q(created_at__gte=dedup_threshold))
        .values_list("kind", flat=True)
    )

    def add(kind, severity, message):
        if kind in open_kinds:
            return
        open_kinds.add(kind)
        created.append(Alert.objects.create(meter=meter, kind=kind, severity=severity, message=message))

    if voltage is not None and voltage > OVERVOLTAGE_V:
        add("SURTENSION", "CRITICAL", f"Tension {voltage} V au-dessus du seuil {OVERVOLTAGE_V} V.")
    if voltage is not None and 0 < voltage < UNDERVOLTAGE_V:
        add("SOUS_TENSION", "WARNING", f"Tension {voltage} V sous le seuil {UNDERVOLTAGE_V} V.")
    if power is not None and power > SURCONSOMMATION_W:
        add("SURCONSOMMATION", "WARNING", f"Puissance {power} W au-dessus du seuil {SURCONSOMMATION_W} W.")
    if data.get("tamper"):
        add("BOITIER_OUVERT", "CRITICAL",
            "Le capot du compteur est ouvert : intervention non prévue ou tentative de fraude, à vérifier sur place.")
    if meter.balance_kwh <= LOW_BALANCE_KWH:
        add("SOLDE_BAS", "WARNING", f"Solde bas : {meter.balance_kwh} kWh restants.")

    # Alertes dégressives 15 / 10 / 5 / 3 / 1 % : au plus UNE par mesure et par cycle de recharge.
    # Si une mesure franchit plusieurs seuils d'un coup (forte charge), seule la plus grave part ;
    # les seuils au-dessus sont alors traités : jamais de « 15 % » en retard après un « 5 % ».
    # Solde épuisé : seule l'alerte de coupure (SOLDE_EPUISE, ci-dessous) part, immédiatement.
    credit = credit_status(meter)
    sent_thresholds = [
        int(kind.removeprefix("CREDIT_SEUIL_"))
        for kind in meter.alerts.filter(kind__startswith="CREDIT_SEUIL_", created_at__gte=credit["since"])
        .values_list("kind", flat=True)
        if kind.removeprefix("CREDIT_SEUIL_").isdigit()
    ]
    lowest_sent = min(sent_thresholds) if sent_thresholds else None
    pending = [threshold for threshold in credit["crossed"] if lowest_sent is None or threshold < lowest_sent]
    if pending and meter.balance_kwh > 0:
        threshold = min(pending)  # la plus grave
        kind = f"CREDIT_SEUIL_{threshold}"
        severity = "CRITICAL" if threshold <= 5 else "WARNING"
        created.append(Alert.objects.create(
            meter=meter, kind=kind, severity=severity,
            message=(f"Crédit à {credit['percent']:.0f} % (seuil {threshold} %) : il vous reste "
                     f"{Decimal(str(meter.balance_kwh)):.3f} kWh. Pensez à recharger."),
        ))
    # Solde épuisé : une fois par cycle de recharge (la coupure suivante, après une nouvelle
    # recharge, est de nouveau signalée, même moins de 15 minutes plus tard).
    if meter.balance_kwh <= 0 and not meter.alerts.filter(kind="SOLDE_EPUISE", created_at__gte=credit["since"]).exists():
        created.append(Alert.objects.create(meter=meter, kind="SOLDE_EPUISE", severity="CRITICAL",
                                            message="Solde épuisé : courant coupé automatiquement."))

    budget = getattr(meter, "budget", None)
    if budget is not None and budget.limit_kwh > 0:
        used_24h = _consumption_last_24h(meter)
        warning_at = budget.limit_kwh * (Decimal(budget.warning_percentage) / Decimal(100))
        if used_24h >= budget.limit_kwh:
            add("DEPASSEMENT_BUDGET", "WARNING", f"Budget dépassé : {used_24h} kWh consommés sur un plafond de {budget.limit_kwh} kWh.")
        elif used_24h >= warning_at:
            add("BUDGET_APPROCHE", "INFO", f"Budget presque atteint : {used_24h} kWh sur {budget.limit_kwh} kWh.")

    # Programmes d'énergie définis par l'abonné (« je veux utiliser X kWh ») :
    # suivis en direct, une alerte par plan et par période (jamais de doublon).
    if meter.energy_plans.exists():
        already = {alert.kind for alert in created}
        created.extend(alert for alert in evaluate_energy_plans(meter) if alert.kind not in already)
    return created


def sweep_credit_alerts(now=None) -> dict:
    """Tâche de fond périodique : réévalue les seuils de crédit de TOUS les compteurs.

    La détection principale reste événementielle — chaque télémétrie appelle
    ``detect_anomalies`` puis ``dispatch_alerts``, qui pousse immédiatement le
    message WhatsApp/e-mail. Ce balayage est le FILET DE SÉCURITÉ des compteurs
    silencieux : après une recharge ou un changement de plafond, le compteur peut
    tarder à transmettre et l'alerte de seuil (15 % en tête) doit partir quand même.

    Les règles de déduplication de ``detect_anomalies`` s'appliquent : une alerte
    déjà émise pour le cycle de recharge en cours n'est jamais recréée ni renvoyée.
    """
    from .notifications import NOTIFIED_PREFIXES, dispatch_alerts

    checked = alerts_created = notified = 0
    for meter in Meter.objects.select_related("sector").all():
        checked += 1
        created = detect_anomalies(meter)
        if not created:
            continue
        alerts_created += len(created)
        dispatch_alerts(meter, created)
        notified += sum(1 for alert in created if alert.kind.startswith(NOTIFIED_PREFIXES))
    return {
        "checked": checked,
        "alerts_created": alerts_created,
        "notified": notified,
        "at": (now or timezone.now()).isoformat(),
    }


HEARTBEAT_SWEEP_INTERVAL = 15  # secondes


def check_heartbeats(force: bool = False) -> list[Meter]:
    """Marque OFFLINE les compteurs sans télémétrie acceptée depuis HEARTBEAT_TIMEOUT.

    Fondé sur ``last_seen_at`` (seule la télémétrie le modifie). Appelée à chaque
    télémétrie, à chaque lecture du tableau de bord (au plus une fois toutes les 15 s,
    verrou en cache) et par ``manage.py alert_sweep`` (force=True) : la détection
    fonctionne donc même quand plus AUCUN compteur n'émet et que personne n'est connecté.
    """
    if not force and not cache.add("heartbeat-sweep", 1, HEARTBEAT_SWEEP_INTERVAL):
        return []
    now = timezone.now()
    threshold = now - HEARTBEAT_TIMEOUT
    stale = list(Meter.objects.filter(device_status="ONLINE").filter(
        Q(last_seen_at__lt=threshold) | Q(last_seen_at__isnull=True)))
    for meter in stale:
        # update() ciblé : ne réécrit ni le solde ni le relais d'un compteur en cours de modification.
        Meter.objects.filter(pk=meter.pk, device_status="ONLINE").update(device_status="OFFLINE")
        if not meter.alerts.filter(kind="PERTE_COMMUNICATION", acknowledged_at__isnull=True).exists():
            since = timezone.localtime(meter.last_seen_at).strftime("%d/%m %H:%M") if meter.last_seen_at else "inconnu"
            Alert.objects.create(meter=meter, kind="PERTE_COMMUNICATION", severity="CRITICAL",
                                 message=f"Communication perdue avec le compteur (dernier contact : {since}).")
    return stale


def record_contact(meter: Meter, now=None) -> Alert | None:
    """Télémétrie acceptée : battement de cœur, et fin de coupure si le compteur était muet.

    À appeler dans la transaction, compteur verrouillé. L'alerte de perte encore ouverte
    est close et une alerte d'information indique la durée de la coupure.
    """
    now = now or timezone.now()
    previous = meter.last_seen_at
    was_offline = meter.device_status == "OFFLINE"
    meter.last_seen_at = now
    Meter.objects.filter(pk=meter.pk).update(last_seen_at=now)
    # Le compteur parle : toute alerte de perte encore ouverte est périmée, même si le statut
    # était déjà repassé ONLINE entre-temps (sinon l'alerte « injoignable » restait affichée
    # indéfiniment à côté d'un compteur en ligne).
    open_losses = meter.alerts.filter(kind="PERTE_COMMUNICATION", acknowledged_at__isnull=True)
    closed = open_losses.update(acknowledged_at=now)
    # L'avis « rétablie » ne suit qu'une VRAIE coupure (compteur marqué hors ligne) ; une
    # alerte simplement périmée est close sans bruit.
    if not (closed and was_offline):
        return None
    minutes = int((now - previous).total_seconds() // 60) if previous else None
    duration = ("" if minutes is None else " après moins d'une minute de silence" if minutes < 1
                else f" après {minutes} min de silence")
    return Alert.objects.create(meter=meter, kind="COMMUNICATION_RETABLIE", severity="INFO",
                                message=f"Communication rétablie avec le compteur{duration}.")


def settle_relay_command(meter: Meter, reported_relay: str, command_acks=(), command_received=(), now=None):
    """Suit la commande de relais en cours (voir relay_commands.settle)."""
    return settle(meter, reported_relay, command_acks, command_received, now)


def mark_command_sent(command: RelayCommand, now=None) -> None:
    """La commande part dans la réponse au compteur (voir relay_commands.mark_sent)."""
    mark_sent(command, now)


# ---------------------------------------------------------------------------
# Estimation de durée restante
# ---------------------------------------------------------------------------
def estimate_hours(meter: Meter) -> float:
    if meter.balance_kwh <= 0:
        return 0.0
    last = meter.telemetry.order_by("-applied_at").first()
    power_w = float(last.power_w) if last else float(meter.power_w)
    if power_w <= 0:
        return 0.0
    return float(meter.balance_kwh) / (power_w / 1000.0)


# ---------------------------------------------------------------------------
# Programme d'énergie : « je veux utiliser X kWh » (journée ou plage horaire)
# ---------------------------------------------------------------------------
PLAN_MAX_PER_METER = 10


def consumption_between(meter: Meter, start, end=None) -> float:
    """Énergie réellement consommée entre deux instants, télémétries cumulées.

    L'énergie du compteur est CUMULÉE depuis sa mise en service : on soustrait
    la dernière valeur connue AVANT le début de la fenêtre (la « ligne de base »).
    Sans télémétrie dans la fenêtre, la consommation vaut 0 kWh — rien n'est
    deviné ni extrapolé.
    """
    if end is None:
        end = timezone.now()
    if end <= start:
        return 0.0
    baseline = (meter.telemetry.filter(applied_at__lt=start).order_by("-applied_at")
                .values_list("energy_kwh", flat=True).first())
    # Agrégat SQL : énergie cumulée croissante, premier relevé = minimum, dernier = maximum.
    span = meter.telemetry.filter(applied_at__gte=start, applied_at__lte=end).aggregate(
        low=Min("energy_kwh"), high=Max("energy_kwh"))
    if span["high"] is None:
        return 0.0
    start_energy = float(baseline) if baseline is not None else float(span["low"])
    return max(float(span["high"]) - start_energy, 0.0)


def energy_plan_period(plan: EnergyPlan, now=None) -> tuple:
    """Fenêtre courante du plan : ``(début, fin, libellé)`` en heure locale.

    - ``DAILY`` : de minuit local à minuit local suivant ;
    - ``WINDOW`` : de ``start_hour`` à ``end_hour`` de la journée locale en cours.
    """
    now = now or timezone.now()
    local = timezone.localtime(now)
    if plan.mode == EnergyPlan.MODE_WINDOW and plan.start_hour is not None and plan.end_hour is not None:
        start = local.replace(hour=int(plan.start_hour), minute=0, second=0, microsecond=0)
        end = local.replace(hour=int(plan.end_hour), minute=0, second=0, microsecond=0)
        return start, end, f"de {int(plan.start_hour):02d}:00 à {int(plan.end_hour):02d}:00"
    start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    emd = start + timedelta(days=1)
    return start, emd, "aujourd'hui"


def energy_plan_status(plan: EnergyPlan, now=None) -> dict:
    """Suivi d'un plan, calculé en direct depuis les télémétries (aucun chiffre inventé)."""
    now = now or timezone.now()
    start, end, label = energy_plan_period(plan, now)
    target = float(plan.target_kwh)
    window_open = start <= now
    running = window_open and now < end
    consumed = consumption_between(plan.meter, start, min(now, end)) if window_open else 0.0
    percent = round(consumed / target * 100, 1) if target > 0 else 0.0
    remaining = max(target - consumed, 0.0)
    exceeded = target > 0 and consumed >= target
    threshold = target * (plan.warning_percentage / 100.0)
    near = not exceeded and target > 0 and consumed >= threshold

    # Rythme observé : part de la fenêtre déjà écoulée et projection de fin de fenêtre.
    elapsed_percent = None
    projection = None
    if running and end > start:
        elapsed_percent = round((now - start).total_seconds() / (end - start).total_seconds() * 100, 1)
        if elapsed_percent >= 5:
            projection = round(consumed / (elapsed_percent / 100.0), 3)

    if not plan.is_active:
        status = "INACTIF"
    elif not window_open and plan.mode == EnergyPlan.MODE_WINDOW:
        status = "A_VENIR"
    elif exceeded:
        status = "DEPASSE"
    elif near:
        status = "PROCHE"
    elif running or plan.mode == EnergyPlan.MODE_DAILY:
        status = "EN_COURS"
    else:
        status = "TERMINE"

    if status == "A_VENIR":
        message = f"Objectif de {target:g} kWh {label} : cette plage n'a pas encore commencé."
    elif status == "DEPASSE":
        message = f"Objectif dépassé : {consumed:.2f} kWh consommés sur {target:g} kWh {label}."
    elif status == "PROCHE":
        message = f"Objectif presque atteint : {consumed:.2f} kWh sur {target:g} kWh {label}, il reste {remaining:.2f} kWh."
    elif status == "INACTIF":
        message = f"Objectif de {target:g} kWh {label} en pause : il n'est pas suivi."
    elif target > 0:
        message = f"{consumed:.2f} kWh consommés sur {target:g} kWh {label}, il reste {remaining:.2f} kWh."
    else:
        message = f"{consumed:.2f} kWh consommés {label}."

    return {
        "id": plan.id,
        "mode": plan.mode,
        "target_kwh": round(target, 3),
        "warning_percentage": plan.warning_percentage,
        "start_hour": plan.start_hour,
        "end_hour": plan.end_hour,
        "is_active": plan.is_active,
        "period_label": label,
        "period_start": start.isoformat(),
        "period_end": end.isoformat(),
        "consumed_kwh": round(consumed, 3),
        "remaining_kwh": round(remaining, 3),
        "percent": percent,
        "exceeded": exceeded,
        "near_limit": near,
        "elapsed_percent": elapsed_percent,
        "projection_kwh": projection,
        "status": status,
        "message": message,
    }


def energy_plan_states(meter: Meter, now=None) -> list:
    """État de tous les programmes d'énergie du compteur (actifs d'abord)."""
    plans = list(meter.energy_plans.all())
    now = now or timezone.now()
    states = [energy_plan_status(plan, now) for plan in plans]
    order = {"DEPASSE": 0, "PROCHE": 1, "EN_COURS": 2, "A_VENIR": 3, "TERMINE": 4, "INACTIF": 5}
    states.sort(key=lambda state: (order.get(state["status"], 9), -state["id"]))
    return states


def evaluate_energy_plans(meter: Meter, now=None) -> list:
    """Alertes pour les programmes d'énergie : une par plan et par période.

    Le dépassement est un avertissement réel (l'abonné a fixé l'objectif lui-même) ;
    l'approche du seuil est une information. Aucune coupure automatique : le plan
    n'agit jamais sur le relais, la coupure reste régie par le solde.
    """
    created = []
    for state in energy_plan_states(meter, now):
        if state["status"] not in ("DEPASSE", "PROCHE"):
            continue
        plan = meter.energy_plans.get(pk=state["id"])
        kind = f"PLAN_QUOTA_{'DEPASSE' if state['status'] == 'DEPASSE' else 'APPROCHE'}_{plan.id}"
        period_start = datetime.fromisoformat(state["period_start"])
        if meter.alerts.filter(kind=kind, created_at__gte=period_start).exists():
            continue
        severity = "CRITICAL" if state["status"] == "DEPASSE" else "WARNING"
        created.append(
            Alert.objects.create(
                meter=meter,
                kind=kind,
                severity=severity,
                message=(
                    f"Programme d'énergie {state['period_label']} "
                    f"({plan.target_kwh:g} kWh visés). {state['message']} "
                    + (
                        f"Au rythme actuel, la fin de la plage atteindrait environ {state['projection_kwh']:.2f} kWh."
                        if state["projection_kwh"] is not None
                        else "Réduisez vos appareils les plus énergivores pour tenir l'objectif."
                    )
                ),
            )
        )
    return created


# ---------------------------------------------------------------------------
# Reçu PDF réel (générateur pur Python, sans dépendance externe)
# ---------------------------------------------------------------------------
def _pdf_escape(text: str) -> str:
    text = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return text.encode("cp1252", errors="replace").decode("cp1252")


def _receipt_amount(amount, currency: str) -> str:
    """Montant pour le reçu PDF (police standard : « US$ » écrit « USD », espaces simples)."""
    value = Decimal(str(amount))
    if currency == "CDF":
        return f"{value:,.0f}".replace(",", " ") + " FC"
    return f"{value:,.2f}".replace(",", " ") + " USD"


def generate_receipt_pdf(recharge: Recharge, meter: Meter, subscriber_name: str = "") -> bytes:
    """Génère un reçu PDF valide (structure PDF 1.4, police Helvetica)."""
    lines = [
        ("VIRUNGA SMART ENERGY — REÇU DE RECHARGE", 14, True),
        ("Recharge prepayee — conservez ce recu", 9, False),
        ("", 10, False),
        (f"Recharge n° {recharge.id}", 10, True),
        (f"Compteur : {meter.meter_id}", 10, False),
        (f"Abonne : {subscriber_name or (meter.subscriber_first_name + ' ' + meter.subscriber_last_name).strip()}", 10, False),
        (f"Source : {recharge.source}", 10, False),
        (f"Energie : {recharge.energy_kwh} kWh", 10, False),
        *([(f"Montant : {_receipt_amount(recharge.amount, recharge.currency)}", 10, False)] if recharge.amount is not None else []),
        *([(f"Montant confirme par le prestataire : {_receipt_amount(recharge.paid_amount, recharge.paid_currency)}", 10, False)]
          if recharge.paid_amount is not None else []),
        (f"Statut : {recharge.status}", 10, False),
        (f"Appliquee le (compteur) : {recharge.applied_at.strftime('%d/%m/%Y %H:%M:%S') if recharge.applied_at else '—'}", 10, False),
        (f"Synchronisee le (serveur) : {recharge.synced_at.strftime('%d/%m/%Y %H:%M:%S')}", 10, False),
        (f"Reference : {recharge.provider_reference or '—'}", 10, False),
        (f"Solde apres recharge : {meter.balance_kwh} kWh", 10, False),
    ]
    if meter.is_demo:
        lines.append(("", 10, False))
        lines.append(("Document DEMO genere par le simulateur — aucune valeur monetaire reelle.", 9, False))

    stream_parts = []
    y = 800
    for text, size, bold in lines:
        font = "/F2" if bold else "/F1"
        stream_parts.append(f"BT {font} {size} Tf 40 {y} Td ({_pdf_escape(text)}) Tj ET")
        y -= 22 if text else 10

    content_stream = "\n".join(stream_parts).encode("cp1252", errors="replace")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
        b"<< /Length " + str(len(content_stream)).encode() + b" >>\nstream\n" + content_stream + b"\nendstream",
    ]
    output = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, body in enumerate(objects, start=1):
        offsets.append(len(output))
        output.extend(f"{index} 0 obj\n".encode())
        output.extend(body)
        output.extend(b"\nendobj\n")
    xref_position = len(output)
    output.extend(f"xref\n0 {len(objects) + 1}\n".encode())
    output.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode())
    output.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_position}\n%%EOF\n".encode()
    )
    return bytes(output)


# ---------------------------------------------------------------------------
# Appels DeepSeek (API compatible OpenAI, urllib de la bibliothèque standard)
# ---------------------------------------------------------------------------
# L'assistant abonné (fiches, outils, garde-fous) est dans energy/assistant.py ; l'IA de
# l'administration dans energy/admin_ai.py. Ici, seulement le transport vers DeepSeek.
def deepseek_request(messages: list, *, tools: list | None = None, max_tokens: int = 600,
                     api_key: str | None = None, base_url: str | None = None, model: str | None = None,
                     timeout: float | None = None) -> tuple[dict, dict]:
    """Un appel « chat/completions » : renvoie (message du modèle, usage en tokens).

    Lève une exception en cas d'échec (réseau, clé refusée, réponse illisible) : l'appelant
    passe alors en mode secours. La clé vient uniquement de ``settings`` (fichier .env).
    """
    url = (base_url or settings.DEEPSEEK_BASE_URL).rstrip("/") + "/chat/completions"
    payload = {
        "model": model or settings.DEEPSEEK_MODEL,
        "messages": messages,
        "temperature": 0.2,
        "max_tokens": max_tokens,
        "stream": False,
    }
    if tools:
        payload["tools"] = tools
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key or settings.DEEPSEEK_API_KEY}"},
    )
    with urllib.request.urlopen(request, timeout=timeout or settings.DEEPSEEK_TIMEOUT) as response:
        data = json.loads(response.read().decode("utf-8"))
    return data["choices"][0]["message"], data.get("usage") or {}


def deepseek_chat(system_prompt: str, user_question: str,
                  api_key: str, base_url: str, model: str,
                  timeout: float = 30.0, max_tokens: int = 600, purpose: str = "ADMIN_AVIS") -> str:
    """Question simple (sans outils) : renvoie le texte. Lève une exception en cas d'échec.

    L'usage (tokens) est noté dans le journal de l'IA, sans la question ni la réponse.
    """
    from .ai_usage import record

    message, usage = deepseek_request(
        [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_question}],
        max_tokens=max_tokens, api_key=api_key, base_url=base_url, model=model, timeout=timeout,
    )
    content = (message.get("content") or "").strip()
    if not content:
        # Certains modèles (ou certains fournisseurs compatibles) renvoient le
        # texte utile dans « reasoning_content » : on ne perd pas la réponse.
        content = (message.get("reasoning_content") or "").strip()
    record(purpose, "DEEPSEEK", "REPONDU" if content else "REPLI", usage=usage)
    if not content:
        raise ValueError("réponse vide du modèle DeepSeek")
    return content


# ---------------------------------------------------------------------------
# Notification temps réel (Django Channels)
# ---------------------------------------------------------------------------
ADMIN_REFRESH_GROUP = "telemetry"


def meter_group(meter_id: str) -> str:
    """Groupe Channels propre à un compteur (noms autorisés : alphanumérique . _ -)."""
    return "meter." + re.sub(r"[^A-Za-z0-9._-]", "_", str(meter_id))[:90]


def notify_telemetry_refresh(meter: Meter | None = None) -> None:
    """Signale « relire l'état » aux SEULS clients concernés.

    Avant, chaque télémétrie (toutes les 5 s, pour chaque compteur) était diffusée
    à TOUS les navigateurs connectés : chaque tableau de bord se rechargeait pour
    les compteurs des autres, et apprenait leurs identifiants. Désormais le
    signal va au groupe du compteur (abonné authentifié) et au groupe admin.
    """
    from asgiref.sync import async_to_sync
    from channels.layers import get_channel_layer

    layer = get_channel_layer()
    if layer is None:
        return
    payload = {"type": "telemetry.refresh"}
    groups = [ADMIN_REFRESH_GROUP]
    if meter is not None:
        payload["meter_id"] = meter.meter_id
        groups.append(meter_group(meter.meter_id))
    try:
        for group in groups:
            async_to_sync(layer.group_send)(group, payload)
    except Exception:
        # Le temps réel ne doit jamais faire échouer le flux principal, mais une panne (Redis
        # injoignable…) doit se voir dans les journaux : les écrans passent alors en relecture.
        logger.warning("Signal temps réel non diffusé (%s)", ", ".join(groups), exc_info=True)


# ---------------------------------------------------------------------------
# Appareils connectés (page « Appareils »)
# ---------------------------------------------------------------------------
SIGNAL_LEVELS = ((70, "excellent"), (40, "moyen"), (1, "faible"))


def signal_label(value) -> str:
    """Qualifie le signal GSM relevé sur le compteur (aucune valeur inventée)."""
    try:
        level = int(value or 0)
    except (TypeError, ValueError):
        level = 0
    if level <= 0:
        return "Signal non relevé"
    for threshold, label in SIGNAL_LEVELS:
        if level >= threshold:
            return f"GSM {level} % · {label}"
    return f"GSM {level} %"


def human_age(seconds) -> str:
    """Ancienneté lisible d'un relevé (« il y a 12 s », « il y a 3 h »)."""
    if seconds is None:
        return "jamais"
    seconds = max(float(seconds), 0.0)
    if seconds < 60:
        return f"il y a {int(seconds)} s"
    if seconds < 3600:
        return f"il y a {int(seconds // 60)} min"
    if seconds < 86400:
        return f"il y a {int(seconds // 3600)} h"
    return f"il y a {int(seconds // 86400)} j"


def connected_devices(meter: Meter) -> list[dict]:
    """Appareils rattachés au compteur de l'abonné.

    Chaque ligne est déduite de données réellement persistées : ``device_status``,
    ``signal_gsm``, ``relay_status``, ``firmware_version``, la dernière télémétrie
    et la dernière commande de relais. Le champ ``origin`` documente la source de
    chaque ligne ; aucune valeur n'est inventée — un compteur muet s'affiche
    « hors ligne » plutôt qu'avec un état supposé.
    """
    # Fraîcheur = dernière RÉCEPTION (last_seen_at, comme le battement de cœur) : l'heure de
    # mesure du compteur peut retarder (simulation Wokwi ralentie, envoi différé).
    last = meter.last_seen_at or (
        meter.telemetry.order_by("-applied_at")
        .values_list("applied_at", flat=True)
        .first()
    )
    now = timezone.now()
    age = (now - last).total_seconds() if last else None
    fresh = age is not None and age <= HEARTBEAT_TIMEOUT.total_seconds()
    pending = meter.relay_commands.filter(status__in=RelayCommand.ACTIVE).first()
    last_command = meter.relay_commands.order_by("-created_at").first()
    signal = signal_label(meter.signal_gsm)
    seen = human_age(age)

    def row(device_id, name, kind, detail, state, connection, activity, origin):
        return {
            "id": device_id,
            "name": name,
            "kind": kind,
            "detail": detail,
            "state": state,
            "connection": connection,
            "last_activity": activity.isoformat() if activity else None,
            "last_activity_label": (
                human_age((now - activity).total_seconds()) if activity else "jamais"
            ),
            "origin": origin,
        }

    return [
        row(
            meter.meter_id,
            "Compteur prépayé",
            "Compteur d'énergie",
            meter.firmware_version or "Firmware non renseigné",
            "CONNECTE" if meter.device_status == "ONLINE" else "HORS_LIGNE",
            signal,
            last,
            "Meter.device_status · signal_gsm · dernière télémétrie",
        ),
        row(
            f"{meter.meter_id}-GSM",
            "Module de communication",
            "GSM / GPRS",
            signal,
            "CONNECTE"
            if fresh
            else ("EN_ATTENTE" if meter.device_status == "ONLINE" else "HORS_LIGNE"),
            f"Dernière télémétrie {seen}",
            last,
            "fraîcheur de la télémétrie (seuil 2 min) · signal_gsm",
        ),
        row(
            f"{meter.meter_id}-RELAY",
            "Relais / contacteur",
            "Coupure d'alimentation",
            "Fermé (alimentation active)"
            if meter.relay_status == "ON"
            else "Ouvert (alimentation coupée)",
            "EN_ATTENTE" if pending else ("CONNECTE" if fresh else "HORS_LIGNE"),
            (
                f"Commande {'en attente' if pending else 'appliquée'} · {seen}"
                if last_command
                else "Aucune commande enregistrée"
            ),
            last_command.created_at if last_command else last,
            "Meter.relay_status · RelayCommand",
        ),
    ]
