"""Clé HMAC propre à un compteur (identification forte de chaque équipement).

Sans clé propre, tous les compteurs signent avec la clé commune VIRUNGA_IOT_HMAC_SECRET :
un seul boîtier démonté permettrait d'envoyer des mesures AU NOM de n'importe quel
autre. Avec une clé propre, le serveur n'accepte pour ce compteur QUE sa clé : la
clé commune est refusée pour lui.

    python manage.py provision_meter_key --meter VSF-0001            # crée la clé si absente
    python manage.py provision_meter_key --meter VSF-0001 --rotate   # remplace la clé
    python manage.py provision_meter_key --missing                   # compteurs réels sans clé

La clé n'est affichée qu'UNE fois, pour être programmée dans le firmware du boîtier
(au moment de l'installation). Le simulateur lit la clé en base : rien à faire pour lui.
"""
import secrets

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from energy.models import Meter

KEY_BYTES = 36  # 48 caractères en base64 url


class Command(BaseCommand):
    help = "Génère (ou remplace) la clé HMAC propre d'un compteur, à programmer dans son firmware."

    def add_arguments(self, parser):
        parser.add_argument("--meter", help="Identifiant du compteur (meter_id).")
        parser.add_argument("--rotate", action="store_true", help="Remplacer la clé existante.")
        parser.add_argument("--missing", action="store_true", help="Lister les compteurs réels sans clé propre.")

    def handle(self, *args, **options):
        if options["missing"]:
            meters = list(Meter.objects.filter(hmac_secret="", is_demo=False).values_list("meter_id", flat=True))
            self.stdout.write("\n".join(meters) if meters else "Tous les compteurs réels ont une clé propre.")
            return
        if not options["meter"]:
            raise CommandError("Indiquez --meter <identifiant> (ou --missing).")
        with transaction.atomic():
            meter = Meter.objects.select_for_update().filter(meter_id=options["meter"]).first()
            if meter is None:
                raise CommandError(f"Compteur inconnu : {options['meter']}.")
            if meter.hmac_secret and not options["rotate"]:
                raise CommandError("Ce compteur a déjà une clé propre : --rotate pour la remplacer "
                                   "(l'ancienne cessera aussitôt d'être acceptée).")
            key = secrets.token_urlsafe(KEY_BYTES)
            Meter.objects.filter(pk=meter.pk).update(hmac_secret=key)
        self.stdout.write(self.style.SUCCESS(f"Clé propre du compteur {meter.meter_id} (à programmer dans son firmware, "
                                             "elle ne sera plus affichée) :"))
        self.stdout.write(key)
