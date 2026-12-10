"""Espace revendeur : inscription, connexion, vente de crédit et validation par Virunga.

Parcours :
1. le commerçant s'inscrit (identité, document de commerce, emplacement,
   zone de vente, photo facultative) -> statut ``PENDING`` ;
2. un administrateur vérifie le document et l'emplacement puis approuve
   (``APPROVED``), suspend ou refuse le compte ;
3. le revendeur approuvé vend : il saisit le code compteur du client (20
   chiffres) et le montant, le serveur émet un token signé HMAC (le même que
   celui saisi au clavier du compteur) et peut l'envoyer au foyer par WhatsApp.

Les pièces jointes sont stockées hors du dossier public et ne sont servies
qu'aux administrateurs (``AdminResellerFileView``).
"""
import mimetypes
import uuid
from datetime import timedelta
from decimal import ROUND_DOWN, Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Case, Count, IntegerField, Sum, Value, When
from django.db.models.functions import TruncDate
from django.http import FileResponse
from django.utils import timezone
from rest_framework import status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .accounts import (
    ACCESS_TOKEN_TTL,
    LOGIN_FAILED_DETAIL,
    SessionError,
    authenticate_by_name,
    issue_reseller_tokens,
    name_key,
    new_reseller_code,
    require_reseller,
    reseller_user,
    revoke_refresh_token,
    rotate_reseller_refresh_token,
    secret_already_used_by_homonym,
    secret_failure_payload,
    set_secret,
    verify_secret,
)
from .models import Meter, Reseller, ResellerSale, Subscriber
from .pagination import paginate
from .permissions import IsAdministrator, IsReseller
from . import keypad_token
from .notifications import configured_channels, contact_phones, notify_reseller, run_in_background, send_notification, send_whatsapp_to, to_e164
from .serializers import (
    NamedLoginSerializer,
    ResellerRegisterSerializer,
    ResellerReviewSerializer,
    ResellerSaleSerializer,
    TokenRefreshSerializer,
)
from .services import CDF_PER_KWH, CDF_PER_USD, issue_manual_token

RESELLER_REFRESH_COOKIE = "vse_reseller_refresh"
STATUS_LABELS = {
    Reseller.STATUS_PENDING: "En attente de vérification",
    Reseller.STATUS_APPROVED: "Agréé — vente autorisée",
    Reseller.STATUS_SUSPENDED: "Suspendu",
    Reseller.STATUS_REJECTED: "Refusé",
}


# ---------------------------------------------------------------------------
# Représentations
# ---------------------------------------------------------------------------
def mask_holder(subscriber: Subscriber | None, meter: Meter) -> str:
    """« A. KAMBALE » : assez pour que le client confirme, sans exposer son identité complète."""
    first = (subscriber.first_name if subscriber else meter.subscriber_first_name) or ""
    last = (subscriber.last_name if subscriber else meter.subscriber_last_name) or ""
    if not (first or last):
        return "Abonné non encore inscrit"
    return f"{first[:1].upper()}. {last.upper()}".strip(". ")


def reseller_payload(reseller: Reseller) -> dict:
    return {
        "id": reseller.id,
        "reseller_code": reseller.reseller_code,
        "first_name": reseller.first_name,
        "last_name": reseller.last_name,
        "middle_name": reseller.middle_name,
        "phone": reseller.phone,
        "phone_2": reseller.phone_2,
        "email": reseller.email,
        "business_name": reseller.business_name,
        "business_doc_type": reseller.business_doc_type,
        "business_doc_number": reseller.business_doc_number,
        "has_document": bool(reseller.business_doc_file),
        "has_location_photo": bool(reseller.location_photo),
        "shop_city": reseller.shop_city,
        "shop_locality": reseller.shop_locality,
        "shop_avenue": reseller.shop_avenue,
        "shop_number": reseller.shop_number,
        "shop_landmark": reseller.shop_landmark,
        "shop_address": reseller.shop_address,
        "sales_zone": reseller.sales_zone,
        "latitude": float(reseller.latitude) if reseller.latitude is not None else None,
        "longitude": float(reseller.longitude) if reseller.longitude is not None else None,
        "status": reseller.status,
        "status_label": STATUS_LABELS.get(reseller.status, reseller.status),
        "status_reason": reseller.status_reason,
        "can_sell": reseller.status == Reseller.STATUS_APPROVED,
        "is_demo": reseller.is_demo,
        "created_at": reseller.created_at.isoformat(),
        "reviewed_at": reseller.reviewed_at.isoformat() if reseller.reviewed_at else None,
    }


