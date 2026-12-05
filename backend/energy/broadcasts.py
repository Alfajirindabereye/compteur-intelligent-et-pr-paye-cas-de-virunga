"""Messages de diffusion : coupures programmées, maintenance, informations.

Parcours exigé par le cahier des charges (rôle administrateur) :
1. l'administrateur saisit une information brute (« coupure Himbi samedi
   8 h-12 h, remplacement transformateur ») ;
2. l'agent IA rédige un avis clair pour les abonnés (DeepSeek si une clé est
   configurée, sinon modèle de rédaction local — le moteur utilisé est
   enregistré, jamais masqué) ;
3. l'administrateur relit, corrige si besoin, puis publie ;
4. les abonnés du secteur visé (ou de tout le réseau) voient l'avis publié.

L'IA ne publie jamais seule : un brouillon reste invisible côté abonné.
"""

from __future__ import annotations

import logging
import os

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .accounts import require_subscriber_meter
from .models import Broadcast, Sector
from .pagination import paginate
from .permissions import IsAdministrator, IsSubscriber
from .services import deepseek_chat

logger = logging.getLogger(__name__)

MONTHS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
          "septembre", "octobre", "novembre", "décembre"]
WEEKDAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
KIND_LABELS = dict(Broadcast.KIND_CHOICES)


def _when(moment) -> str:
    local = timezone.localtime(moment)
    return f"{WEEKDAYS[local.weekday()]} {local.day} {MONTHS[local.month - 1]} à {local.hour} h {local.minute:02d}".replace(" h 00", " h")


def _period(starts_at, ends_at) -> str:
    if starts_at and ends_at:
        return f"du {_when(starts_at)} au {_when(ends_at)}"
    if starts_at:
        return f"à partir du {_when(starts_at)}"
    if ends_at:
        return f"jusqu'au {_when(ends_at)}"
    return ""


def template_draft(kind: str, raw: str, zone: str, starts_at, ends_at) -> tuple[str, str]:
    """Rédaction locale (sans réseau) : reprend uniquement les faits fournis."""
    period = _period(starts_at, ends_at)
    detail = raw.strip().rstrip(".")
    if kind == Broadcast.KIND_OUTAGE:
        title = f"Coupure programmée — {zone}"
        lines = [
            f"Chers abonnés de {zone},",
            f"une coupure programmée de l'électricité aura lieu {period}." if period else
            "une coupure programmée de l'électricité est prévue.",
            f"Motif : {detail}.",
            "Votre crédit prépayé n'est pas consommé pendant la coupure. "
            "Débranchez les appareils sensibles et prévoyez l'éclairage nécessaire.",
            "Le courant sera rétabli automatiquement à la fin des travaux. Merci de votre compréhension.",
        ]
    elif kind == Broadcast.KIND_MAINTENANCE:
        title = f"Maintenance du réseau — {zone}"
        lines = [
            f"Chers abonnés de {zone},",
            f"des travaux de maintenance sont prévus {period}." if period else
            "des travaux de maintenance sont prévus sur le réseau.",
            f"Détail : {detail}.",
            "De brèves interruptions sont possibles. Votre compteur reprendra son fonctionnement normal sans intervention de votre part.",
            "Merci de votre compréhension.",
        ]
    else:
        title = f"Information — {zone}"
        lines = [f"Chers abonnés de {zone},", f"{detail}."]
        if period:
            lines.append(f"Période concernée : {period}.")
    return title, "\n".join(lines)


