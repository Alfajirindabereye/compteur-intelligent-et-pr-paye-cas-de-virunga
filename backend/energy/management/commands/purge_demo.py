"""Supprime les données de démonstration avant l'ouverture aux vrais clients.

Les migrations créent un abonné (ALFAJIRI, compteur VSF-DEMO-*) et un revendeur
(KAHINDO) dont les codes secrets sont publics : ils ne doivent JAMAIS exister
sur un serveur de production.

    python manage.py purge_demo            # affiche ce qui serait supprimé
    python manage.py purge_demo --confirm  # supprime réellement
"""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction

from energy.models import AuthSession, ManualToken, Meter, Recharge, Reseller, ResellerSale


def demo_inventory():
    meters = Meter.objects.filter(is_demo=True)
    resellers = Reseller.objects.filter(is_demo=True)
    sales = ResellerSale.objects.filter(meter__in=meters) | ResellerSale.objects.filter(reseller__in=resellers)
    usernames = [m.owner_open_id for m in meters if m.owner_open_id] + [r.username for r in resellers]
    return meters, resellers, sales, usernames


class Command(BaseCommand):
    help = "Supprime les comptes et compteurs de démonstration (is_demo=True)."

    def add_arguments(self, parser):
        parser.add_argument("--confirm", action="store_true", help="Effectuer réellement la suppression.")

    def handle(self, *args, **options):
        meters, resellers, sales, usernames = demo_inventory()
        self.stdout.write(
            f"Compteurs de démonstration : {meters.count()} ({', '.join(meters.values_list('meter_id', flat=True)) or '—'})\n"
            f"Revendeurs de démonstration : {resellers.count()}\n"
            f"Ventes de démonstration : {sales.count()}"
        )
        if not options["confirm"]:
            self.stdout.write(self.style.WARNING("Aucune suppression : relancez avec --confirm."))
            return
        with transaction.atomic():
            # Ordre imposé par les clés étrangères protégées (PROTECT) : ventes, puis
            # historique financier (recharges, tokens), puis revendeurs et compteurs.
            sales.delete()
            Recharge.objects.filter(meter__in=meters).delete()
            ManualToken.objects.filter(meter__in=meters).delete()
            resellers.delete()
            meters.delete()  # abonné, télémétrie, alertes, commandes, plans… en cascade
            AuthSession.objects.filter(username__in=usernames).delete()
            get_user_model().objects.filter(username__in=usernames, is_staff=False).delete()
        self.stdout.write(self.style.SUCCESS("Données de démonstration supprimées."))
