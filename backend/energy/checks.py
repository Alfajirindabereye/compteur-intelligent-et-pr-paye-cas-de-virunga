"""Contrôle de mise en production : aucun compte de démonstration ne doit subsister."""

from django.core.checks import Error, Tags, register
from django.db import DatabaseError


@register(Tags.security, deploy=True)
def demo_accounts_absent(app_configs, **kwargs):
    from energy.models import Meter, Reseller

    try:
        present = Meter.objects.filter(is_demo=True).exists() or Reseller.objects.filter(is_demo=True).exists()
    except DatabaseError:  # base pas encore migrée : rien à contrôler
        return []
    if not present:
        return []
    return [Error(
        "Des comptes de démonstration (codes secrets publics) existent dans la base.",
        hint="Exécuter « python manage.py purge_demo --confirm » avant l'ouverture au public.",
        id="energy.E001",
    )]
