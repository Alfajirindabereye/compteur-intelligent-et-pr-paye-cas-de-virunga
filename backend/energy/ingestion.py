"""Ingestion de la télémétrie : enregistrement d'une mesure et mise à jour de l'état courant.

Utilisé par ``/api/iot/telemetry`` (mesure en direct) et ``/api/iot/telemetry/batch``
(mesures gardées pendant une coupure). La signature HMAC et la validation sont faites
avant, dans la vue ; ces fonctions s'exécutent dans une transaction, compteur verrouillé.
"""
from decimal import Decimal

from django.utils import timezone

from .models import Meter, RelayCommand, Telemetry
from .services import (apply_relay_rule, credit_token_sequences, detect_anomalies, mark_command_sent, pending_credits,
                       relay_off_reason, settle_relay_command)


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


def is_newest(meter: Meter, payload: dict, last_known) -> bool:
    """Vrai si la mesure est plus récente que tout ce qui est connu (état courant à jour)."""
    return last_known is None or payload["device_timestamp"] > last_known


def apply_live_state(meter: Meter, payload: dict, acked_ids, command_acks=(), command_received=()) -> tuple:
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
    # Commande en cours : exécutée (accusé ou relais constaté), expirée, reçue, ou échouée.
    # AVANT la règle du relais : une coupure qui vient d'expirer ne doit plus être imposée.
    pending_command, failure = settle_relay_command(meter, reported_relay, command_acks, command_received)
    # Coupure / rétablissement automatique selon le solde et la commande de l'abonné
    apply_relay_rule(meter)
    # Détection d'anomalies sur les données reçues
    new_alerts = detect_anomalies(meter, payload)
    if failure is not None:
        new_alerts = [*new_alerts, failure]
    return credits, pending_command, new_alerts


def device_reply(meter: Meter, reported_relay, pending_command, credits, command_ref, keypad_acks=()) -> dict:
    """Partie commune des réponses au compteur : ordre de relais et crédits à intégrer."""
    relay_command = None
    # Ordre renvoyé au compteur dès que son relais diffère de l'état voulu.
    if reported_relay is not None and meter.relay_status != reported_relay:
        if pending_command and pending_command.requested_state == meter.relay_status:
            relay_command = {"command_id": str(pending_command.uuid), "desired_state": meter.relay_status, "reason": "commande_abonne"}
            mark_command_sent(pending_command)  # statut SENT, nombre de transmissions, historique
        else:
            # Raison précise : un isolement demandé par l'abonné ne doit pas être levé par le compteur
            # lui-même après un crédit saisi au clavier (seul le solde épuisé le permet).
            isolated = meter.relay_status == RelayCommand.OFF and relay_off_reason(meter) == "ISOLEMENT_ABONNE"
            relay_command = {"command_id": f"auto-{command_ref}", "desired_state": meter.relay_status,
                             "reason": "isolement_abonne" if isolated else "regle_solde"}
    credit_kwh = sum((recharge.energy_kwh for recharge in credits), Decimal("0"))
    sequences = credit_token_sequences(credits)
    credit_items = []
    for recharge in credits:
        item = {"id": recharge.id, "energy_kwh": float(recharge.energy_kwh)}
        if recharge.id in sequences:
            item["token_sequence"] = sequences[recharge.id]  # même crédit qu'un code à 20 chiffres
        credit_items.append(item)
    return {
        "relay_command": relay_command,
        # Crédits à intégrer au solde local, à accuser ensuite par `credit_acks` (une fois par id).
        "credits": credit_items,
        # Codes saisis au clavier bien reçus : le compteur cesse de les répéter.
        "keypad_acks": list(keypad_acks),
        "credit_kwh": float(credit_kwh),
        "balance_kwh": float(meter.balance_kwh),
        # Heure du serveur : le compteur recale son horloge (une horloge dérivée de plus de
        # 10 min ferait refuser toutes ses mesures).
        "server_time": timezone.now().isoformat(),
    }
