"""Cycle de vie des commandes de relais (coupure / rétablissement demandés par l'abonné).

Statuts (``RelayCommand``) :

    PENDING (en attente) ─► SENT (envoyée) ─► RECEIVED (reçue) ─► APPLIED (exécutée)
          │                    │                  │
          ├────────────────────┴──────────────────┴─► FAILED (échouée) / EXPIRED (expirée)
          └─► SUPERSEDED (remplacée par une demande plus récente)

- **Identifiant unique** : ``RelayCommand.uuid``, transmis au compteur (``command_id``) et
  rappelé dans ses accusés. L'ancien identifiant numérique reste accepté dans les accusés
  (firmwares déjà installés).
- **Idempotence**, côté abonné : la même clé ``Idempotency-Key`` rend la commande déjà créée
  (réessai réseau, double clic) ; sans clé, une demande identique à la commande en cours la
  rend aussi. Côté compteur : l'ordre est un état absolu (ON / OFF, jamais « inverser ») et
  chaque accusé ne fait avancer le statut qu'une fois ; une commande retransmise et exécutée
  deux fois laisse le relais dans le même état.
- **Historique** : chaque opération (création, remplacement, transmission, réception,
  exécution, échec, expiration) ajoute une ligne ``RelayCommandEvent`` datée, jamais modifiée.
"""
from __future__ import annotations

from datetime import timedelta

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .models import Alert, Meter, RelayCommand, RelayCommandEvent

# Commande transmise au moins COMMAND_MAX_DELIVERIES fois depuis COMMAND_TIMEOUT sans être
# exécutée, alors que le compteur communique : échouée (relais en panne ?).
COMMAND_TIMEOUT = timedelta(minutes=5)
COMMAND_MAX_DELIVERIES = 3
# Commande non exécutée au bout de COMMAND_TTL (compteur injoignable) : expirée. Elle n'est
# plus envoyée : une coupure demandée hier ne doit pas surprendre l'abonné des jours plus tard.
COMMAND_TTL = timedelta(hours=24)
# Protection du relais (organe mécanique) et des appareils branchés : au plus
# COMMAND_RATE_LIMIT nouvelles commandes par compteur sur COMMAND_RATE_WINDOW. Un renvoi
# idempotent (même demande) ne compte pas.
COMMAND_RATE_LIMIT = 6
COMMAND_RATE_WINDOW = timedelta(hours=1)

STATE_LABELS = {RelayCommand.ON: "rétablissement", RelayCommand.OFF: "coupure"}


class IdempotencyConflict(Exception):
    """La clé d'idempotence a déjà servi pour une autre demande."""


class TooManyCommands(Exception):
    """Trop de commandes récentes pour ce compteur (protection du relais)."""


def record_event(command: RelayCommand, status: str, detail: str = "", at=None) -> RelayCommandEvent:
    return RelayCommandEvent.objects.create(command=command, status=status, at=at or timezone.now(), detail=detail[:255])


def _close(command: RelayCommand, status: str, detail: str, now, **fields) -> None:
    command.status = status
    for name, value in fields.items():
        setattr(command, name, value)
    command.save(update_fields=["status", *fields])
    record_event(command, status, detail, now)


def active_command(meter: Meter) -> RelayCommand | None:
    return meter.relay_commands.filter(status__in=RelayCommand.ACTIVE).first()


def create_command(meter: Meter, desired_state: str, requested_by: str, idempotency_key: str = "",
                   now=None) -> tuple[RelayCommand, bool]:
    """Enregistre la demande de l'abonné. Rend (commande, créée ?).

    Idempotent : même clé → même commande (IdempotencyConflict si la clé a servi pour un
    autre état) ; sans clé, une commande en cours vers le même état est rendue telle quelle.
    Une commande en cours vers l'autre état est remplacée (SUPERSEDED).
    """
    now = now or timezone.now()
    with transaction.atomic():
        # Compteur verrouillé : deux demandes simultanées sont traitées l'une après l'autre.
        Meter.objects.select_for_update().filter(pk=meter.pk).first()
        if idempotency_key:
            existing = meter.relay_commands.filter(idempotency_key=idempotency_key).first()
            if existing is not None:
                if existing.requested_state != desired_state:
                    raise IdempotencyConflict(idempotency_key)
                return existing, False
        current = active_command(meter)
        if current is not None and current.requested_state == desired_state:
            return current, False
        if meter.relay_commands.filter(created_at__gte=now - COMMAND_RATE_WINDOW).count() >= COMMAND_RATE_LIMIT:
            raise TooManyCommands()
        if current is not None:
            _close(current, RelayCommand.SUPERSEDED, "Remplacée par une demande plus récente de l'abonné.", now)
        command = RelayCommand.objects.create(
            meter=meter, requested_state=desired_state, requested_by=requested_by,
            idempotency_key=idempotency_key, expires_at=now + COMMAND_TTL)
        record_event(command, RelayCommandEvent.CREATED,
                     f"Demande de {STATE_LABELS[desired_state]} enregistrée par {requested_by}.", now)
        return command, True


def _matches(command: RelayCommand, identifiers) -> bool:
    wanted = {str(command.uuid), str(command.id)}  # numérique : firmwares déjà installés
    return any(str(identifier) in wanted for identifier in identifiers or ())


