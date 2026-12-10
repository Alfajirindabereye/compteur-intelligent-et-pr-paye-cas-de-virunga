import importlib.util
import os
import secrets
import warnings

from django.core.exceptions import ImproperlyConfigured
from pathlib import Path
from urllib.parse import urlparse

BASE_DIR = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------------------
# Mini-lecteur de .env (stdlib uniquement). Aucun secret n'est stocké en dur :
# les clés sensibles (DeepSeek, HMAC IoT, paiements…) vivent dans backend/.env,
# ignoré par Git (cf. .gitignore).
# ---------------------------------------------------------------------------
def _load_dotenv(path):
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip().strip("'\""))

# Chargé AVANT toute lecture d'environnement : sinon DJANGO_SECRET_KEY,
# DJANGO_DEBUG et DJANGO_ALLOWED_HOSTS placés dans .env seraient ignorés.
_load_dotenv(BASE_DIR / ".env")

DEBUG = os.getenv("DJANGO_DEBUG", "false").lower() == "true"
TESTING = os.getenv("DJANGO_TESTING") == "true"
# Production = ni DEBUG ni tests : la configuration doit alors être explicite.
PRODUCTION = not DEBUG and not TESTING
ALLOWED_HOSTS = [host.strip() for host in os.getenv("DJANGO_ALLOWED_HOSTS", "" if PRODUCTION else "*").split(",") if host.strip()]
if PRODUCTION and (not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS):
    if os.getenv("DJANGO_ALLOW_ANY_HOST") != "true":
        warnings.warn("DJANGO_ALLOWED_HOSTS n'est pas défini : seul l'accès local est autorisé.", stacklevel=1)
        ALLOWED_HOSTS = ["127.0.0.1", "localhost"]
# Tests : tous les hôtes, comme en développement, même quand le .env du poste limite
# DJANGO_ALLOWED_HOSTS (tunnel, nom de domaine) : les résultats ne dépendent pas du poste.
if TESTING:
    ALLOWED_HOSTS = ["*"]
# Le contrôle de santé de Docker appelle http://127.0.0.1:8000 depuis le conteneur même :
# sans ces hôtes, il recevait 400 et le conteneur restait « unhealthy ». Le port 8000 n'est
# pas publié (seul le reverse-proxy y accède, avec l'en-tête Host du vrai domaine).
for _internal in ("127.0.0.1", "localhost"):
    if "*" not in ALLOWED_HOSTS and _internal not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(_internal)
