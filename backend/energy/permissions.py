"""Permissions de l'API : un seul endroit pour décider « qui a le droit ».

Trois rôles, portés par la revendication ``domain_role`` du jeton d'accès :

- ``administrateur`` : compte Django ``is_staff`` connecté par ``/api/auth/admin/login/``
  (l'authentification retire déjà ``is_staff`` à un jeton qui n'a pas ce rôle) ;
- ``abonné`` : compte technique ``meter-<id>`` rattaché à un compteur ;
- ``revendeur`` : compte rattaché à une fiche ``Reseller``.

Un jeton d'un rôle n'ouvre jamais l'espace d'un autre, même si le compte existe des
deux côtés. Le compteur (ou la fiche revendeur) trouvé est gardé sur la requête :
les vues le relisent par ``require_subscriber_meter`` / ``require_reseller`` sans
seconde requête en base.
"""
from rest_framework.permissions import BasePermission

from .accounts import ROLE_ADMIN, ROLE_RESELLER, ROLE_SUBSCRIBER, reseller_for_request, subscriber_meter_for_request


def token_role(request) -> str | None:
    """Rôle inscrit dans le jeton d'accès, ``None`` hors jeton (tests, outils internes)."""
    claims = request.auth if isinstance(request.auth, dict) else None
    return claims.get("domain_role") if claims else None


def _role_allows(request, role: str) -> bool:
    current = token_role(request)
    return current is None or current == role


class IsAdministrator(BasePermission):
    message = "Accès administrateur requis."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.is_staff and _role_allows(request, ROLE_ADMIN))


class IsSubscriber(BasePermission):
    message = "Aucun compteur n'est associé à cet abonné."

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated and _role_allows(request, ROLE_SUBSCRIBER)):
            return False
        return subscriber_meter_for_request(request) is not None


class IsReseller(BasePermission):
    message = "Espace réservé aux revendeurs Virunga."

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated and _role_allows(request, ROLE_RESELLER)):
            return False
        return reseller_for_request(request) is not None
