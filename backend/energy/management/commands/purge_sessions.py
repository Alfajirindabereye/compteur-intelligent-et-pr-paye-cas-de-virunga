"""Supprime les sessions (refresh tokens) expirées de la table ``AuthSession``.

Chaque connexion et chaque rafraîchissement ajoute une ligne. Une session révoquée
reste utile jusqu'à son expiration (détection d'un refresh token volé puis rejoué) ;
après, elle ne sert plus à rien. Sans purge, la table grossit indéfiniment.

    python manage.py purge_sessions            # supprime les sessions expirées
    python manage.py purge_sessions --dry-run  # affiche seulement le nombre
"""
from django.core.management.base import BaseCommand
from django.utils import timezone

from energy.models import AuthSession


def expired_sessions(now=None):
    return AuthSession.objects.filter(expires_at__lt=now or timezone.now())


class Command(BaseCommand):
    help = "Supprime les sessions (refresh tokens) expirées."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Compter sans supprimer.")

    def handle(self, *args, **options):
        sessions = expired_sessions()
        if options["dry_run"]:
            self.stdout.write(f"{sessions.count()} session(s) expirée(s) à supprimer.")
            return
        deleted, _ = sessions.delete()
        self.stdout.write(self.style.SUCCESS(f"{deleted} session(s) expirée(s) supprimée(s)."))