def sale_payload(sale: ResellerSale, with_token: bool = False) -> dict:
    data = {
        "id": sale.id,
        "meter_code": sale.meter.subscriber_code or "",
        "holder": mask_holder(getattr(sale.meter, "subscriber_account", None), sale.meter),
        "amount_cdf": int(sale.amount_cdf),
        "energy_kwh": float(sale.energy_kwh),
        "customer_phone": sale.customer_phone,
        "token_used": sale.manual_token.used_at is not None,
        "created_at": sale.created_at.isoformat(),
    }
    if with_token:
        data["token"] = sale.manual_token.token
    return data


def reseller_stats(reseller: Reseller) -> dict:
    now = timezone.localtime()
    start_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    sales = reseller.sales.all()
    today = sales.filter(created_at__gte=start_today).aggregate(count=Count("id"), amount=Sum("amount_cdf"))
    total = sales.aggregate(count=Count("id"), amount=Sum("amount_cdf"), energy=Sum("energy_kwh"))
    week_start = start_today - timedelta(days=6)
    per_day = {
        row["day"]: row for row in sales.filter(created_at__gte=week_start)
        .annotate(day=TruncDate("created_at", tzinfo=timezone.get_current_timezone()))
        .values("day").annotate(count=Count("id"), amount=Sum("amount_cdf"))
    }
    days = []
    for offset in range(7):
        day = (week_start + timedelta(days=offset)).date()
        row = per_day.get(day, {})
        days.append({"date": day.isoformat(), "count": row.get("count", 0), "amount_cdf": int(row.get("amount") or 0)})
    return {
        "today_count": today["count"] or 0,
        "today_amount_cdf": int(today["amount"] or 0),
        "total_count": total["count"] or 0,
        "total_amount_cdf": int(total["amount"] or 0),
        "total_energy_kwh": float(total["energy"] or 0),
        "customers": sales.values("meter").distinct().count(),
        "last_7_days": days,
    }


# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------
def _set_cookie(response, token: str, request, remember: bool) -> None:
    from .accounts import refresh_ttl

    response.set_cookie(
        RESELLER_REFRESH_COOKIE, token,
        max_age=int(refresh_ttl(True).total_seconds()) if remember else None,
        httponly=True, secure=settings.HTTPS or request.is_secure(), samesite="Lax", path="/",
    )


def _session(request, reseller: Reseller, http_status=status.HTTP_200_OK, remember=True) -> Response:
    reseller_user(reseller)
    # Nouvelle session à chaque connexion : celle déjà présente dans ce navigateur est révoquée.
    previous = request.COOKIES.get(RESELLER_REFRESH_COOKIE, "")
    if previous:
        revoke_refresh_token(previous)
    access, refresh = issue_reseller_tokens(reseller, remember)
    response = Response({
        "access_token": access,
        "token_type": "Bearer",
        "expires_in": int(ACCESS_TOKEN_TTL.total_seconds()),
        "remember": remember,
        "reseller": reseller_payload(reseller),
    }, status=http_status)
    _set_cookie(response, refresh, request, remember)
    return response


def _rename_upload(upload, prefix: str):
    """Nom de fichier aléatoire : le nom choisi par l'utilisateur n'est jamais réutilisé."""
    if not upload:
        return upload
    head = upload.read(4)
    upload.seek(0)
    ext = {b"%PDF": "pdf", b"\x89PNG": "png", b"RIFF": "webp"}.get(head, "jpg")
    upload.name = f"{prefix}-{uuid.uuid4().hex}.{ext}"
    return upload


