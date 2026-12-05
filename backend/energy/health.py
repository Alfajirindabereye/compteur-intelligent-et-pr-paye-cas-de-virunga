"""Point de contrôle d'exploitation : /api/health/.

Utilisé par l'hébergeur (Docker healthcheck, supervision) pour savoir si
l'application répond ET si la base de données est joignable. Ne révèle
aucune donnée d'abonné ni de configuration secrète.
"""

import os
from datetime import timedelta

from django.db import connection
from django.utils import timezone
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .pagination import paginate
from .permissions import IsAdministrator

from .version import __version__ as VERSION


def _realtime_status() -> str:
    """Redis (temps réel, limites d'essais partagées) : « ok », « indisponible » ou « local »
    (pas de Redis : un seul processus, acceptable en développement seulement)."""
    url = os.getenv("REDIS_URL", "")
    if not url:
        return "local"
    try:
        import redis

        redis.Redis.from_url(url, socket_connect_timeout=2, socket_timeout=2).ping()
        return "ok"
    except Exception:  # Redis arrêté ou injoignable : l'hébergeur doit le savoir
        return "indisponible"


class HealthView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        database = "ok"
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
        except Exception:  # base injoignable : l'hébergeur doit le savoir
            database = "indisponible"
        realtime = _realtime_status()
        healthy = database == "ok" and realtime != "indisponible"
        return Response(
            {"status": "ok" if healthy else "degrade", "database": database, "realtime": realtime,
             "version": VERSION, "time": timezone.now()},
            status=200 if healthy else 503,
        )


class AdminNotificationLogView(APIView):
    """Journal des envois (e-mail, SMS, WhatsApp) pour l'exploitation : réservé aux administrateurs."""

    permission_classes = [IsAdministrator]

    def get(self, request):
        from .models import NotificationLog
        from .notifications import configured_channels

        logs = NotificationLog.objects.select_related("meter", "reseller")
        status_filter = request.query_params.get("status", "").upper()
        if status_filter in (NotificationLog.STATUS_SENT, NotificationLog.STATUS_FAILED):
            logs = logs.filter(status=status_filter)
        page_rows, page = paginate(request, logs.order_by("-created_at", "-id"), default_size=100)
        since = timezone.now() - timedelta(days=1)
        last_day = NotificationLog.objects.filter(created_at__gte=since)
        return Response({
            "channels": configured_channels(),
            "last24h": {"sent": last_day.filter(status="SENT").count(), "failed": last_day.filter(status="FAILED").count()},
            "logs": [{
                "id": log.id, "created_at": log.created_at, "purpose": log.purpose, "channel": log.channel,
                "provider": log.provider, "recipient": log.recipient, "status": log.status,
                "provider_message_id": log.provider_message_id, "error": log.error, "attempts": log.attempts,
                "delivery_status": log.delivery_status, "delivery_error": log.delivery_error,
                "meter": log.meter_id, "reseller": log.reseller.business_name if log.reseller_id else "",
            } for log in page_rows],
            "pagination": page,
        })