CSRF_TRUSTED_ORIGINS = [o.strip() for o in os.getenv("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()]

# Derrière un reverse-proxy TLS (Nginx), `request.is_secure()` doit refléter le
# schéma d'origine : sinon le cookie de reconnexion serait posé sans `Secure` en
# production. Sans proxy, l'en-tête n'est jamais renseigné et rien ne change.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY") or os.getenv("JWT_SECRET") or ""
if not SECRET_KEY:
    if DEBUG or TESTING:
        SECRET_KEY = "development-only-change-me"  # noqa: S105 — jamais en production (refus ci-dessous)
    elif os.getenv("DJANGO_REQUIRE_SECRET_KEY", "true").lower() == "true":
        # En production, une clé absente ou faible permettrait de forger des JWT : on refuse de démarrer.
        raise ImproperlyConfigured("DJANGO_SECRET_KEY doit être défini en production (au moins 50 caractères aléatoires).")
    else:
        SECRET_KEY = secrets.token_urlsafe(48)
        warnings.warn("DJANGO_SECRET_KEY n'est pas défini : clé aléatoire éphémère utilisée (sessions perdues à chaque redémarrage).", stacklevel=1)
if PRODUCTION and len(SECRET_KEY) < 32:
    raise ImproperlyConfigured("DJANGO_SECRET_KEY est trop courte pour la production (32 caractères minimum).")

# --- HTTPS (activé derrière le reverse-proxy TLS de production : DJANGO_HTTPS=true) ---
HTTPS = os.getenv("DJANGO_HTTPS", "false").lower() == "true"
SESSION_COOKIE_SECURE = HTTPS
CSRF_COOKIE_SECURE = HTTPS
SECURE_SSL_REDIRECT = HTTPS and os.getenv("DJANGO_SSL_REDIRECT", "true").lower() == "true"
SECURE_HSTS_SECONDS = int(os.getenv("DJANGO_HSTS_SECONDS", "31536000")) if HTTPS else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = HTTPS
# Hors docker-compose, DJANGO_CSRF_TRUSTED_ORIGINS est facile à oublier : en HTTPS, l'origine
# est alors déduite des noms de domaine de DJANGO_ALLOWED_HOSTS (sinon le back-office refuse
# toute connexion). Une valeur explicite reste prioritaire.
if HTTPS and not CSRF_TRUSTED_ORIGINS:
    CSRF_TRUSTED_ORIGINS = [f"https://{host.lstrip('.')}" for host in ALLOWED_HOSTS
                            if host not in ("*", "127.0.0.1", "localhost")]
# Le contrôle de santé de Docker interroge http://127.0.0.1:8000 en direct (sans le proxy
# TLS) : redirigé vers https://127.0.0.1, il échouait et le conteneur passait « unhealthy ».
SECURE_REDIRECT_EXEMPT = [r"^api/health/$"]
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

# --- Back-office Django (seul usage des sessions Django) ---
# Adresse du back-office, tapée à la main (aucun lien ne la publie). Défaut « gestion/ ».
# En production, choisir un chemin propre à l'installation : ADMIN_URL_PATH=/<chemin>/ .
def _admin_url_path(raw):
    import re
    value = (raw or "").strip().strip("/")
    if not value:
        return "gestion/"
    if not re.fullmatch(r"[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*", value):
        raise ImproperlyConfigured("ADMIN_URL_PATH : lettres, chiffres, « - », « _ » et « / » seulement.")
    if value.split("/")[0].lower() in {"api", "ws", "static", "admin", "revendeur", "robots.txt", "sitemap.xml"}:
        raise ImproperlyConfigured(f"ADMIN_URL_PATH « {value} » est réservé par l'application.")
    return f"{value}/"


ADMIN_URL_PATH = _admin_url_path(os.getenv("ADMIN_URL_PATH"))
# Déconnexion après inactivité : la session expire 30 min après la DERNIÈRE requête
# (SESSION_SAVE_EVERY_REQUEST la prolonge à chaque page ouverte), et à la fermeture du navigateur.
ADMIN_IDLE_SECONDS = int(os.getenv("ADMIN_IDLE_SECONDS", str(30 * 60)))
SESSION_COOKIE_AGE = ADMIN_IDLE_SECONDS
SESSION_SAVE_EVERY_REQUEST = True
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"

# --- Comptes administrateur (Django) ---
# Verrouillage 15 min après 5 mots de passe faux (API et /gestion/) : energy/security.py.
AUTHENTICATION_BACKENDS = ["energy.security.LockoutModelBackend"]
# Mots de passe administrateur : 12 caractères minimum, ni courants, ni proches de l'identifiant,
# ni entièrement numériques (appliqué par createsuperuser et le changement de mot de passe).
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
# Documentation interactive de l'API (/api/docs/, /api/schema/) : ouverte en développement,
# fermée en production sauf choix explicite (elle décrit toute la surface d'attaque).
API_DOCS_PUBLIC = os.getenv("DJANGO_API_DOCS", "true" if not PRODUCTION else "false").lower() == "true"

# --- Agent IA DeepSeek (endpoint OpenAI-compatible) ---
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
# « deepseek-v4-flash-vision-exp » est un nom retiré (encore accepté, mais redirigé) : nom courant par défaut.
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-flash")
DEEPSEEK_TIMEOUT = float(os.getenv("DEEPSEEK_TIMEOUT", "30"))
# Coût estimé affiché dans l'administration (US$ par million de tokens, à ajuster au tarif
# DeepSeek en vigueur) et limite de questions par utilisateur et par jour (0 = sans limite).
DEEPSEEK_PRICE_INPUT_USD_PER_M = os.getenv("DEEPSEEK_PRICE_INPUT_USD_PER_M", "0.28")
DEEPSEEK_PRICE_OUTPUT_USD_PER_M = os.getenv("DEEPSEEK_PRICE_OUTPUT_USD_PER_M", "0.42")
ASSISTANT_DAILY_LIMIT = int(os.getenv("ASSISTANT_DAILY_LIMIT", "100"))
# Contact donné par l'assistant (« appelez … ») ; vide = « un agent ou votre revendeur agréé ».
VSE_SUPPORT_CONTACT = os.getenv("VSE_SUPPORT_CONTACT", "")

# --- Notifications e-mail : SMTP Gmail par défaut (mot de passe d'application Google) ---
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
EMAIL_HOST = os.getenv("EMAIL_HOST", "smtp.gmail.com")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "true").lower() == "true"
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_TIMEOUT = 15
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "") or EMAIL_HOST_USER or "no-reply@virunga-smart-energy.demo"

