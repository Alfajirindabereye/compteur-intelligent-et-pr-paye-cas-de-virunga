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

Sortie : un JSON d'une ligne (compteurs examinés, alertes créées, messages
notifiés) — lisible directement dans un journal de planificateur.
"""
import json

from django.core.management.base import BaseCommand

from energy.services import check_heartbeats, sweep_credit_alerts


class Command(BaseCommand):
    help = "Réévalue les seuils de crédit, notifie les franchissements et repère les compteurs hors ligne."

    def handle(self, *args, **options):
        offline = check_heartbeats(force=True)
        summary = sweep_credit_alerts()
        summary["meters_gone_offline"] = [meter.meter_id for meter in offline]
        self.stdout.write(json.dumps(summary, ensure_ascii=False))