class ResellerRegisterView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "reseller_register"

    def post(self, request):
        serializer = ResellerRegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        key = name_key(data["last_name"], data["first_name"])
        if secret_already_used_by_homonym(Reseller, key, data["secret_code"]):
            return Response({"secret_code": ["Choisissez un autre code secret."],
                             "detail": "Choisissez un autre code secret."}, status=status.HTTP_400_BAD_REQUEST)
        phone = to_e164(data["phone"])
        if Reseller.objects.filter(phone=phone).exists():
            return Response({"phone": ["Ce numéro est déjà utilisé par un revendeur."],
                             "detail": "Ce numéro est déjà utilisé par un revendeur : connectez-vous."},
                            status=status.HTTP_409_CONFLICT)
        try:
            reseller = self._create(data, phone)
        except IntegrityError:
            # Deux inscriptions simultanées avec le même numéro : la contrainte d'unicité tranche.
            return Response({"phone": ["Ce numéro est déjà utilisé par un revendeur."],
                             "detail": "Ce numéro est déjà utilisé par un revendeur : connectez-vous."},
                            status=status.HTTP_409_CONFLICT)
        run_in_background(
            notify_reseller, reseller,
            f"Virunga Smart Energy — dossier revendeur {reseller.reseller_code} reçu",
            f"Bonjour {reseller.first_name} {reseller.last_name},\nVotre demande de revendeur agréé "
            f"({reseller.business_name}, code {reseller.reseller_code}) est bien reçue. Nos équipes vérifient votre "
            "document de commerce ; vous serez prévenu dès la décision. Aucune vente n'est possible avant l'agrément.\n"
            "Virunga Smart Energy",
        )
        return _session(request, reseller, status.HTTP_201_CREATED, data["remember"])

    @staticmethod
    def _create(data, phone) -> Reseller:
        with transaction.atomic():
            code = new_reseller_code()
            reseller = Reseller(
                reseller_code=code, username=f"reseller-{code}",
                last_name=data["last_name"], middle_name=data["middle_name"], first_name=data["first_name"],
                phone=phone, phone_2=to_e164(data["phone_2"]), email=data["email"], id_number=data["id_number"],
                business_name=data["business_name"], business_doc_type=data["business_doc_type"],
                business_doc_number=data["business_doc_number"],
                business_doc_file=_rename_upload(data["business_doc_file"], "document"),
                shop_city=data["shop_city"], shop_locality=data["shop_locality"], shop_avenue=data["shop_avenue"],
                shop_number=data["shop_number"], shop_landmark=data["shop_landmark"], sales_zone=data["sales_zone"],
                latitude=Decimal(str(round(data["latitude"], 6))) if data.get("latitude") is not None else None,
                longitude=Decimal(str(round(data["longitude"], 6))) if data.get("longitude") is not None else None,
                location_photo=_rename_upload(data.get("location_photo"), "emplacement"),
            )
            set_secret(reseller, data["secret_code"])
            reseller.save()
        return reseller


class ResellerLoginView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "reseller_login"

    def post(self, request):
        serializer = NamedLoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        reseller, check = authenticate_by_name(Reseller, data["last_name"], data["first_name"], data["secret_code"])
        if reseller is None and not check.locked:
            return Response({"detail": LOGIN_FAILED_DETAIL, "code": "secret_invalid"}, status=status.HTTP_401_UNAUTHORIZED)
        if not check.ok:
            body, http_status = secret_failure_payload(check)
            return Response(body, status=http_status)
        return _session(request, reseller, remember=data["remember"])


class ResellerRefreshView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "token_refresh"

    def post(self, request):
        serializer = TokenRefreshSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        token = serializer.validated_data.get("refresh_token", "") or request.COOKIES.get(RESELLER_REFRESH_COOKIE, "")
        if not token:
            return Response({"detail": "Aucune session revendeur."}, status=status.HTTP_401_UNAUTHORIZED)
        try:
            reseller, access, refresh, remember = rotate_reseller_refresh_token(token)
        except SessionError as exc:
            response = Response({"detail": str(exc)}, status=status.HTTP_401_UNAUTHORIZED)
            response.delete_cookie(RESELLER_REFRESH_COOKIE, path="/")
            return response
        response = Response({
            "access_token": access, "token_type": "Bearer",
            "expires_in": int(ACCESS_TOKEN_TTL.total_seconds()), "remember": remember,
            "reseller": reseller_payload(reseller),
        })
        _set_cookie(response, refresh, request, remember)
        return response


class ResellerLogoutView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        token = request.COOKIES.get(RESELLER_REFRESH_COOKIE, "")
        if token:
            revoke_refresh_token(token)
        response = Response({"logged_out": True})
        response.delete_cookie(RESELLER_REFRESH_COOKIE, path="/")
        return response


# ---------------------------------------------------------------------------
# Espace revendeur
# ---------------------------------------------------------------------------
class ResellerMeView(APIView):
    permission_classes = [IsReseller]

    def get(self, request):
        reseller = require_reseller(request)
        return Response({
            "reseller": reseller_payload(reseller),
            "stats": reseller_stats(reseller),
            "tariff": {"cdf_per_kwh": float(CDF_PER_KWH), "cdf_per_usd": float(CDF_PER_USD)},
        })