INSTALLED_APPS = [
    # Développement seulement (requirements-dev.txt) : en tête de liste, `manage.py runserver`
    # sert l'ASGI (HTTP + WebSocket /ws/telemetry/). La production lance uvicorn (Dockerfile).
    *(["daphne"] if importlib.util.find_spec("daphne") else []),
    # Back-office d'exploitation (/gestion/) : secteurs, compteurs, abonnés, historiques.
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "channels",
    "energy",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # CSP, Permissions-Policy, pas de cache des réponses de l'API.
    "energy.security.SecurityHeadersMiddleware",
    # Fichiers statiques (styles du back-office) servis par l'application, en production aussi.
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
ASGI_APPLICATION = "config.asgi.application"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": [
            "django.template.context_processors.request",
            "django.contrib.auth.context_processors.auth",
            "django.contrib.messages.context_processors.messages",
        ]},
    }
]

# Base de données : PostgreSQL en production (DATABASE_URL=postgres://…),
# SQLite uniquement en développement local.
DATABASE_URL = os.getenv("DATABASE_URL", "")
# Tests sur PostgreSQL (facultatif) : DJANGO_TEST_DATABASE_URL=postgres://… fait tourner
# toute la suite sur une vraie base PostgreSQL (Django crée puis détruit « test_<nom> »).
# Sans cette variable, les tests restent sur SQLite en mémoire.
TEST_DATABASE_URL = os.getenv("DJANGO_TEST_DATABASE_URL", "") if TESTING else ""
if TEST_DATABASE_URL:
    if urlparse(TEST_DATABASE_URL).scheme not in ("postgres", "postgresql"):
        raise ImproperlyConfigured("DJANGO_TEST_DATABASE_URL doit être une adresse postgres://…")
    DATABASE_URL = TEST_DATABASE_URL
parsed = urlparse(DATABASE_URL) if DATABASE_URL else None

if TESTING:
    # Tests uniquement : hachage rapide des PIN (PBKDF2 réel en dev et en production).
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
if TESTING and not TEST_DATABASE_URL:
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
elif parsed and parsed.scheme in ("postgres", "postgresql"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": (parsed.path or "/").lstrip("/"),
            "USER": parsed.username or "",
            "PASSWORD": parsed.password or "",
            "HOST": parsed.hostname or "",
            "PORT": parsed.port or "",
            # Serveur ASGI (Daphne) : les connexions persistantes (CONN_MAX_AGE > 0) fuient, une
            # par fil d'exécution, jusqu'à « too many clients » (constaté : 62 % de mesures en 503
            # sous 200 compteurs). Pool de connexions borné à la place : une requête attend une
            # connexion libre (au plus `timeout` s) au lieu de saturer PostgreSQL.
            "CONN_MAX_AGE": 0,
            "OPTIONS": {
                "connect_timeout": 10,
                "pool": {
                    "min_size": int(os.getenv("DATABASE_POOL_MIN_SIZE", "2")),
                    "max_size": int(os.getenv("DATABASE_POOL_MAX_SIZE", "10")),
                    "timeout": int(os.getenv("DATABASE_POOL_TIMEOUT", "10")),
                },
            },
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
            # SQLite en développement (PostgreSQL en production) :
            # - timeout élevé pour absorber les écritures concurrentes (simulateur + API) ;
            # - transactions IMMEDIATE : le verrou d'écriture est pris dès le début de la
            #   transaction. SQLite ignore select_for_update() ; sans ce mode, deux
            #   transactions pouvaient lire le même état puis écrire chacune le sien ;
            # - journal WAL : les lectures ne bloquent plus les écritures, et une coupure
            #   de courant pendant une écriture ne corrompt pas la base ;
            # - clés étrangères vérifiées par SQLite (activées par Django, rappelées ici).
            "OPTIONS": {
                "timeout": 20,
                "transaction_mode": "IMMEDIATE",
                "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL; PRAGMA foreign_keys=ON;",
            },
        }
    }

LANGUAGE_CODE = "fr-fr"
TIME_ZONE = "Africa/Lubumbashi"  # Goma / Rutshuru (UTC+2)
USE_I18N = True
USE_TZ = True
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
# Image Docker : « collectstatic » à la construction (fichiers compressés + noms versionnés).
# Poste de développement (même sans DEBUG) : si collectstatic n'a pas été lancé, WhiteNoise
# sert directement les fichiers des applications et le manifeste n'est pas exigé (sinon la
# page de connexion du back-office répondait 500).
STATIC_COLLECTED = (STATIC_ROOT / "staticfiles.json").exists()
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage" if STATIC_COLLECTED and not TESTING
                    else "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