def ai_draft(kind: str, raw: str, zone: str, starts_at, ends_at) -> tuple[str, str, str]:
    """Brouillon rédigé par l'agent IA ; repli sur le modèle local en cas d'échec."""
    title, body = template_draft(kind, raw, zone, starts_at, ends_at)
    if not settings.DEEPSEEK_API_KEY or os.getenv("DJANGO_TESTING") == "true":
        return title, body, "modele"
    system = (
        "Tu rédiges des avis courts destinés aux abonnés d'un réseau électrique prépayé "
        "(Goma et Rutshuru, RDC). Français simple et poli, 4 à 6 phrases, ton factuel. "
        "N'invente AUCUN fait : pas de date, d'heure, de lieu, de cause ni de durée absents "
        "des informations fournies. Pas de titre, pas de signature, pas de mise en forme Markdown."
    )
    question = (
        f"Type d'avis : {KIND_LABELS.get(kind, kind)}.\nZone : {zone}.\n"
        f"Période : {_period(starts_at, ends_at) or 'non précisée'}.\n"
        f"Information brute de l'administrateur : {raw.strip()}"
    )
    try:
        text = deepseek_chat(system, question, api_key=settings.DEEPSEEK_API_KEY,
                             base_url=settings.DEEPSEEK_BASE_URL, model=settings.DEEPSEEK_MODEL,
                             timeout=settings.DEEPSEEK_TIMEOUT, max_tokens=400)
        return title, text.strip(), "deepseek"
    except Exception as exc:  # pragma: no cover - dépend du réseau
        logger.warning("Rédaction IA indisponible, modèle local utilisé : %s", exc)
        return title, body, "modele"


def broadcast_payload(item: Broadcast) -> dict:
    return {
        "id": item.id,
        "kind": item.kind,
        "kind_label": KIND_LABELS.get(item.kind, item.kind),
        "sector_id": item.sector_id,
        "sector": item.sector.name if item.sector else None,
        "title": item.title,
        "body": item.body,
        "raw_input": item.raw_input,
        "starts_at": item.starts_at,
        "ends_at": item.ends_at,
        "status": item.status,
        "drafted_by_engine": item.drafted_by_engine,
        "created_by": item.created_by,
        "created_at": item.created_at,
        "published_by": item.published_by,
        "published_at": item.published_at,
    }


class BroadcastDraftSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=[c[0] for c in Broadcast.KIND_CHOICES])
    raw_input = serializers.CharField(min_length=10, max_length=1000, trim_whitespace=True)
    sector_id = serializers.IntegerField(required=False, allow_null=True)
    starts_at = serializers.DateTimeField(required=False, allow_null=True)
    ends_at = serializers.DateTimeField(required=False, allow_null=True)

    def validate(self, attrs):
        start, end = attrs.get("starts_at"), attrs.get("ends_at")
        if start and end and end <= start:
            raise serializers.ValidationError({"ends_at": "La fin doit être après le début."})
        sector_id = attrs.get("sector_id")
        if sector_id and not Sector.objects.filter(pk=sector_id).exists():
            raise serializers.ValidationError({"sector_id": "Secteur inconnu."})
        return attrs


class BroadcastEditSerializer(serializers.Serializer):
    title = serializers.CharField(min_length=5, max_length=160, required=False)
    body = serializers.CharField(min_length=20, max_length=3000, required=False)


class BroadcastActionSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=["publish", "archive"],
                                     error_messages={"invalid_choice": "Action attendue : publish ou archive.",
                                                     "required": "Action attendue : publish ou archive."})


def _not_found():
    return Response({"detail": "Message introuvable."}, status=status.HTTP_404_NOT_FOUND)


class AdminBroadcastListView(APIView):
    """GET : tous les messages ; POST : nouvelle information brute → brouillon rédigé par l'IA."""

    permission_classes = [IsAdministrator]

    def get(self, request):
        items, page = paginate(request, Broadcast.objects.select_related("sector").order_by("-created_at", "-id"), default_size=50)
        sectors = [{"id": s.id, "name": s.name, "territory": s.territory} for s in Sector.objects.order_by("name")]
        return Response({"broadcasts": [broadcast_payload(i) for i in items], "sectors": sectors, "pagination": page})

    def post(self, request):
        serializer = BroadcastDraftSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        sector = Sector.objects.filter(pk=data.get("sector_id")).first() if data.get("sector_id") else None
        zone = sector.name if sector else "tout le réseau"
        title, body, engine = ai_draft(data["kind"], data["raw_input"], zone, data.get("starts_at"), data.get("ends_at"))
        item = Broadcast.objects.create(
            kind=data["kind"], sector=sector, raw_input=data["raw_input"], title=title, body=body,
            starts_at=data.get("starts_at"), ends_at=data.get("ends_at"),
            drafted_by_engine=engine, created_by=request.user.username,
        )
        return Response(broadcast_payload(item), status=status.HTTP_201_CREATED)


