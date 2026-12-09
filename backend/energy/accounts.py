"""Comptes abonnés et revendeurs : code secret haché, verrouillage, sessions révocables.

Règles :
- le compte abonné est CRÉÉ avec le code compteur à 20 chiffres (preuve de
  possession du compteur), puis on se connecte avec **nom + prénom + code
  secret** ;
- le code secret fait 8 caractères et mélange lettres, chiffres et au moins un
  signe (comme un mot de passe de messagerie) ; il est haché avec le hacheur de
  Django (PBKDF2), jamais stocké en clair ;
- 5 codes erronés consécutifs verrouillent le compte 15 minutes (abonné comme
  revendeur, connexion comme paiement) ;
- chaque refresh token est enregistré (``AuthSession``) et n'est accepté qu'une
  fois : la rotation l'invalide, la déconnexion le révoque ;
- « Se souvenir de moi » (décoché par défaut) prolonge la session à 30 jours (cookie
  HTTP-only) ; sinon le cookie disparaît à la fermeture du navigateur ;
- connexion refusée : toujours « Identifiants incorrects. », que le compte existe ou non
  (un nom inconnu est compté et bloqué de la même façon, dans le cache) ;
- ``Subscriber`` est la source de vérité du profil ; les champs
  ``Meter.subscriber_*`` n'en sont qu'une copie, écrite UNIQUEMENT ici.
"""
import re
import secrets
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import timedelta

import hashlib

import jwt
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from .authentication import jwt_secret
from .models import AuthSession, Meter, Reseller, Subscriber

ACCESS_TOKEN_TTL = timedelta(hours=8)
# Session « Rester connecté » (par défaut) : 30 jours sans ressaisir le code.
REFRESH_TOKEN_TTL = timedelta(days=30)
# Ordinateur partagé (case décochée) : session courte, cookie effacé à la fermeture du navigateur.
SHORT_REFRESH_TOKEN_TTL = timedelta(hours=12)
# Deux demandes de rafraîchissement quasi simultanées (deux onglets, double montage
# React en développement) présentent le même refresh token : dans ce court délai,
# ce n'est pas un vol, on émet simplement une nouvelle paire.
ROTATION_GRACE = timedelta(seconds=30)

ROLE_SUBSCRIBER = "abonné"
ROLE_RESELLER = "revendeur"
ROLE_ADMIN = "administrateur"

MAX_SECRET_ATTEMPTS = 5
SECRET_LOCK_DURATION = timedelta(minutes=15)
SECRET_LENGTH = 8

NO_METER_DETAIL = "Aucun compteur n'est associé à cet abonné."


# ---------------------------------------------------------------------------
# Code secret (8 caractères : lettres + chiffres + signe)
# ---------------------------------------------------------------------------
def secret_code_problems(code: str, names: tuple[str, ...] = ()) -> list[str]:
    """Liste des règles non respectées (vide = code acceptable à la création)."""
    code = str(code or "")
    problems = []
    if len(code) != SECRET_LENGTH:
        problems.append(f"Le code secret doit contenir exactement {SECRET_LENGTH} caractères.")
    if any(char.isspace() for char in code):
        problems.append("Le code secret ne doit pas contenir d'espace.")
    if not any(char.isalpha() for char in code):
        problems.append("Ajoutez au moins une lettre.")
    if not any(char.isdigit() for char in code):
        problems.append("Ajoutez au moins un chiffre.")
    if not any(not char.isalnum() and not char.isspace() for char in code):
        problems.append("Ajoutez au moins un signe (@ # $ % & * ! ? …).")
    # Le début d'un nom (4 lettres et plus) dans le code le rend facile à deviner.
    lowered = normalize_name(code).replace(" ", "")
    parts = [part for name in names for part in normalize_name(name).split() if len(part) >= 4]
    if any(part[:4] in lowered for part in parts):
        problems.append("Le code secret ne doit pas contenir votre nom ou prénom.")
    return problems


def set_secret(account, code: str) -> None:
    account.secret_hash = make_password(code)
    account.failed_secret_attempts = 0
    account.secret_locked_until = None


@dataclass
class SecretCheck:
    ok: bool
    locked: bool = False
    not_set: bool = False
    remaining: int = MAX_SECRET_ATTEMPTS
    retry_after: int = 0  # secondes avant la fin du verrouillage


