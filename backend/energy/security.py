"""Protections transverses : verrouillage des comptes administrateur, en-têtes HTTP.

1. ``LockoutModelBackend`` : 5 mots de passe faux pour un même compte administrateur
   le bloquent 15 minutes, quelle que soit l'adresse IP (la limite par IP de l'API ne
   suffit pas contre une attaque répartie). Il protège les DEUX portes d'entrée :
   ``POST /api/auth/admin/login/`` et la page de connexion du back-office ``/gestion/``
   (toutes deux passent par ``django.contrib.auth.authenticate``). Compteur dans le cache
   (Redis en production, partagé entre processus).

2. ``SecurityHeadersMiddleware`` : Content-Security-Policy (aucun script étranger ni
   en ligne ne peut s'exécuter, ce qui neutralise une injection XSS éventuelle),
   Permissions-Policy, et aucune mise en cache des réponses de l'API (données
   personnelles, jetons). Les espaces d'administration (``/admin`` React, back-office
   ``ADMIN_URL_PATH``) et l'API portent ``X-Robots-Tag: noindex, nofollow``.
"""
from __future__ import annotations

import hashlib

from django.conf import settings
from django.contrib.auth.backends import ModelBackend
from django.core.cache import cache
from django.core.exceptions import PermissionDenied

MAX_ADMIN_FAILURES = 5
ADMIN_LOCK_SECONDS = 15 * 60


def _key(username: str) -> str:
    digest = hashlib.sha256((username or "").strip().lower().encode()).hexdigest()[:32]
    return f"vse:admin-login-failures:{digest}"


def admin_lock_remaining(username: str) -> int:
    """Nombre d'essais encore permis (0 = compte bloqué)."""
    return max(0, MAX_ADMIN_FAILURES - int(cache.get(_key(username), 0)))


def record_admin_failure(username: str) -> None:
    key = _key(username)
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 1, ADMIN_LOCK_SECONDS)
    else:
        cache.touch(key, ADMIN_LOCK_SECONDS)


def reset_admin_failures(username: str) -> None:
    cache.delete(_key(username))


class LockoutModelBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None, **kwargs):
        if username is None:
            username = kwargs.get("username", "")
        if admin_lock_remaining(username) == 0:
            # PermissionDenied arrête la chaîne des backends : le mot de passe n'est même pas testé.
            raise PermissionDenied("Compte temporairement bloqué après plusieurs essais.")
        user = super().authenticate(request, username=username, password=password, **kwargs)
        if user is None:
            record_admin_failure(username)
        else:
            reset_admin_failures(username)
        return user


# Interface React : scripts et styles servis par l'application uniquement. Les styles en
# ligne restent permis (bibliothèques de graphiques et de notifications) : ils ne peuvent
# pas exécuter de code. Images : https (illustrations des actualités), data: et blob:
# (aperçu des photos avant envoi).
CONTENT_SECURITY_POLICY = "; ".join((
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob: https:",
    "font-src 'self' data:",
    "connect-src 'self' {websocket}",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
))
PERMISSIONS_POLICY = "camera=(), microphone=(), payment=(), usb=(), geolocation=(self)"
# Swagger UI (drf-spectacular) charge ses scripts depuis un CDN et un script en ligne.
CSP_EXEMPT_PREFIXES = ("/api/docs/",)


class SecurityHeadersMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        path = request.path
        if not path.startswith(CSP_EXEMPT_PREFIXES):
            # Socket temps réel du même site, écrit en toutes lettres (anciens Safari : 'self'
            # ne couvrait pas ws:// / wss://). ws:// seulement hors HTTPS.
            host = request.get_host()
            websocket = f"wss://{host}" if request.is_secure() else f"ws://{host} wss://{host}"
            response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY.format(websocket=websocket))
        response.headers.setdefault("Permissions-Policy", PERMISSIONS_POLICY)
        if path.startswith("/api/") and "Cache-Control" not in response.headers:
            response.headers["Cache-Control"] = "no-store"
        if is_private_path(path):
            response.headers["X-Robots-Tag"] = "noindex, nofollow"
        return response


def is_private_path(path: str) -> bool:
    """Espaces jamais indexés : API, administration React, back-office Django."""
    return (
        path.startswith("/api/")
        or path == "/admin"
        or path.startswith("/admin/")
        or path.startswith(f"/{settings.ADMIN_URL_PATH}")
    )
