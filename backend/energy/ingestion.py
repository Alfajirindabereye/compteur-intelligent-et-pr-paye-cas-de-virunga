"""Ingestion de la télémétrie : enregistrement d'une mesure et mise à jour de l'état courant.

Utilisé par ``/api/iot/telemetry`` (mesure en direct) et ``/api/iot/telemetry/batch``
(mesures gardées pendant une coupure). La signature HMAC et la validation sont faites
avant, dans la vue ; ces fonctions s'exécutent dans une transaction, compteur verrouillé.
"""
from decimal import Decimal

from django.utils import timezone

from .models import Meter, RelayCommand, Telemetry
from .services import apply_relay_rule, detect_anomalies, pending_credits


def store_reading(meter: Meter, payload: dict) -> Telemetry:
    """Enregistre une mesure dans l'historique (``message_id`` unique : IntegrityError si rejouée)."""
    return Telemetry.objects.create(
        meter=meter,
        message_id=str(payload["message_id"]),
        applied_at=payload["device_timestamp"],
        voltage_v=payload["voltage"],
        current_a=payload["current"],
        power_w=payload["power"],
        energy_kwh=payload["energy_consumed"],
        balance_kwh=payload["balance_kwh"],
        relay_status=RelayCommand.ON if payload["relay_status"] else RelayCommand.OFF,
        signal_gsm=payload["signal_strength"],
    )


def apply_live_state(meter: Meter, payload: dict, acked_ids) -> tuple:
    """Met à jour l'état courant du compteur depuis sa mesure la plus récente.

    À appeler dans une transaction, compteur verrouillé. Rend (crédits en attente,
    commande relais en attente, nouvelles alertes).
    """
    reported_relay = RelayCommand.ON if payload["relay_status"] else RelayCommand.OFF
    # Le compteur rapporte son solde local ; on y ajoute les recharges appliquées
    # côté serveur qu'il n'a pas encore confirmées (sinon elles seraient écrasées ici).
    credits = pending_credits(meter, acked_ids)
    credit_kwh = sum((recharge.energy_kwh for recharge in credits), Decimal("0"))
    meter.voltage_v = payload["voltage"]
    meter.current_a = payload["current"]
    meter.power_w = payload["power"]
    meter.energy_kwh = payload["energy_consumed"]
    meter.balance_kwh = Decimal(str(payload["balance_kwh"])) + credit_kwh
    meter.signal_gsm = payload["signal_strength"]
    meter.device_status = payload["device_status"]
    meter.firmware_version = payload["firmware_version"]
    meter.save()
    # Coupure / rétablissement automatique selon le solde et la commande de l'abonné
    apply_relay_rule(meter)
    pending_command = meter.relay_commands.filter(status=RelayCommand.PENDING).first()
    if pending_command and pending_command.requested_state == reported_relay:
        pending_command.status = RelayCommand.APPLIED
        pending_command.acknowledged_at = timezone.now()
        pending_command.save(update_fields=["status", "acknowledged_at"])
        pending_command = None
    # Détection d'anomalies sur les données reçues
    new_alerts = detect_anomalies(meter, payload)
    return credits, pending_command, new_alerts


def device_reply(meter: Meter, reported_relay, pending_command, credits, command_ref) -> dict:
    """Partie commune des réponses au compteur : ordre de relais et crédits à intégrer."""
    relay_command = None
    # Ordre renvoyé au compteur dès que son relais diffère de l'état voulu.
    if reported_relay is not None and meter.relay_status != reported_relay:
        if pending_command and pending_command.requested_state == meter.relay_status:
            relay_command = {"command_id": str(pending_command.id), "desired_state": meter.relay_status, "reason": "commande_abonne"}
        else:
            relay_command = {"command_id": f"auto-{command_ref}", "desired_state": meter.relay_status, "reason": "regle_solde"}
    credit_kwh = sum((recharge.energy_kwh for recharge in credits), Decimal("0"))
    return {
        "relay_command": relay_command,
        # Crédits à intégrer au solde local, à accuser ensuite par `credit_acks` (une fois par id).
        "credits": [{"id": recharge.id, "energy_kwh": float(recharge.energy_kwh)} for recharge in credits],
        "credit_kwh": float(credit_kwh),
        "balance_kwh": float(meter.balance_kwh),
    }
