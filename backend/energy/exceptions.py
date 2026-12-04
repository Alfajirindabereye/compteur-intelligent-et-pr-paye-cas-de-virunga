"""Erreurs de l'API : toujours du JSON, toujours un ``detail`` lisible, jamais de fuite interne.

- Erreur prévue (validation, droits, 404…) : format DRF, complété d'un ``detail`` qui
  reprend le premier message de champ (le client affiche ``detail`` ou le champ fautif).
- Base momentanément indisponible ou verrouillée : 503, le client peut réessayer.
- Toute autre exception : 500 avec un message générique ; la trace complète va dans
  le journal serveur, pas dans la réponse.
Dans tous les cas, la transaction en cours est annulée (``set_rollback``) : une
requête en échec n'écrit rien à moitié.
"""
import logging

from django.db import DatabaseError, OperationalError
from django.http import JsonResponse
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler
from rest_framework.views import set_rollback

logger = logging.getLogger("energy.api")

SERVER_ERROR_DETAIL = "Erreur interne du serveur. L'incident est enregistré ; réessayez dans un instant."
UNAVAILABLE_DETAIL = "Service momentanément indisponible, réessayez dans un instant."


def _first_message(data):
    if isinstance(data, str):
        return data
    if isinstance(data, list):
        for item in data:
            message = _first_message(item)
            if message:
                return message
    if isinstance(data, dict):
        for key in ("non_field_errors", *data.keys()):
            if key in data:
                message = _first_message(data[key])
                if message:
                    return message
    return ""


def api_exception_handler(exc, context):
    response = drf_exception_handler(exc, context)
    if response is not None:
        if isinstance(response.data, dict) and "detail" not in response.data:
            message = _first_message(response.data)
            if message:
                response.data["detail"] = str(message)
        elif isinstance(response.data, list):
            response.data = {"detail": str(_first_message(response.data)), "errors": response.data}
        return response

    view = context.get("view")
    view_name = type(view).__name__ if view is not None else "?"
    set_rollback()
    if isinstance(exc, (OperationalError, DatabaseError)):
        logger.warning("Base de données indisponible (%s) : %s", view_name, exc)
        return Response({"detail": UNAVAILABLE_DETAIL, "code": "unavailable"}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
    logger.exception("Erreur non prévue dans %s", view_name, exc_info=exc)
    return Response({"detail": SERVER_ERROR_DETAIL, "code": "server_error"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


def _is_api(request) -> bool:
    return request.path.startswith("/api/")


def api_not_found(request, exception=None):
    """404 hors des vues DRF (route d'API inconnue) : JSON pour l'API, page simple sinon."""
    if _is_api(request):
        return JsonResponse({"detail": "Ressource introuvable.", "code": "not_found"}, status=404)
    from django.views.defaults import page_not_found

    return page_not_found(request, exception)


def api_server_error(request):
    """500 hors des vues DRF (webhooks, fichiers) : JSON pour l'API, page simple sinon."""
    if _is_api(request):
        return JsonResponse({"detail": SERVER_ERROR_DETAIL, "code": "server_error"}, status=500)
    from django.views.defaults import server_error

    return server_error(request)
