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
        "Des comptes de démonstration (données fictives, marquées is_demo) existent dans la base.",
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
    if not settings.DEBUG and "*" in settings.ALLOWED_HOSTS:
        errors.append(CheckWarning(
            "Tous les noms d'hôte sont acceptés (DJANGO_ALLOW_ANY_HOST=true ou « * ») : un en-tête Host "
            "forgé pourrait fausser les liens envoyés (code oublié, reçus).",
            hint="Retirer DJANGO_ALLOW_ANY_HOST et lister le domaine dans DJANGO_ALLOWED_HOSTS.",
            id="energy.W007",
        ))
    pawapay = os.getenv("PAWAPAY_API_TOKEN") or os.getenv("PAWAPAY_SANDBOX_TOKEN", "")
    if not settings.DEBUG and pawapay and os.getenv("PAWAPAY_VERIFY_CALLBACK") != "true":
        errors.append(CheckWarning(
            "PAWAPAY_VERIFY_CALLBACK n'est pas activé : l'intégrité (Content-Digest) des retours PawaPay "
            "n'est pas vérifiée (le crédit reste confirmé directement auprès de PawaPay).",
            hint="PAWAPAY_VERIFY_CALLBACK=true, avec les retours signés activés dans le tableau de bord PawaPay.",
            id="energy.W008",
        ))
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


@register(Tags.compatibility, deploy=True)
def production_infrastructure(app_configs, **kwargs):
    """Hébergement : base PostgreSQL, Redis, domaine réel, origine HTTPS, prestataires en mode réel."""
    import os

    from django.conf import settings

    if settings.DEBUG:
        return []
    problems = []
    if settings.DATABASES["default"]["ENGINE"].endswith("sqlite3"):
        problems.append(Error(
            "La base de données est SQLite : réservée au développement (un seul écrivain, pas de sauvegarde à chaud).",
            hint="Définir DATABASE_URL=postgres://… (docker-compose le fait pour vous).", id="energy.E005"))
    workers = int(os.getenv("WEB_CONCURRENCY", "1") or 1)
    if workers > 1 and not os.getenv("REDIS_URL"):
        problems.append(Error(
            f"WEB_CONCURRENCY={workers} sans REDIS_URL : chaque processus aurait ses propres verrouillages "
            "(5 essais par processus au lieu de 5 au total) et ses propres WebSocket (signaux perdus).",
            hint="REDIS_URL=redis://redis:6379/0 (service « redis » de docker-compose), ou WEB_CONCURRENCY=1.", id="energy.E007"))
    database = settings.DATABASES["default"]
    pool = (database.get("OPTIONS") or {}).get("pool")
    if isinstance(pool, dict):
        needed = workers * int(pool.get("max_size", 0)) + 10  # + balayage, sauvegarde, administration
        if needed > int(os.getenv("POSTGRES_MAX_CONNECTIONS", "100")):
            problems.append(CheckWarning(
                f"{workers} processus × {pool.get('max_size')} connexions (+ tâches de fond) = {needed} : au-delà des "
                f"{os.getenv('POSTGRES_MAX_CONNECTIONS', '100')} connexions de PostgreSQL, des requêtes échoueront.",
                hint="Réduire DATABASE_POOL_MAX_SIZE ou WEB_CONCURRENCY (ou augmenter max_connections et POSTGRES_MAX_CONNECTIONS).",
                id="energy.W006"))
    if not os.getenv("REDIS_URL"):
        problems.append(CheckWarning(
            "REDIS_URL n'est pas défini : temps réel et limites d'essais ne fonctionnent que dans un seul processus.",
            hint="REDIS_URL=redis://redis:6379/0 (service « redis » de docker-compose).", id="energy.W002"))
    domains = [host for host in settings.ALLOWED_HOSTS if host not in ("127.0.0.1", "localhost", "*")]
    if not domains:
        problems.append(Error(
            "Aucun nom de domaine dans DJANGO_ALLOWED_HOSTS : le site refusera les visiteurs.",
            hint="VSE_DOMAIN=compteur.exemple.cd dans le fichier .env à la racine (docker-compose).", id="energy.E006"))
    elif getattr(settings, "HTTPS", False) and not settings.CSRF_TRUSTED_ORIGINS:
        problems.append(CheckWarning(
            "DJANGO_CSRF_TRUSTED_ORIGINS est vide : la connexion au back-office (ADMIN_URL_PATH) sera refusée en HTTPS.",
            hint=f"DJANGO_CSRF_TRUSTED_ORIGINS=https://{domains[0]}", id="energy.W003"))
    # Seuls les moyens de paiement CONFIGURÉS sont jugés : sans clé, un fournisseur est
    # simplement désactivé (503), ce n'est pas un « mode test ».
    pawapay_token = os.getenv("PAWAPAY_API_TOKEN") or os.getenv("PAWAPAY_SANDBOX_TOKEN", "")
    flutterwave_key = os.getenv("FLUTTERWAVE_SECRET_KEY", "")
    if not pawapay_token and not flutterwave_key:
        problems.append(CheckWarning(
            "Aucun moyen de paiement configuré : les recharges en ligne répondront 503 (seuls les revendeurs et les tokens manuels fonctionnent).",
            hint="PAWAPAY_API_TOKEN (+ PAWAPAY_ENV=production) et/ou FLUTTERWAVE_SECRET_KEY dans backend/.env.", id="energy.W005"))
    elif ((pawapay_token and os.getenv("PAWAPAY_ENV", "sandbox") != "production")
          or flutterwave_key.startswith("FLWSECK_TEST")):
        problems.append(CheckWarning(
            "Paiements en mode test (bac à sable PawaPay et/ou clé Flutterwave de test) : aucun argent réel n'est encaissé.",
            hint="PAWAPAY_ENV=production + jeton de production ; clé Flutterwave FLWSECK- (sans _TEST).", id="energy.W004"))
    return problems