def verify_secret(account, code: str) -> SecretCheck:
    """Vérifie le code secret en tenant le compteur d'échecs (ligne verrouillée en base).

    Fonctionne pour ``Subscriber`` comme pour ``Reseller`` (mêmes champs).
    """
    now = timezone.now()
    model = type(account)
    with transaction.atomic():
        row = model.objects.select_for_update().get(pk=account.pk)
        if row.secret_locked_until and row.secret_locked_until > now:
            return SecretCheck(ok=False, locked=True, remaining=0,
                               retry_after=int((row.secret_locked_until - now).total_seconds()) + 1)
        if not row.secret_hash:
            return SecretCheck(ok=False, not_set=True)
        if check_password(str(code), row.secret_hash):
            if row.failed_secret_attempts or row.secret_locked_until:
                row.failed_secret_attempts = 0
                row.secret_locked_until = None
                row.save(update_fields=["failed_secret_attempts", "secret_locked_until", "updated_at"])
            return SecretCheck(ok=True)
        row.failed_secret_attempts += 1
        if row.failed_secret_attempts >= MAX_SECRET_ATTEMPTS:
            row.failed_secret_attempts = 0
            row.secret_locked_until = now + SECRET_LOCK_DURATION
            row.save(update_fields=["failed_secret_attempts", "secret_locked_until", "updated_at"])
            return SecretCheck(ok=False, locked=True, remaining=0,
                               retry_after=int(SECRET_LOCK_DURATION.total_seconds()))
        row.save(update_fields=["failed_secret_attempts", "updated_at"])
        return SecretCheck(ok=False, remaining=MAX_SECRET_ATTEMPTS - row.failed_secret_attempts)


LOGIN_FAILED_DETAIL = "Identifiants incorrects."


def unknown_identity_check(identity: str) -> SecretCheck:
    """Échec pour une identité INCONNUE (nom ou code compteur), compté comme un vrai compte.

    Sans cela, un nom inconnu ne serait jamais bloqué et trahirait qu'il n'existe pas.
    Compteur dans le cache (Redis en production, partagé entre processus), 15 min.
    """
    key = "vse:unknown-login:" + hashlib.sha256(identity.encode()).hexdigest()[:32]
    lock_seconds = int(SECRET_LOCK_DURATION.total_seconds())
    try:
        failures = cache.incr(key)
    except ValueError:
        cache.set(key, 1, lock_seconds)
        failures = 1
    if failures >= MAX_SECRET_ATTEMPTS:
        if failures == MAX_SECRET_ATTEMPTS:
            cache.touch(key, lock_seconds)  # le blocage dure 15 min à partir du 5e échec
        return SecretCheck(ok=False, locked=True, remaining=0, retry_after=lock_seconds)
    return SecretCheck(ok=False, remaining=MAX_SECRET_ATTEMPTS - failures)


