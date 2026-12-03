"""Tâche de fond périodique : surveillance du seuil de crédit (15/10/5/3/1 %).

À planifier toutes les 5 minutes (cron en production, Planificateur de tâches sous
Windows) :

    python manage.py alert_sweep

La voie principale reste événementielle : chaque télémétrie reçue déclenche
``detect_anomalies`` puis l'envoi WhatsApp/e-mail dans un fil séparé. Ce balayage
est le filet de sécurité des compteurs SILENCIEUX (recharge appliquée, plafond
modifié, liaison coupée) : sans lui, un seuil franchi sans nouvelle télémétrie ne
serait jamais notifié.

Sortie : un JSON d'une ligne (compteurs examinés, alertes créées, messages
notifiés) — lisible directement dans un journal de planificateur.
"""
import json

from django.core.management.base import BaseCommand

from energy.services import sweep_credit_alerts


class Command(BaseCommand):
    help = "Réévalue les seuils de crédit de tous les compteurs et notifie les franchissements."

    def handle(self, *args, **options):
        summary = sweep_credit_alerts()
        self.stdout.write(json.dumps(summary, ensure_ascii=False))