class ResellerMeterLookupView(APIView):
    """Vérifie le code compteur avant la vente : le client confirme le titulaire affiché."""

    permission_classes = [IsReseller]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "reseller_lookup"

    def get(self, request, meter_code: str):
        if not (meter_code.isdigit() and len(meter_code) == 20):
            return Response({"detail": "Le code compteur doit contenir exactement 20 chiffres."}, status=status.HTTP_400_BAD_REQUEST)
        meter = Meter.objects.select_related("sector").filter(subscriber_code=meter_code).first()
        if meter is None:
            return Response({"detail": "Aucun compteur Virunga ne porte ce code."}, status=status.HTTP_404_NOT_FOUND)
        account = getattr(meter, "subscriber_account", None)
        return Response({
            "meter_code": meter_code,
            "holder": mask_holder(account, meter),
            "registered": bool(account and account.secret_hash),
            "city": (account.city if account else "") or (meter.sector.territory if meter.sector_id else ""),
            "locality": account.locality if account else "",
            "sector": meter.sector.name if meter.sector_id else "",
            "can_notify": bool(contact_phones(meter)),
        })


class ResellerSalesView(APIView):
    permission_classes = [IsReseller]
    throttle_scope = "reseller_sale"

    def get_throttles(self):
        # Seule la vente est freinée ; consulter l'historique reste libre.
        return [ScopedRateThrottle()] if self.request.method == "POST" else []

    def get(self, request):
        reseller = require_reseller(request)
        sales, page = paginate(request, reseller.sales.select_related("meter", "manual_token", "meter__subscriber_account")
                               .order_by("-created_at", "-id"), default_size=50)
        # Un token déjà tapé sur le compteur ne sert plus : il n'est plus renvoyé (une session
        # volée ne doit pas exposer de crédit). Un token pas encore utilisé reste visible pour
        # pouvoir le redonner au client.
        return Response({"sales": [sale_payload(sale, with_token=sale.manual_token.used_at is None) for sale in sales],
                         "pagination": page})

    def post(self, request):
        reseller = require_reseller(request)
        if reseller.status != Reseller.STATUS_APPROVED:
            return Response({"detail": "Votre compte revendeur n'est pas encore agréé : la vente sera ouverte après "
                                       "vérification de votre document de commerce par Virunga.",
                             "code": "reseller_not_approved"}, status=status.HTTP_403_FORBIDDEN)
        serializer = ResellerSaleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        check = verify_secret(reseller, data["secret_code"])
        if not check.ok:
            body, http_status = secret_failure_payload(check, context="payment")
            return Response(body, status=http_status)
        meter = Meter.objects.filter(subscriber_code=data["meter_code"]).first()
        if meter is None:
            return Response({"meter_code": ["Aucun compteur Virunga ne porte ce code."],
                             "detail": "Aucun compteur Virunga ne porte ce code."}, status=status.HTTP_404_NOT_FOUND)
        amount = Decimal(data["amount_cdf"])
        # Arrondi vers le bas : l'énergie vendue ne dépasse jamais le montant encaissé.
        energy_kwh = (amount / CDF_PER_KWH).quantize(Decimal("0.001"), rounding=ROUND_DOWN)
        with transaction.atomic():
            token, _ = issue_manual_token(meter, energy_kwh)
            record = meter.manual_tokens.get(token=token)
            sale = ResellerSale.objects.create(
                reseller=reseller, meter=meter, manual_token=record, amount_cdf=amount,
                energy_kwh=energy_kwh, customer_phone=to_e164(data["customer_phone"]),
            )
        delivery = {"household": "skipped", "customer": "skipped"}
        if data["send_whatsapp"]:
            body = (f"Virunga Smart Energy — recharge de {energy_kwh} kWh ({int(amount)} CDF) achetée chez "
                    f"{reseller.business_name}.\nCode à taper sur le clavier du compteur (20 chiffres) :\n"
                    f"{keypad_token.group(token)}")
            subject = f"Virunga Smart Energy — token de recharge (compteur {meter.subscriber_code})"
            if contact_phones(meter) or meter.subscriber_email:
                # Le token est un message transactionnel : il part même si l'abonné a coupé les alertes.
                run_in_background(send_notification, meter, subject, body, purpose="TOKEN")
                delivery["household"] = "queued"
            if sale.customer_phone and sale.customer_phone not in contact_phones(meter):
                # En tâche de fond aussi : le revendeur voit son token tout de suite, même si
                # WhatsApp est lent (l'issue de l'envoi est tracée dans le journal des envois).
                if configured_channels()["whatsapp"]:
                    run_in_background(send_whatsapp_to, sale.customer_phone, body, purpose="TOKEN",
                                      meter=meter, reseller=reseller)
                    delivery["customer"] = "queued"
                else:
                    delivery["customer"] = "not_configured"
        sale.refresh_from_db()
        return Response({**sale_payload(sale, with_token=True), "delivery": delivery,
                         "stats": reseller_stats(reseller)}, status=status.HTTP_201_CREATED)