class AdminBroadcastDetailView(APIView):
    """PATCH : correction du brouillon ; DELETE : abandon du brouillon."""

    permission_classes = [IsAdministrator]

    def patch(self, request, broadcast_id):
        item = Broadcast.objects.select_related("sector").filter(pk=broadcast_id).first()
        if item is None:
            return _not_found()
        if item.status != Broadcast.STATUS_DRAFT:
            return Response({"detail": "Un message publié ne se modifie plus : archivez-le et rédigez-en un nouveau."},
                            status=status.HTTP_409_CONFLICT)
        serializer = BroadcastEditSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        for field, value in serializer.validated_data.items():
            setattr(item, field, value)
        item.save()
        return Response(broadcast_payload(item))

    def delete(self, request, broadcast_id):
        item = Broadcast.objects.filter(pk=broadcast_id).first()
        if item is None:
            return _not_found()
        if item.status != Broadcast.STATUS_DRAFT:
            return Response({"detail": "Seul un brouillon peut être supprimé."}, status=status.HTTP_409_CONFLICT)
        item.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class AdminBroadcastActionView(APIView):
    """POST {action: publish | archive} : validation humaine obligatoire avant diffusion."""

    permission_classes = [IsAdministrator]

    def post(self, request, broadcast_id):
        serializer = BroadcastActionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        action = serializer.validated_data["action"]
        with transaction.atomic():
            # Verrou : deux administrateurs qui publient en même temps ne publient qu'une fois.
            # of=("self",) : seul l'avis est verrouillé. Sans lui, PostgreSQL refuse FOR UPDATE sur
            # la jointure externe du secteur facultatif (publication impossible en production).
            item = Broadcast.objects.select_for_update(of=("self",)).select_related("sector").filter(pk=broadcast_id).first()
            if item is None:
                return _not_found()
            if action == "publish":
                if item.status != Broadcast.STATUS_DRAFT:
                    return Response({"detail": "Ce message a déjà été traité."}, status=status.HTTP_409_CONFLICT)
                item.status = Broadcast.STATUS_PUBLISHED
                item.published_by = request.user.username
                item.published_at = timezone.now()
            else:
                if item.status != Broadcast.STATUS_PUBLISHED:
                    return Response({"detail": "Seul un message publié peut être archivé."}, status=status.HTTP_409_CONFLICT)
                item.status = Broadcast.STATUS_ARCHIVED
            item.save()
        return Response(broadcast_payload(item))


def visible_broadcasts(meter, now=None):
    """Avis publiés pour le secteur du compteur (ou tout le réseau), pas encore terminés."""
    now = now or timezone.now()
    query = Broadcast.objects.select_related("sector").filter(status=Broadcast.STATUS_PUBLISHED)
    query = query.filter(Q(sector__isnull=True) | Q(sector_id=meter.sector_id))
    query = query.filter(Q(ends_at__isnull=True) | Q(ends_at__gte=now))
    return query.order_by("-published_at")[:5]


class SubscriberBroadcastView(APIView):
    """Avis publiés visibles par l'abonné connecté (filtrés par son secteur)."""

    permission_classes = [IsSubscriber]

    def get(self, request):
        meter = require_subscriber_meter(request)
        items = visible_broadcasts(meter)
        return Response({"broadcasts": [
            {k: v for k, v in broadcast_payload(i).items() if k not in ("raw_input", "created_by", "published_by", "drafted_by_engine")}
            for i in items
        ]})
