"""Tâche de fond périodique : seuils de crédit (15/10/5/3/1 %) et compteurs hors ligne.

À planifier toutes les 5 minutes (cron en production, Planificateur de tâches sous
Windows) :

    python manage.py alert_sweep

La voie principale reste événementielle : chaque télémétrie reçue déclenche
``detect_anomalies`` puis l'envoi WhatsApp/e-mail dans un fil séparé. Ce balayage
est le filet de sécurité des compteurs SILENCIEUX (recharge appliquée, plafond
modifié, liaison coupée) : sans lui, un seuil franchi sans nouvelle télémétrie ne
serait jamais notifié.

Elle déclare aussi HORS LIGNE les compteurs muets depuis plus de 2 min : sans elle,
cette détection n'avait lieu qu'à l'arrivée d'une télémétrie ou à l'ouverture d'un
tableau de bord, donc jamais si plus aucun compteur n'émettait.

Enfin, elle fait EXPIRER les commandes de relais restées en cours au-delà de leur délai
de validité (24 h) : un compteur injoignable ne les recevra plus, l'abonné en est averti.

Elle relit aussi les recharges en ligne restées « en attente » (paiement abandonné) : PawaPay
est réinterrogé après 15 min ; sans confirmation au bout de 24 h, la recharge est classée
échouée (``payments.sweep_pending_recharges`` ; jamais de crédit sans le prestataire).

Sortie : un JSON d'une ligne (compteurs examinés, alertes créées, messages
notifiés) — lisible directement dans un journal de planificateur.
"""
import json

from django.core.management.base import BaseCommand

from energy.payments import sweep_pending_recharges
from energy.relay_commands import expire_overdue
from energy.services import check_heartbeats, notify_telemetry_refresh, sweep_credit_alerts


class Command(BaseCommand):
    help = "Réévalue les seuils de crédit, notifie les franchissements et repère les compteurs hors ligne."

    def handle(self, *args, **options):
        offline = check_heartbeats(force=True)
        summary = sweep_credit_alerts()
        summary["meters_gone_offline"] = [meter.meter_id for meter in offline]
        expired = expire_overdue()
        summary["relay_commands_expired"] = len(expired)
        for meter in {alert.meter for alert in expired}:
            notify_telemetry_refresh(meter)  # le tableau de bord ouvert affiche l'expiration
        summary["pending_recharges"] = sweep_pending_recharges()
        self.stdout.write(json.dumps(summary, ensure_ascii=False))
