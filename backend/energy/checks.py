"""Contrôle de mise en production : aucun compte de démonstration ne doit subsister."""

from django.core.checks import Error, Tags, register
from django.core.checks import Warning as CheckWarning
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


@register(Tags.security, deploy=True)
def https_and_secrets(app_configs, **kwargs):
    """HTTPS obligatoire en production et clés distinctes selon l'usage."""
    import os

    from django.conf import settings

    errors = []
    if not settings.DEBUG and not getattr(settings, "HTTPS", False):
        errors.append(Error(
            "HTTPS n'est pas activé : mots de passe, codes secrets et jetons circuleraient en clair.",
            hint="Placer un reverse-proxy TLS devant l'application et définir DJANGO_HTTPS=true.",
            id="energy.E002",
        ))
    iot = os.getenv("VIRUNGA_IOT_HMAC_SECRET", "")
    shared = [name for name in ("VIRUNGA_TOKEN_SECRET", "JWT_SECRET", "DJANGO_SECRET_KEY") if iot and os.getenv(name, "") == iot]
    if shared:
        errors.append(Error(
            f"La clé IoT (présente dans chaque compteur) est réutilisée pour : {', '.join(shared)}.",
            hint="Générer une clé différente par usage (python -c \"import secrets;print(secrets.token_urlsafe(48))\").",
            id="energy.E003",
        ))
    if iot and len(iot) < 32:
        errors.append(Error("VIRUNGA_IOT_HMAC_SECRET est trop courte (32 caractères minimum).", id="energy.E004"))
    return errors


@register(Tags.security, deploy=True)
def meters_have_own_key(app_configs, **kwargs):
    """Chaque compteur réel doit avoir sa propre clé (sinon un boîtier peut usurper les autres)."""
    from energy.models import Meter

    try:
        shared = list(Meter.objects.filter(hmac_secret="", is_demo=False).values_list("meter_id", flat=True)[:5])
    except DatabaseError:
        return []
    if not shared:
        return []
    return [CheckWarning(
        f"Compteur(s) sans clé propre, signant avec la clé commune : {', '.join(shared)}…",
        hint="python manage.py provision_meter_key --meter <id> puis programmer la clé dans le firmware.",
        id="energy.W001",
    )]