# ---------------------------------------------------------------------------
# Administration : vérification des revendeurs
# ---------------------------------------------------------------------------
def review_message(reseller, action: str, reason: str) -> tuple[str, str]:
    """Message envoyé au revendeur après la décision de l'administrateur."""
    hello = f"Bonjour {reseller.first_name} {reseller.last_name},"
    if action == "approve":
        return (f"Virunga Smart Energy — vous êtes revendeur agréé ({reseller.reseller_code})",
                f"{hello}\nVotre point de vente {reseller.business_name} est agréé. Vous pouvez vendre des "
                "recharges dès maintenant depuis votre espace revendeur.\nVirunga Smart Energy")
    label = "suspendu" if action == "suspend" else "refusé"
    return (f"Virunga Smart Energy — compte revendeur {label}",
            f"{hello}\nVotre compte revendeur {reseller.reseller_code} est {label}. Motif : {reason}\n"
            "Pour toute question, contactez le service clientèle.\nVirunga Smart Energy")


class AdminResellerListView(APIView):
    permission_classes = [IsAdministrator]

    def get(self, request):
        # Dossiers à vérifier en premier, puis les plus récents : tri et agrégats faits par la base.
        queryset = (Reseller.objects.annotate(sales_count=Count("sales"), sales_amount=Sum("sales__amount_cdf"),
                                              pending_first=Case(When(status=Reseller.STATUS_PENDING, then=Value(0)),
                                                                 default=Value(1), output_field=IntegerField()))
                    .order_by("pending_first", "-created_at", "-id"))
        resellers, page = paginate(request, queryset, default_size=50)
        return Response({"pagination": page, "resellers": [
            {**reseller_payload(reseller), "id_number": reseller.id_number,
             "sales_count": reseller.sales_count, "sales_amount_cdf": int(reseller.sales_amount or 0),
             "reviewed_by": reseller.reviewed_by}
            for reseller in resellers
        ]})


class AdminResellerReviewView(APIView):
    permission_classes = [IsAdministrator]

    def post(self, request, reseller_id: int):
        reseller = Reseller.objects.filter(pk=reseller_id).first()
        if reseller is None:
            return Response({"detail": "Revendeur introuvable."}, status=status.HTTP_404_NOT_FOUND)
        serializer = ResellerReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        action = serializer.validated_data["action"]
        reason = serializer.validated_data["reason"]
        if action == "approve" and not reseller.business_doc_file and not reseller.is_demo:
            return Response({"detail": "Impossible d'agréer sans document de commerce."}, status=status.HTTP_400_BAD_REQUEST)
        if action != "approve" and not reason:
            return Response({"reason": ["Indiquez le motif (il sera affiché au revendeur)."],
                             "detail": "Indiquez le motif (il sera affiché au revendeur)."},
                            status=status.HTTP_400_BAD_REQUEST)
        reseller.status = {"approve": Reseller.STATUS_APPROVED, "suspend": Reseller.STATUS_SUSPENDED,
                           "reject": Reseller.STATUS_REJECTED}[action]
        reseller.status_reason = reason
        reseller.reviewed_by = request.user.username
        reseller.reviewed_at = timezone.now()
        reseller.save(update_fields=["status", "status_reason", "reviewed_by", "reviewed_at", "updated_at"])
        run_in_background(notify_reseller, reseller, *review_message(reseller, action, reason))
        return Response(reseller_payload(reseller))


class AdminResellerFileView(APIView):
    """Pièce jointe d'un revendeur (document de commerce ou photo), réservée aux administrateurs."""

    permission_classes = [IsAdministrator]

    def get(self, request, reseller_id: int, kind: str):
        reseller = Reseller.objects.filter(pk=reseller_id).first()
        field = {"document": "business_doc_file", "photo": "location_photo"}.get(kind)
        if reseller is None or field is None or not getattr(reseller, field):
            return Response({"detail": "Fichier introuvable."}, status=status.HTTP_404_NOT_FOUND)
        stored = getattr(reseller, field)
        content_type = mimetypes.guess_type(stored.name)[0] or "application/octet-stream"
        response = FileResponse(stored.open("rb"), content_type=content_type)
        response["Content-Disposition"] = "inline"
        response["X-Content-Type-Options"] = "nosniff"
        # Document envoyé par un tiers : aucun script, aucune requête, aucune navigation.
        response["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox"
        if content_type == "application/pdf":
            # Le lecteur PDF de Chrome ne s'affiche pas dans un document « sandbox ».
            response["Content-Security-Policy"] = "default-src 'none'; object-src 'self'; frame-ancestors 'self'"
        return response