def _expire(command: RelayCommand, now) -> Alert:
    _close(command, RelayCommand.EXPIRED,
           f"Non exécutée en {int(COMMAND_TTL.total_seconds() // 3600)} h : le compteur ne l'a pas reçue à temps.", now)
    return Alert.objects.create(
        meter=command.meter, kind="COMMANDE_EXPIREE", severity="WARNING",
        message=(f"Votre demande de {STATE_LABELS[command.requested_state]} du "
                 f"{timezone.localtime(command.created_at):%d/%m à %H:%M} a expiré : le compteur ne l'a pas "
                 "reçue à temps. Renouvelez-la si elle est toujours souhaitée."))


def settle(meter: Meter, reported_relay: str, command_acks=(), command_received=(), now=None
           ) -> tuple[RelayCommand | None, Alert | None]:
    """Fait avancer la commande en cours d'après la mesure du compteur.

    Ordre : exécutée (accusé par identifiant, ou relais déjà dans l'état demandé) ; sinon
    expirée ; sinon reçue (accusé de réception) ; sinon échouée après plusieurs
    transmissions. Rend (commande encore à transmettre, alerte éventuelle).
    """
    now = now or timezone.now()
    command = active_command(meter)
    if command is None:
        return None, None
    if _matches(command, command_acks) or command.requested_state == reported_relay:
        detail = ("Exécution accusée par le compteur." if _matches(command, command_acks)
                  else "Relais constaté dans l'état demandé.")
        _close(command, RelayCommand.APPLIED, detail, now, acknowledged_at=now)
        return None, None
    if command.expires_at and now >= command.expires_at:
        return None, _expire(command, now)
    if command.status in (RelayCommand.PENDING, RelayCommand.SENT) and _matches(command, command_received):
        _close(command, RelayCommand.RECEIVED, "Réception accusée par le compteur.", now, received_at=now)
    if (command.sent_at and command.delivery_count >= COMMAND_MAX_DELIVERIES
            and now - command.sent_at >= COMMAND_TIMEOUT):
        _close(command, RelayCommand.FAILED,
               f"Transmise {command.delivery_count} fois sans être exécutée.", now)
        alert = Alert.objects.create(
            meter=meter, kind="COMMANDE_NON_EXECUTEE", severity="WARNING",
            message=f"Le compteur n'a pas exécuté la demande de {STATE_LABELS[command.requested_state]} "
                    f"({command.delivery_count} transmissions). Vérifiez le relais ou réessayez.")
        return None, alert
    return command, None


def mark_sent(command: RelayCommand, now=None) -> None:
    """La commande part dans la réponse au compteur : statut SENT, horodatage, nombre d'envois.

    Chaque transmission est inscrite à l'historique jusqu'à COMMAND_MAX_DELIVERIES (au-delà,
    le compteur d'envois suffit : le compteur la reçoit toutes les 5 s tant qu'elle n'est
    pas exécutée).
    """
    now = now or timezone.now()
    with transaction.atomic():
        row = RelayCommand.objects.select_for_update().filter(pk=command.pk, status__in=RelayCommand.ACTIVE).first()
        if row is None:
            return
        RelayCommand.objects.filter(pk=row.pk).update(
            sent_at=row.sent_at or now, delivery_count=F("delivery_count") + 1,
            status=RelayCommand.SENT if row.status == RelayCommand.PENDING else row.status)
        count = row.delivery_count + 1
        if count == 1:
            record_event(row, RelayCommand.SENT, "Transmise au compteur.", now)
        elif count <= COMMAND_MAX_DELIVERIES:
            record_event(row, RelayCommand.SENT, f"Retransmise au compteur ({count}e envoi).", now)


def expire_overdue(now=None) -> list[Alert]:
    """Balayage périodique (alert_sweep) : expire les commandes en cours dépassées, même si
    le compteur ne communique plus (sinon elles resteraient « en attente » indéfiniment)."""
    now = now or timezone.now()
    alerts = []
    for command_id in RelayCommand.objects.filter(status__in=RelayCommand.ACTIVE, expires_at__lte=now).values_list("id", flat=True):
        with transaction.atomic():
            command = (RelayCommand.objects.select_for_update(of=("self",)).select_related("meter")
                       .filter(pk=command_id, status__in=RelayCommand.ACTIVE).first())
            if command is not None:
                alerts.append(_expire(command, now))
    return alerts


def describe(command: RelayCommand, with_events: bool = True) -> dict:
    """Représentation API d'une commande (et de son historique)."""
    data = {
        "id": str(command.uuid),
        "number": command.id,
        "desired_state": command.requested_state,
        "status": command.status,
        "requested_by": command.requested_by,
        "created_at": command.created_at.isoformat(),
        "expires_at": command.expires_at.isoformat() if command.expires_at else None,
        "sent_at": command.sent_at.isoformat() if command.sent_at else None,
        "delivery_count": command.delivery_count,
        "received_at": command.received_at.isoformat() if command.received_at else None,
        "executed_at": command.acknowledged_at.isoformat() if command.acknowledged_at else None,
    }
    if with_events:
        data["events"] = [{"status": event.status, "at": event.at.isoformat(), "detail": event.detail}
                          for event in command.events.all()]
    return data