def secret_failure_payload(check: SecretCheck, context: str = "login") -> tuple[dict, int]:
    """Réponse (corps, statut HTTP) pour un code refusé.

    Connexion : message neutre, sans nombre d'essais restants (il dirait que le compte
    existe). Paiement (abonné déjà connecté) : le nombre d'essais restants reste affiché.
    """
    minutes = max(1, -(-check.retry_after // 60))
    if check.locked:
        return ({"detail": f"Trop d'essais. Réessayez dans {minutes} min.",
                 "code": "secret_locked", "retry_after": check.retry_after}, 423)
    if check.not_set and context != "login":
        return ({"detail": "Ce compte n'a pas encore de code secret.", "code": "secret_not_set"}, 401)
    if context == "login":
        return ({"detail": LOGIN_FAILED_DETAIL, "code": "secret_invalid"}, 401)
    plural = "s" if check.remaining > 1 else ""
    return ({"detail": f"Code secret incorrect. Il vous reste {check.remaining} essai{plural} "
                       f"avant un blocage de {int(SECRET_LOCK_DURATION.total_seconds() // 60)} minutes.",
             "code": "secret_invalid", "remaining_attempts": check.remaining}, 401)


# ---------------------------------------------------------------------------
# Recherche par nom + prénom
# ---------------------------------------------------------------------------
def normalize_name(value: str) -> str:
    """« Kâmbale-Mumbere » -> « kambale mumbere » (accents, casse, tirets, espaces)."""
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(char for char in text if not unicodedata.combining(char)).lower()
    text = re.sub(r"[\s\-_'’.]+", " ", text)
    return text.strip()


def name_key(last_name: str, first_name: str) -> str:
    return f"{normalize_name(last_name)}|{normalize_name(first_name)}"


def authenticate_by_name(model, last_name: str, first_name: str, code: str):
    """Retrouve le compte (abonné ou revendeur) par nom + prénom + code secret.

    Deux personnes peuvent porter le même nom : chaque homonyme est essayé, et
    c'est le code secret qui désigne le bon compte (l'inscription refuse deux
    homonymes avec le même code). Retourne ``(compte | None, SecretCheck)``.
    """
    key = name_key(last_name, first_name)
    candidates = list(model.objects.filter(name_key=key).order_by("pk"))
    if not candidates:
        return None, unknown_identity_check(f"{model.__name__}|{key}")
    # Un homonyme dont le code correspond l'emporte, sans pénaliser les autres.
    now = timezone.now()
    for account in candidates:
        locked = account.secret_locked_until and account.secret_locked_until > now
        if not locked and account.secret_hash and check_password(str(code), account.secret_hash):
            return account, verify_secret(account, code)
    # Aucun code ne correspond : l'échec est compté sur chaque homonyme.
    checks = [verify_secret(account, code) for account in candidates]
    if len(candidates) == 1:
        return candidates[0], checks[0]
    worst = min(checks, key=lambda check: (not check.locked, check.remaining))
    return None, worst


def secret_already_used_by_homonym(model, key: str, code: str, exclude_pk=None) -> bool:
    """Vrai si un homonyme utilise déjà ce code (sinon la connexion serait ambiguë)."""
    query = model.objects.filter(name_key=key).exclude(secret_hash="")
    if exclude_pk is not None:
        query = query.exclude(pk=exclude_pk)
    return any(check_password(str(code), account.secret_hash) for account in query)


# ---------------------------------------------------------------------------
# Profil abonné (source unique : Subscriber)
# ---------------------------------------------------------------------------
def compose_address(avenue: str = "", parcel_number: str = "", locality: str = "", city: str = "",
                    landmark: str = "") -> str:
    street = " ".join(part for part in (avenue and f"Av. {avenue}", parcel_number and f"n° {parcel_number}") if part)
    address = ", ".join(part for part in (street, locality, city) if part)
    if landmark:
        address = f"{address} (repère : {landmark})" if address else f"Repère : {landmark}"
    return address[:255]


def subscriber_for(meter: Meter) -> Subscriber | None:
    return Subscriber.objects.filter(meter=meter).first()


def sync_meter_identity(subscriber: Subscriber) -> None:
    """Recopie le profil sur le compteur (lu par les alertes et les reçus)."""
    meter = subscriber.meter
    meter.subscriber_first_name = subscriber.first_name
    meter.subscriber_last_name = " ".join(part for part in (subscriber.last_name, subscriber.middle_name) if part)[:80]
    meter.subscriber_email = subscriber.email
    meter.subscriber_phone = subscriber.whatsapp_phone
    meter.subscriber_address = subscriber.address
    # Sans « updated_at » : ce champ sert de heartbeat (check_heartbeats) ; un
    # changement de profil ne doit pas faire passer le compteur pour actif.
    meter.save(update_fields=["subscriber_first_name", "subscriber_last_name", "subscriber_email",
                              "subscriber_phone", "subscriber_address"])


def subscriber_payload(meter: Meter) -> dict:
    """Profil abonné renvoyé au client (identité + coordonnées de contact)."""
    profile = subscriber_for(meter)
    if profile is None:
        return {"first_name": meter.subscriber_first_name, "last_name": meter.subscriber_last_name,
                "middle_name": "", "meter_id": meter.meter_id, "meter_code": meter.subscriber_code or "",
                "email": meter.subscriber_email, "phone": meter.subscriber_phone, "phone_2": "",
                "address": meter.subscriber_address}
    return {
        "first_name": profile.first_name, "last_name": profile.last_name, "middle_name": profile.middle_name,
        "meter_id": meter.meter_id, "meter_code": profile.meter_code,
        "email": profile.email, "phone": profile.whatsapp_phone, "phone_2": profile.whatsapp_phone_2,
        "responsible_1_name": profile.responsible_1_name, "responsible_2_name": profile.responsible_2_name,
        "address": profile.address, "city": profile.city, "locality": profile.locality,
        "avenue": profile.avenue, "parcel_number": profile.parcel_number, "landmark": profile.landmark,
    }


def subscriber_user(meter: Meter):
    """Compte Django technique de l'abonné (``meter-<id>``), rattaché au compteur."""
    username = f"meter-{meter.meter_id}"[:150]
    user, _ = get_user_model().objects.get_or_create(username=username)
    profile = subscriber_for(meter)
    first = profile.first_name if profile else meter.subscriber_first_name
    last = profile.last_name if profile else meter.subscriber_last_name
    if user.first_name != first or user.last_name != last or user.has_usable_password():
        user.first_name, user.last_name = first, last
        user.set_unusable_password()
        user.save(update_fields=["first_name", "last_name", "password"])
    if meter.owner_open_id != user.username:
        meter.owner_open_id = user.username
        meter.save(update_fields=["owner_open_id"])
    return user


_UNSET = object()


def subscriber_meter_for_request(request) -> Meter | None:
    """Compteur de l'abonné connecté (lu une seule fois par requête), ``None`` s'il n'y en a pas."""
    cached = getattr(request, "_vse_subscriber_meter", _UNSET)
    if cached is _UNSET:
        user = getattr(request, "user", None)
        cached = None
        if user is not None and user.is_authenticated:
            cached = Meter.objects.select_related("sector").filter(owner_open_id=user.username).first()
        request._vse_subscriber_meter = cached
    return cached


def require_subscriber_meter(request) -> Meter:
    """Compteur de l'abonné connecté, ou 403 uniforme (garde commune à toutes les vues abonné)."""
    meter = subscriber_meter_for_request(request)
    if meter is None:
        raise PermissionDenied(NO_METER_DETAIL)
    return meter


# ---------------------------------------------------------------------------
# Revendeurs
# ---------------------------------------------------------------------------
RESELLER_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # sans 0/O ni 1/I (lecture au téléphone)


def new_reseller_code() -> str:
    while True:
        code = "REV-" + "".join(secrets.choice(RESELLER_CODE_ALPHABET) for _ in range(6))
        if not Reseller.objects.filter(reseller_code=code).exists():
            return code


def reseller_user(reseller: Reseller):
    user, created = get_user_model().objects.get_or_create(username=reseller.username)
    if created or user.has_usable_password() or user.first_name != reseller.first_name:
        user.first_name, user.last_name = reseller.first_name, reseller.last_name
        user.set_unusable_password()
        user.save(update_fields=["first_name", "last_name", "password"])
    return user


def reseller_for_request(request) -> Reseller | None:
    """Fiche du revendeur connecté (lue une seule fois par requête), ``None`` sinon."""
    cached = getattr(request, "_vse_reseller", _UNSET)
    if cached is _UNSET:
        user = getattr(request, "user", None)
        cached = None
        if user is not None and user.is_authenticated:
            cached = Reseller.objects.filter(username=user.username).first()
        request._vse_reseller = cached
    return cached


def require_reseller(request) -> Reseller:
    reseller = reseller_for_request(request)
    if reseller is None:
        raise PermissionDenied("Espace réservé aux revendeurs Virunga.")
    return reseller


# ---------------------------------------------------------------------------
# Sessions JWT (abonné et revendeur)
# ---------------------------------------------------------------------------
class SessionError(Exception):
    pass


def refresh_ttl(remember: bool) -> timedelta:
    return REFRESH_TOKEN_TTL if remember else SHORT_REFRESH_TOKEN_TTL


def issue_session_tokens(username: str, role: str, remember: bool = True, claims: dict | None = None) -> tuple[str, str]:
    now = timezone.now()
    access = jwt.encode(
        {"sub": username, "domain_role": role, **(claims or {}),
         "jti": str(uuid.uuid4()), "iat": now, "exp": now + ACCESS_TOKEN_TTL},
        jwt_secret(), algorithm="HS256",
    )
    jti = str(uuid.uuid4())
    expires = now + refresh_ttl(remember)
    AuthSession.objects.create(jti=jti, username=username, expires_at=expires)
    refresh = jwt.encode(
        {"sub": username, "typ": "refresh", "role": role, "rmb": bool(remember),
         "jti": jti, "iat": now, "exp": expires},
        jwt_secret(), algorithm="HS256",
    )
    return access, refresh


def issue_admin_session(user) -> tuple[str, str]:
    """Personnel : jeton d'accès + refresh token (cookie HTTP-only de session, 12 h au plus)."""
    return issue_session_tokens(user.username, ROLE_ADMIN, remember=False)


def rotate_admin_refresh_token(token: str):
    """Personnel : consomme le refresh token et renvoie (user, access, refresh)."""
    payload = _consume_refresh(token, ROLE_ADMIN)
    user = get_user_model().objects.filter(username=payload.get("sub", "")).first()
    if user is None or not user.is_active or not user.is_staff:
        raise SessionError("Session expirée ou révoquée : reconnectez-vous.")
    access, refresh = issue_admin_session(user)
    return user, access, refresh


def issue_admin_token(user) -> str:
    """Jeton d'accès administrateur (8 h, sans refresh : l'administrateur se reconnecte)."""
    now = timezone.now()
    return jwt.encode(
        {"sub": user.username, "domain_role": ROLE_ADMIN, "jti": str(uuid.uuid4()), "iat": now, "exp": now + ACCESS_TOKEN_TTL},
        jwt_secret(), algorithm="HS256",
    )


def issue_subscriber_tokens(user, meter: Meter, remember: bool = True) -> tuple[str, str]:
    return issue_session_tokens(user.username, ROLE_SUBSCRIBER, remember, {"meter_id": meter.meter_id})


def issue_reseller_tokens(reseller: Reseller, remember: bool = True) -> tuple[str, str]:
    return issue_session_tokens(reseller.username, ROLE_RESELLER, remember, {"reseller_code": reseller.reseller_code})


def _decode_refresh(token: str, verify_exp: bool = True) -> dict:
    try:
        payload = jwt.decode(token, jwt_secret(), algorithms=["HS256"], options={"verify_exp": verify_exp})
    except jwt.PyJWTError as exc:
        raise SessionError("Refresh token invalide ou expiré.") from exc
    if payload.get("typ") != "refresh" or not payload.get("jti"):
        raise SessionError("Token non autorisé pour le rafraîchissement.")
    return payload


def _consume_refresh(token: str, role: str) -> dict:
    """Consomme un refresh token (usage unique) et renvoie sa charge utile.

    Un token déjà consommé hors du délai de grâce, ou révoqué par la
    déconnexion, est refusé ; une réutilisation suspecte révoque toutes les
    sessions du compte.
    """
    payload = _decode_refresh(token)
    if payload.get("role", ROLE_SUBSCRIBER) != role:
        raise SessionError("Session d'un autre espace : reconnectez-vous.")
    now = timezone.now()
    username = payload.get("sub", "")
    consumed = AuthSession.objects.filter(jti=payload["jti"], revoked_at__isnull=True).update(
        revoked_at=now, revoked_reason=AuthSession.REASON_ROTATION)
    if not consumed:
        session = AuthSession.objects.filter(jti=payload["jti"]).first()
        in_grace = (session is not None and session.revoked_reason == AuthSession.REASON_ROTATION
                    and session.revoked_at and now - session.revoked_at <= ROTATION_GRACE)
        if not in_grace:
            if session is not None and session.revoked_reason == AuthSession.REASON_ROTATION:
                # Réutilisation tardive d'un token déjà échangé : vol probable.
                AuthSession.objects.filter(username=username, revoked_at__isnull=True).update(
                    revoked_at=now, revoked_reason=AuthSession.REASON_REUSE)
            raise SessionError("Session expirée ou révoquée : reconnectez-vous.")
    return payload


def rotate_refresh_token(token: str):
    """Abonné : consomme le refresh token et renvoie (user, meter, access, refresh, remember)."""
    payload = _consume_refresh(token, ROLE_SUBSCRIBER)
    username = payload.get("sub", "")
    remember = bool(payload.get("rmb", True))
    meter = Meter.objects.filter(owner_open_id=username).first()
    user = get_user_model().objects.filter(username=username).first()
    if meter is None or user is None:
        raise SessionError("Compte abonné introuvable.")
    access, refresh = issue_subscriber_tokens(user, meter, remember)
    return user, meter, access, refresh, remember


def rotate_reseller_refresh_token(token: str):
    """Revendeur : consomme le refresh token et renvoie (reseller, access, refresh, remember)."""
    payload = _consume_refresh(token, ROLE_RESELLER)
    remember = bool(payload.get("rmb", True))
    reseller = Reseller.objects.filter(username=payload.get("sub", "")).first()
    if reseller is None:
        raise SessionError("Compte revendeur introuvable.")
    access, refresh = issue_reseller_tokens(reseller, remember)
    return reseller, access, refresh, remember


def revoke_all_sessions(username: str) -> None:
    """Code secret changé : toutes les sessions ouvertes du compte sont fermées."""
    AuthSession.objects.filter(username=username, revoked_at__isnull=True).update(
        revoked_at=timezone.now(), revoked_reason=AuthSession.REASON_LOGOUT)


def revoke_refresh_token(token: str) -> None:
    """Déconnexion : le refresh token présenté ne pourra plus jamais servir."""
    try:
        payload = _decode_refresh(token, verify_exp=False)
    except SessionError:
        return
    AuthSession.objects.filter(jti=payload["jti"], revoked_at__isnull=True).update(
        revoked_at=timezone.now(), revoked_reason=AuthSession.REASON_LOGOUT)