WHITENOISE_USE_FINDERS = not STATIC_COLLECTED
# Pièces jointes des revendeurs (documents de commerce, photos d'emplacement).
# Dossier PRIVÉ : jamais servi en direct, uniquement via l'API administrateur.
MEDIA_ROOT = Path(os.getenv("VIRUNGA_MEDIA_ROOT", str(BASE_DIR / "media")))
MEDIA_URL = "/media-prive/"
DATA_UPLOAD_MAX_MEMORY_SIZE = 12 * 1024 * 1024
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Temps réel : Redis dès qu'il est configuré (indispensable avec plusieurs processus
# ou serveurs) ; mémoire locale seulement pour un processus unique en développement.
REDIS_URL = os.getenv("REDIS_URL", "")
if REDIS_URL and not TESTING:
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels_redis.core.RedisChannelLayer", "CONFIG": {"hosts": [REDIS_URL]}}}
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": REDIS_URL}}
else:
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
    if PRODUCTION:
        warnings.warn("REDIS_URL n'est pas défini : temps réel et limites d'essais limités à un seul processus.", stacklevel=1)

# Journalisation : erreurs et événements de sécurité/paiement sur la sortie standard
# (collectés par Docker / systemd), niveau réglable par DJANGO_LOG_LEVEL.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"standard": {"format": "%(asctime)s %(levelname)s %(name)s [%(process)d] : %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "standard"}},
    "root": {"handlers": ["console"], "level": os.getenv("DJANGO_LOG_LEVEL", "INFO")},
    "loggers": {
        "django.request": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        "django.security": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        "daphne": {"handlers": ["console"], "level": "WARNING", "propagate": False},
    },
}

REST_FRAMEWORK = {
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    # JWT seulement pour l'API : la session du back-office /gestion/ n'ouvre jamais l'API
    # (SessionAuthentication ouvrirait une seconde porte sans contrôle du rôle ni CSRF de l'API).
    "DEFAULT_AUTHENTICATION_CLASSES": ["energy.authentication.VirungaJWTAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    # JSON seulement : l'interface HTML « navigable » de DRF n'est utile qu'en développement.
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"]
    + ([] if PRODUCTION else ["rest_framework.renderers.BrowsableAPIRenderer"]),
    # Réponses d'erreur uniformes (JSON + « detail »), transaction annulée, 500 journalisé.
    "EXCEPTION_HANDLER": "energy.exceptions.api_exception_handler",
    # Frein aux essais de mots de passe sur la connexion administrateur.
    # Connexion abonné : 10 essais/min par adresse IP, EN PLUS du verrouillage du compte
    # après 5 PIN faux (accounts.verify_pin).
    "DEFAULT_THROTTLE_RATES": {
        "admin_login": "10/min",
        "notification_test": "5/min",
        "subscriber_register": "10/min",
        "subscriber_login": "10/min",
        "reseller_register": "10/min",
        "reseller_login": "10/min",
        "token_refresh": "30/min",
        # « Code oublié » : demande de lien et choix du nouveau code.
        "code_reset": "5/hour",
        # Coûteux ou sensibles : assistant IA (appel DeepSeek) et ouverture de paiement.
        "assistant": "20/min",
        "payment_initiate": "10/min",
        # Espace revendeur : vérification d'un code compteur et vente (frein à l'énumération
        # des compteurs et aux ventes en rafale depuis une session volée).
        "reseller_lookup": "30/min",
        "reseller_sale": "20/min",
    },
}


# Documentation OpenAPI 3 générée depuis le code (phase 3 du cahier des charges).
SPECTACULAR_SETTINGS = {
    "TITLE": "Virunga Smart Energy — API",
    "DESCRIPTION": "API du prototype académique de compteur prépayé (TFC). "
                   "Authentification : JWT Bearer ; télémétrie : HTTPS POST signé HMAC-SHA256.",
    "VERSION": __import__("energy.version", fromlist=["__version__"]).__version__,
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
}

# Chaque route est documentée (energy/openapi.py) : les avertissements drf-spectacular
# restent actifs pour signaler une future route non documentée. Le préchargement HSTS
# est un engagement volontaire auprès des navigateurs, à décider avec l'exploitant.
SILENCED_SYSTEM_CHECKS = ["security.W021"]
