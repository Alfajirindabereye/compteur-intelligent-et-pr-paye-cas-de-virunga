import base64
import logging
import hashlib
import hmac
import json
import os
import re
import urllib.error
import urllib.request
import uuid
from datetime import date, timedelta
from decimal import ROUND_DOWN, Decimal

import jwt
from django.conf import settings
from django.contrib.auth import authenticate, get_user_model
from django.db import IntegrityError, OperationalError, transaction
from django.db.models import Count, Q
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .accounts import (
    ACCESS_TOKEN_TTL,
    LOGIN_FAILED_DETAIL,
    SessionError,
    authenticate_by_name,
    compose_address,
    issue_subscriber_tokens,
    name_key,
    refresh_ttl,
    require_subscriber_meter,
    revoke_refresh_token,
    rotate_refresh_token,
    secret_already_used_by_homonym,
    secret_failure_payload,
    set_secret,
    subscriber_for,
    subscriber_payload,
    subscriber_user,
    sync_meter_identity,
    verify_secret,
)
from .authentication import jwt_secret
from .notifications import dispatch_alerts, notification_channels, send_notification, to_e164
from .broadcasts import visible_broadcasts
from .models import Alert, BudgetSetting, EnergyPlan, Meter, NewsArticle, PaymentEvent, Recharge, RelayCommand, Sector, Subscriber, Telemetry
from .serializers import (
    BATCH_MAX_RECORDS,
    BUFFERED_MAX_AGE,
    AdminLoginSerializer,
    ManualTokenApplySerializer,
    ManualTokenIssueSerializer,
    NewsArticleSerializer,
    PaymentInitiateSerializer,
    RelayCommandRequestSerializer,
    SubscriberLoginSerializer,
    SubscriberProfileSerializer,
    SubscriberRegisterSerializer,
    TelemetryPayloadSerializer,
    TokenRefreshSerializer,
)
from .services import (
    CDF_PER_KWH,
    CDF_PER_USD,
    USD_PER_KWH,
    apply_recharge,
    apply_relay_rule,
    assistant_answer,
    assistant_system_prompt,
    CREDIT_THRESHOLDS,
    check_heartbeats,
    complete_pending_recharge,
    connected_devices,
    credit_status,
    deepseek_chat,
    detect_anomalies,
    energy_plan_states,
    energy_plan_status,
    estimate_hours,
    evaluate_energy_plans,
    generate_receipt_pdf,
    issue_manual_token,
    notify_telemetry_refresh,
    PLAN_MAX_PER_METER,
    parse_manual_token,
    payment_covers_recharge,
    pending_credits,
    pending_recharge_by_reference,
    meter_secret,
    verify_signature,
)


logger = logging.getLogger(__name__)

# Endpoints DOCUMENTÉS (PawaPay / Flutterwave) — jamais inventés, contrats réels.
# PawaPay V2 — hôtes documentés : bac à sable api.sandbox.pawapay.io, production api.pawapay.io.
# PAWAPAY_ENV=production bascule vers les vrais paiements (avec le jeton de production).
PAWAPAY_HOSTS = {"sandbox": "https://api.sandbox.pawapay.io", "production": "https://api.pawapay.io"}


def _pawapay_base() -> str:
    return os.getenv("PAWAPAY_BASE_URL") or PAWAPAY_HOSTS.get(os.getenv("PAWAPAY_ENV", "sandbox"), PAWAPAY_HOSTS["sandbox"])


def _pawapay_token() -> str:
    # PAWAPAY_API_TOKEN (nom de production) ; PAWAPAY_SANDBOX_TOKEN reste accepté.
    return os.getenv("PAWAPAY_API_TOKEN") or os.getenv("PAWAPAY_SANDBOX_TOKEN", "")


def _pawapay_deposits_url() -> str:
    return _pawapay_base().rstrip("/") + "/v2/deposits"
PAWAPAY_RDC_PROVIDERS = ["AIRTEL_COD", "ORANGE_COD", "VODACOM_MPESA_COD"]
# Libellés réseau affichables (mobile money RDC). Le code ci-dessus est le "correspondent" PawaPay.
PAWAPAY_PROVIDER_LABELS = {
    "AIRTEL_COD": "Airtel",
    "ORANGE_COD": "Orange",
    "VODACOM_MPESA_COD": "Vodacom",
}
FLUTTERWAVE_CHECKOUT = "https://api.flutterwave.com/v3/payments"
FLUTTERWAVE_VERIFY = "https://api.flutterwave.com/v3/transactions/{id}/verify"


def _http_post_json(url: str, headers: dict, payload: dict, timeout: int = 15) -> tuple[int, dict]:
    """POST JSON sans dépendance externe (urllib). Retourne (status, body)."""
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={**headers, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read().decode("utf-8"))
        except Exception:
            body = {"error": exc.reason}
        return exc.code, body


def _http_get_json(url: str, headers: dict, timeout: int = 15) -> tuple[int, dict]:
    """GET JSON sans dépendance externe (urllib). Retourne (status, body)."""
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read().decode("utf-8"))
        except Exception:
            body = {"error": exc.reason}
        return exc.code, body


def _normalize_msisdn_for_cod(raw: str) -> str:
    """Normalise un numéro DRC vers le format international E.164 sans '+' attendu par PawaPay.

    PawaPay attend un MSISDN au format international sans le '+', ex. '243993456789'.
    Accepte '0993...', '993...', '+243993...', '243993...'.
    """
    digits = re.sub(r"\D", "", raw or "")
    if not digits:
        return ""
    if digits.startswith("243"):
        return digits
    if digits.startswith("00"):
        return "243" + digits[4:]
    if digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 9:
        return "243" + digits
    return digits


def _valid_cod_msisdn(normalized: str) -> bool:
    """Un MSISDN DRC valide = '243' + 9 chiffres (Airtel/Orange/Vodacom mobiles RDC)."""
    return bool(re.fullmatch(r"243\d{9}", normalized))


def subscriber_meter_for(user):
    return Meter.objects.select_related("sector").filter(owner_open_id=user.username).first()


REFRESH_COOKIE_NAME = "vse_refresh"
RESELLER_REFRESH_COOKIE_NAME = "vse_reseller_refresh"


def _set_refresh_cookie(response, token: str, request=None, remember: bool = True,
                        cookie_name: str = REFRESH_COOKIE_NAME) -> None:
    """Cookie HTTP-only (refresh token) : reconnexion automatique sans ressaisie.

    « Rester connecté » (défaut) : cookie persistant 30 jours. Sinon cookie de
    session, effacé à la fermeture du navigateur (ordinateur partagé).
    L'attribut `Secure` suit le schéma RÉEL de la requête (HTTPS en production,
    HTTP en développement local), sinon le navigateur rejette le cookie sur
    http://127.0.0.1:8000.
    """
    secure = request.is_secure() if request is not None else (not settings.DEBUG)
    response.set_cookie(
        cookie_name, token,
        max_age=int(refresh_ttl(True).total_seconds()) if remember else None,
        httponly=True, secure=secure, samesite="Lax", path="/",
    )


def _clear_refresh_cookie(response, cookie_name: str = REFRESH_COOKIE_NAME) -> None:
    response.delete_cookie(cookie_name, path="/")


def _session_response(request, user, meter, http_status=status.HTTP_200_OK, extra=None, remember=True) -> Response:
    """Réponse de session commune (connexion, inscription, rafraîchissement).

    Le refresh token n'est transmis QUE dans le cookie HTTP-only : le corps ne
    contient que le jeton d'accès (un script de la page ne peut pas lire le
    refresh token).
    """
    access_token, refresh_token = issue_subscriber_tokens(user, meter, remember)
    body = {
        "token": access_token,
        "access_token": access_token,
        "token_type": "Bearer",
        "expires_in": int(ACCESS_TOKEN_TTL.total_seconds()),
        "remember": remember,
        "subscriber": subscriber_payload(meter),
        **(extra or {}),
    }
    response = Response(body, status=http_status)
    _set_refresh_cookie(response, refresh_token, request, remember)
    return response


def _secret_refused(check, context: str = "login") -> Response:
    body, http_status = secret_failure_payload(check, context)
    return Response(body, status=http_status)


def _store_reading(meter: Meter, payload: dict) -> Telemetry:
    """Enregistre une mesure dans l'historique (``message_id`` unique : IntegrityError si rejouée)."""
    return Telemetry.objects.create(
        meter=meter,
        message_id=str(payload["message_id"]),
        applied_at=payload["device_timestamp"],
        voltage_v=payload["voltage"],
        current_a=payload["current"],
        power_w=payload["power"],
        energy_kwh=payload["energy_consumed"],
        balance_kwh=payload["balance_kwh"],
        relay_status=RelayCommand.ON if payload["relay_status"] else RelayCommand.OFF,
        signal_gsm=payload["signal_strength"],
    )


def _apply_live_state(meter: Meter, payload: dict, acked_ids) -> tuple:
    """Met à jour l'état courant du compteur depuis sa mesure la plus récente.

    À appeler dans une transaction, compteur verrouillé. Rend (crédits en attente,
    commande relais en attente, nouvelles alertes).
    """
    reported_relay = RelayCommand.ON if payload["relay_status"] else RelayCommand.OFF
    # Le compteur rapporte son solde local ; on y ajoute les recharges appliquées
    # côté serveur qu'il n'a pas encore confirmées (sinon elles seraient écrasées ici).
    credits = pending_credits(meter, acked_ids)
    credit_kwh = sum((recharge.energy_kwh for recharge in credits), Decimal("0"))
    meter.voltage_v = payload["voltage"]
    meter.current_a = payload["current"]
    meter.power_w = payload["power"]
    meter.energy_kwh = payload["energy_consumed"]
    meter.balance_kwh = Decimal(str(payload["balance_kwh"])) + credit_kwh
    meter.signal_gsm = payload["signal_strength"]
    meter.device_status = payload["device_status"]
    meter.firmware_version = payload["firmware_version"]
    meter.save()
    # Coupure / rétablissement automatique selon le solde et la commande de l'abonné
    apply_relay_rule(meter)
    pending_command = meter.relay_commands.filter(status=RelayCommand.PENDING).first()
    if pending_command and pending_command.requested_state == reported_relay:
        pending_command.status = RelayCommand.APPLIED
        pending_command.acknowledged_at = timezone.now()
        pending_command.save(update_fields=["status", "acknowledged_at"])
        pending_command = None
    # Détection d'anomalies sur les données reçues
    new_alerts = detect_anomalies(meter, payload)
    return credits, pending_command, new_alerts


def _device_reply(meter: Meter, reported_relay, pending_command, credits, command_ref) -> dict:
    """Partie commune des réponses au compteur : ordre de relais et crédits à intégrer."""
    relay_command = None
    # Ordre renvoyé au compteur dès que son relais diffère de l'état voulu.
    if reported_relay is not None and meter.relay_status != reported_relay:
        if pending_command and pending_command.requested_state == meter.relay_status:
            relay_command = {"command_id": str(pending_command.id), "desired_state": meter.relay_status, "reason": "commande_abonne"}
        else:
            relay_command = {"command_id": f"auto-{command_ref}", "desired_state": meter.relay_status, "reason": "regle_solde"}
    credit_kwh = sum((recharge.energy_kwh for recharge in credits), Decimal("0"))
    return {
        "relay_command": relay_command,
        # Crédits à intégrer au solde local, à accuser ensuite par `credit_acks` (une fois par id).
        "credits": [{"id": recharge.id, "energy_kwh": float(recharge.energy_kwh)} for recharge in credits],
        "credit_kwh": float(credit_kwh),
        "balance_kwh": float(meter.balance_kwh),
    }


def _signed_meter_body(request):
    """Vérifie la signature HMAC sur les octets BRUTS reçus (ce que le compteur a signé).

    Rend les données décodées, ou ``None`` si la signature est absente ou invalide : un
    appelant non authentifié n'obtient ainsi aucun détail de validation.
    """
    raw_body = request.body  # lu AVANT request.data : ce sont ces octets que le compteur a signés
    data = request.data if isinstance(request.data, dict) else {}
    claimed_meter_id = data.get("meter_id")
    claimed_meter = Meter.objects.filter(meter_id=str(claimed_meter_id)).first() if claimed_meter_id else None
    if not verify_signature(raw_body, request.headers.get("X-Virunga-Signature", ""), meter_secret(claimed_meter)):
        return None
    return data


class TelemetryIngestView(APIView):
    """Ingestion compteur -> backend : HTTPS POST signé (HMAC-SHA256), toutes les 5 s."""

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        if _signed_meter_body(request) is None:
            return Response({"accepted": False, "error": "Signature HMAC invalide."}, status=status.HTTP_401_UNAUTHORIZED)

        serializer = TelemetryPayloadSerializer(data=request.data)
        if not serializer.is_valid():
            return Response({"accepted": False, "errors": serializer.errors}, status=status.HTTP_400_BAD_REQUEST)

        payload = serializer.validated_data
        reported_relay = RelayCommand.ON if payload["relay_status"] else RelayCommand.OFF
        try:
            with transaction.atomic():
                meter = Meter.objects.select_for_update().get(meter_id=payload["meter_id"])
                # Unicité du message_id : le champ est unique en base (rejet 409).
                telemetry = _store_reading(meter, payload)
                credits, pending_command, new_alerts = _apply_live_state(meter, payload, payload.get("credit_acks") or [])
        except Meter.DoesNotExist:
            return Response({"accepted": False, "error": "Compteur inconnu."}, status=status.HTTP_404_NOT_FOUND)
        except IntegrityError:
            return Response({"accepted": False, "error": "message_id déjà traité."}, status=status.HTTP_409_CONFLICT)
        except OperationalError:
            # SQLite en dev : écriture concurrente (base verrouillée) -> le compteur réessaie
            return Response({"accepted": False, "error": "Base temporairement verrouillée, réessayez."}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        check_heartbeats()
        notify_telemetry_refresh(meter)
        # Alertes de crédit poussées vers l'abonné (e-mail, SMS, WhatsApp), hors transaction.
        dispatch_alerts(meter, new_alerts)
        return Response({
            "accepted": True,
            "message_id": str(telemetry.message_id),
            **_device_reply(meter, reported_relay, pending_command, credits, telemetry.id),
        }, status=status.HTTP_202_ACCEPTED)


class TelemetryBatchIngestView(APIView):
    """Store & forward : lot de mesures gardées par le compteur pendant une coupure réseau.

    ``POST /api/iot/telemetry/batch`` avec ``{"meter_id": …, "records": [mesure, …]}``
    (1 à 200 mesures au format de ``/api/iot/telemetry``), signé HMAC sur le corps brut.

    - Chaque mesure est validée seule ; elle peut dater de 7 jours au plus.
    - Résultat par mesure : ``stored``, ``duplicate`` (déjà reçue : une réponse perdue
      puis un renvoi ne crée pas de doublon) ou ``rejected`` (invalide, inutile de la
      renvoyer). Le compteur efface le lot de sa mémoire dès qu'il reçoit 202.
    - Seule la mesure la plus récente, si elle est plus récente que tout ce qui est
      connu, met à jour l'état courant (solde, relais, alertes) : un vieux relevé ne
      remplace jamais l'état actuel.
    - Erreur 5xx ou réseau : le compteur garde le lot et réessaie plus tard.
    """

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        data = _signed_meter_body(request)
        if data is None:
            return Response({"accepted": False, "error": "Signature HMAC invalide."}, status=status.HTTP_401_UNAUTHORIZED)
        meter_id = str(data.get("meter_id") or "")
        records = data.get("records")
        if not meter_id or not isinstance(records, list) or not 1 <= len(records) <= BATCH_MAX_RECORDS:
            return Response(
                {"accepted": False, "error": f"Lot attendu : meter_id et 1 à {BATCH_MAX_RECORDS} mesures (records)."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        results: list[dict] = [{} for _ in records]
        valid: list[tuple[int, dict]] = []
        for index, item in enumerate(records):
            serializer = TelemetryPayloadSerializer(data=item, context={"max_age": BUFFERED_MAX_AGE})
            if not serializer.is_valid():
                results[index] = {"index": index, "status": "rejected", "errors": serializer.errors}
            elif str(serializer.validated_data["meter_id"]) != meter_id:
                results[index] = {"index": index, "status": "rejected", "errors": {"meter_id": ["Différent de celui du lot."]}}
            else:
                valid.append((index, serializer.validated_data))
        valid.sort(key=lambda pair: pair[1]["device_timestamp"])  # ordre chronologique

        stored: list[dict] = []
        credits, pending_command, new_alerts, live, last_ref = [], None, [], None, None
        try:
            with transaction.atomic():
                meter = Meter.objects.select_for_update().get(meter_id=meter_id)
                last_known = meter.telemetry.order_by("-applied_at").values_list("applied_at", flat=True).first()
                for index, payload in valid:
                    try:
                        with transaction.atomic():  # point de sauvegarde : un doublon n'annule pas le lot
                            last_ref = _store_reading(meter, payload).id
                        stored.append(payload)
                        results[index] = {"index": index, "status": "stored"}
                    except IntegrityError:
                        results[index] = {"index": index, "status": "duplicate"}
                acked = sorted({ack for _, payload in valid for ack in payload.get("credit_acks") or []})
                newest = stored[-1] if stored else None
                if newest and (last_known is None or newest["device_timestamp"] > last_known):
                    live = newest
                    credits, pending_command, new_alerts = _apply_live_state(meter, newest, acked)
                else:
                    credits = pending_credits(meter, acked)
        except Meter.DoesNotExist:
            return Response({"accepted": False, "error": "Compteur inconnu."}, status=status.HTTP_404_NOT_FOUND)
        except OperationalError:
            return Response({"accepted": False, "error": "Base temporairement verrouillée, réessayez."}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        if stored:
            check_heartbeats()
            notify_telemetry_refresh(meter)
            dispatch_alerts(meter, new_alerts)
        counts = {name: sum(1 for result in results if result["status"] == name) for name in ("stored", "duplicate", "rejected")}
        reported_relay = None
        if live is not None:
            reported_relay = RelayCommand.ON if live["relay_status"] else RelayCommand.OFF
        return Response({
            "accepted": True,
            **counts,
            "live_state_updated": live is not None,
            # Détail limité aux mesures non enregistrées (les autres sont « stored »).
            "results": [result for result in results if result["status"] != "stored"],
            **_device_reply(meter, reported_relay, pending_command, credits, last_ref),
        }, status=status.HTTP_202_ACCEPTED)


class SubscriberLoginView(APIView):
    """Connexion : nom + prénom + code secret (verrouillage après 5 échecs, débit limité).

    Le code compteur (20 chiffres) n'est requis qu'à la CRÉATION du compte ; il
    reste accepté ici à la place du nom/prénom pour compatibilité.
    """

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "subscriber_login"

    def post(self, request):
        serializer = SubscriberLoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if data.get("meter_code"):
            account = Subscriber.objects.select_related("meter").filter(meter_code=data["meter_code"]).first()
            check = verify_secret(account, data["secret_code"]) if account else None
        else:
            account, check = authenticate_by_name(Subscriber, data["last_name"], data["first_name"], data["secret_code"])
        if account is None and (check is None or not check.locked):
            # Même message qu'un code faux : on ne révèle pas quels abonnés existent.
            return Response({"detail": LOGIN_FAILED_DETAIL, "code": "secret_invalid"},
                            status=status.HTTP_401_UNAUTHORIZED)
        if not check.ok:
            return _secret_refused(check)
        # La connexion ne modifie JAMAIS le profil : sinon quiconque connaissant le
        # code pourrait détourner alertes et factures vers son propre numéro.
        user = subscriber_user(account.meter)
        return _session_response(request, user, account.meter, remember=data["remember"])


class SubscriberRegisterView(APIView):
    """Création (ou activation) du compte abonné — première fois seulement.

    1. valider les champs (identité, adresse complète, deux WhatsApp, code secret) ;
    2. retrouver le compteur PRÉ-PROVISIONNÉ par Virunga via son code à 20
       chiffres (404 si inconnu : on n'invente jamais de compteur) ;
    3. refuser un compte déjà activé (409) ; un profil sans code (ancien compte)
       est activé ;
    4. enregistrer le profil ``Subscriber`` (source de vérité) et le code haché ;
    5. ouvrir la session (redirection directe vers le tableau de bord).
    """

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "subscriber_register"

    def post(self, request):
        serializer = SubscriberRegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        meter = Meter.objects.select_related("sector").filter(subscriber_code=data["meter_code"]).first()
        if not meter:
            return Response(
                {"detail": "Ce code compteur est inconnu. Vérifiez le code à 20 chiffres fourni par Virunga.",
                 "meter_code": ["Code compteur inconnu."]},
                status=status.HTTP_404_NOT_FOUND,
            )
        account = subscriber_for(meter)
        if account is not None and account.secret_hash:
            return Response(
                {"detail": "Ce compteur possède déjà un compte abonné. Connectez-vous avec votre nom, prénom et code secret.",
                 "code": "already_registered"},
                status=status.HTTP_409_CONFLICT,
            )
        key = name_key(data["last_name"], data["first_name"])
        if secret_already_used_by_homonym(Subscriber, key, data["secret_code"], account.pk if account else None):
            return Response({"secret_code": ["Choisissez un autre code secret."],
                             "detail": "Choisissez un autre code secret."}, status=status.HTTP_400_BAD_REQUEST)

        # Localisation : le secteur nommé par l'abonné est rattaché s'il existe,
        # sinon on garde le secteur réel du compteur (aucune valeur inventée).
        sector = meter.sector
        if data.get("sector"):
            sector = Sector.objects.filter(name__iexact=data["sector"]).first() or meter.sector

        with transaction.atomic():
            account = account or Subscriber(meter=meter)
            account.meter_code = data["meter_code"]
            account.last_name = data["last_name"]
            account.middle_name = data["middle_name"]
            account.first_name = data["first_name"]
            account.email = data["email"]
            account.whatsapp_phone = to_e164(data["phone"])
            account.responsible_1_name = data["responsible_1_name"]
            account.whatsapp_phone_2 = to_e164(data["phone_2"])
            account.responsible_2_name = data["responsible_2_name"]
            account.city = data["city"]
            account.locality = data["locality"]
            account.avenue = data["avenue"]
            account.parcel_number = data["parcel_number"]
            account.landmark = data["landmark"]
            account.address = compose_address(data["avenue"], data["parcel_number"], data["locality"],
                                              data["city"], data["landmark"])
            account.sector = sector
            account.territory = sector.territory if sector else ""
            set_secret(account, data["secret_code"])
            account.save()
            sync_meter_identity(account)
            user = subscriber_user(meter)

        return _session_response(request, user, meter, status.HTTP_201_CREATED,
                                 {"registered": True, "channels": notification_channels(meter)},
                                 remember=data["remember"])


class AdminLoginView(APIView):
    """Connexion administrateur : compte Django `is_staff` (créé par `manage.py createsuperuser`)."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "admin_login"

    def post(self, request):
        serializer = AdminLoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = authenticate(request, username=serializer.validated_data["username"], password=serializer.validated_data["password"])
        # Même réponse pour un mot de passe faux et un compte non administrateur.
        if user is None or not user.is_staff:
            return Response({"detail": "Identifiants administrateur invalides."}, status=status.HTTP_401_UNAUTHORIZED)
        now = timezone.now()
        access_token = jwt.encode(
            {"sub": user.username, "domain_role": "administrateur", "jti": str(uuid.uuid4()), "iat": now, "exp": now + ACCESS_TOKEN_TTL},
            jwt_secret(), algorithm="HS256",
        )
        return Response({
            "access_token": access_token,
            "token_type": "Bearer",
            "expires_in": int(ACCESS_TOKEN_TTL.total_seconds()),
            "admin": {"username": user.username},
        })


class TokenRefreshView(APIView):
    """Rafraîchit la session : le refresh token est consommé (rotation) puis remplacé."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "token_refresh"

    def post(self, request):
        serializer = TokenRefreshSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        # Le refresh token peut venir du corps OU du cookie persistant (reconnexion automatique).
        token = serializer.validated_data.get("refresh_token", "") or request.COOKIES.get(REFRESH_COOKIE_NAME, "")
        if not token:
            return Response({"detail": "Aucun refresh token fourni (corps ou cookie)."}, status=status.HTTP_401_UNAUTHORIZED)
        try:
            user, meter, access_token, refresh_token, remember = rotate_refresh_token(token)
        except SessionError as exc:
            response = Response({"detail": str(exc)}, status=status.HTTP_401_UNAUTHORIZED)
            _clear_refresh_cookie(response)
            return response
        response = Response({
            "token": access_token,
            "access_token": access_token,
            "token_type": "Bearer",
            "expires_in": int(ACCESS_TOKEN_TTL.total_seconds()),
            "remember": remember,
            "subscriber": subscriber_payload(meter),
        })
        _set_refresh_cookie(response, refresh_token, request, remember)
        return response


class SubscriberLogoutView(APIView):
    """Déconnexion : RÉVOQUE le refresh token en base et efface le cookie."""

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        token = request.COOKIES.get(REFRESH_COOKIE_NAME, "")
        if not token and isinstance(request.data, dict):
            token = str(request.data.get("refresh_token") or "")
        if token:
            revoke_refresh_token(token)
        response = Response({"logged_out": True})
        _clear_refresh_cookie(response)
        return response


class ManualTokenIssueView(APIView):
    """Scénario B — un revendeur émet un token signé (réservé à l'admin)."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        if not request.user.is_staff:
            return Response({"detail": "Accès administrateur requis."}, status=status.HTTP_403_FORBIDDEN)
        serializer = ManualTokenIssueSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        meter = Meter.objects.filter(meter_id=serializer.validated_data["meter_id"]).first()
        if not meter:
            return Response({"detail": "Compteur inconnu."}, status=status.HTTP_404_NOT_FOUND)
        token, payload = issue_manual_token(meter, serializer.validated_data["energy_kwh"])
        return Response({"token": token, "payload": payload, "message": "Token à transmettre au client pour saisie au clavier du compteur."}, status=status.HTTP_201_CREATED)


class ManualTokenApplyView(APIView):
    """Scénario B — saisie du token (simulation du clavier du compteur).

    Le compteur physique vérifie la signature HMAC localement (sans internet),
    applique le crédit immédiatement, puis envoie l'événement au backend qui
    réconcilie le solde officiel (source=SAISIE_MANUELLE). Ici, le backend joue
    ce rôle : vérification HMAC + anti-rejeu de séquence + application.
    """

    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = ManualTokenApplySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        meter = require_subscriber_meter(request)

        payload, error = parse_manual_token(serializer.validated_data["token"])
        if error:
            return Response({"detail": error}, status=status.HTTP_400_BAD_REQUEST)
        if payload["meter_id"] != meter.meter_id:
            return Response({"detail": "Ce token ne correspond pas à votre compteur."}, status=status.HTTP_409_CONFLICT)

        with transaction.atomic():
            locked_meter = Meter.objects.select_for_update().get(pk=meter.pk)
            record = locked_meter.manual_tokens.filter(sequence=payload["sequence"]).first()
            if record is None:
                return Response({"detail": "Token inconnu en base (séquence non émise)."}, status=status.HTTP_409_CONFLICT)
            if record.used_at is not None:
                # Anti-fraude : la tentative de réutilisation est tracée et signalée
                # (abonné + supervision), pas seulement refusée.
                Alert.objects.create(
                    meter=locked_meter, kind="TOKEN_REUTILISE", severity="WARNING",
                    message=f"Tentative de réutilisation du token n° {record.sequence} (déjà appliqué le "
                            f"{timezone.localtime(record.used_at):%d/%m/%Y à %H:%M}). Aucun crédit ajouté.",
                )
                return Response({"detail": "Token déjà utilisé (anti-rejeu) : tentative enregistrée."}, status=status.HTTP_409_CONFLICT)
            record.used_at = timezone.now()
            record.save(update_fields=["used_at"])
            # Même transaction que le marquage : un échec du crédit ne « brûle » pas le token.
            # L'énergie créditée est celle enregistrée à l'émission, pas celle relue du token.
            recharge = apply_recharge(locked_meter, Recharge.SOURCE_CHOICES[1][0], record.energy_kwh, record.used_at, provider_reference=f"token-seq-{record.sequence}", notify=False)

        notify_telemetry_refresh(meter)
        meter.refresh_from_db()
        return Response({
            "applied": True,
            "recharge_id": recharge.id,
            "source": recharge.source,
            "energy_kwh": float(recharge.energy_kwh),
            "balance_kwh": float(meter.balance_kwh),
            "applied_at": recharge.applied_at.isoformat(),
            "synced_at": recharge.synced_at.isoformat(),
            "relay_status": meter.relay_status,
        }, status=status.HTTP_202_ACCEPTED)


class PaymentInitiateView(APIView):
    """Scénario A — initiation d'un paiement en ligne (sandbox documentée).

    Aucune clé sandbox n'étant fournie, l'appel réel est tenté uniquement si la
    configuration existe ; sinon une erreur explicite est renvoyée (jamais de
    succès simulé).
    """

    permission_classes = [IsAuthenticated]

    def _fail(self, recharge, detail: str, http_status: int) -> Response:
        recharge.status = Recharge.STATUS_FAILED
        recharge.save(update_fields=["status"])
        return Response({"detail": detail}, status=http_status)

    def post(self, request):
        serializer = PaymentInitiateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        meter = require_subscriber_meter(request)
        # Achat validé par le code secret (vérifié serveur, même verrouillage que la connexion).
        account = subscriber_for(meter)
        if account is None:
            return Response({"detail": "Activez votre compte (code secret) avant de payer en ligne.", "code": "secret_not_set"},
                            status=status.HTTP_403_FORBIDDEN)
        check = verify_secret(account, serializer.validated_data["secret_code"])
        if not check.ok:
            return _secret_refused(check, "payment")

        provider = serializer.validated_data["provider"]
        amount_cdf = serializer.validated_data["amount_cdf"]
        # Arrondi vers le bas : l'énergie créditée ne dépasse jamais le montant payé.
        energy_kwh = (Decimal(amount_cdf) / CDF_PER_KWH).quantize(Decimal("0.001"), rounding=ROUND_DOWN)
        # PawaPay impose un depositId au format UUID ; Flutterwave accepte une référence libre.
        reference = str(uuid.uuid4()) if provider == "pawapay" else f"VSE-{meter.meter_id}-{uuid.uuid4().hex[:12]}"

        # Recharge en attente, traçable par référence (sera complétée après confirmation du prestataire)
        recharge = Recharge.objects.create(
            meter=meter, source=Recharge.SOURCE_CHOICES[0][0], energy_kwh=energy_kwh,
            status=Recharge.STATUS_PENDING, applied_at=None, provider_reference=reference,
        )

        if provider == "pawapay":
            token = _pawapay_token()
            if not token:
                return self._fail(recharge, "Paiement mobile money momentanément indisponible (PawaPay non configuré). Aucun montant n'a été débité.", status.HTTP_503_SERVICE_UNAVAILABLE)
            phone_raw = serializer.validated_data.get("phone_number", "")
            network = serializer.validated_data.get("network") or PAWAPAY_RDC_PROVIDERS[0]
            phone = _normalize_msisdn_for_cod(phone_raw)
            if not phone or not _valid_cod_msisdn(phone):
                return self._fail(recharge, "Numéro de téléphone mobile money invalide (format DRC attendu : 243 + 9 chiffres).", status.HTTP_400_BAD_REQUEST)
            # Contrat réel PawaPay V2 : payer.accountDetails.{phoneNumber, provider} (voir docs.pawapay.io/v2)
            try:
                status_code, body = _http_post_json(
                    _pawapay_deposits_url(),
                    {"Authorization": f"Bearer {token}"},
                    {
                        "depositId": reference,
                        "amount": str(amount_cdf),
                        "currency": "CDF",
                        "payer": {
                            "type": "MMO",
                            "accountDetails": {"phoneNumber": phone, "provider": network},
                        },
                        "statementDescription": "Virunga Smart Energy - recharge",
                    },
                )
            except Exception as exc:  # pragma: no cover - dépend du réseau
                logger.exception("Appel PawaPay impossible")
                return self._fail(recharge, "Le service de paiement mobile money ne répond pas. Aucun montant n'a été débité ; réessayez dans quelques minutes.", status.HTTP_502_BAD_GATEWAY)
            deposit_status = str(body.get("status") or "") if isinstance(body, dict) else ""
            # Le dépôt est accepté pour traitement : l'abonné autorise ensuite sur SON téléphone (USSD).
            if deposit_status.upper() not in ("ACCEPTED", "SUBMITTED", "COMPLETED"):
                # Refusé d'emblée : la recharge ne doit pas rester indéfiniment en attente.
                return self._fail(recharge, "Le dépôt n'a pas été accepté par PawaPay. Aucun paiement n'a été débité.", status.HTTP_502_BAD_GATEWAY)
            return Response({
                "provider": "pawapay", "deposit_id": reference, "http_status": status_code,
                "status": deposit_status, "accepted": True,
                "detail": "Demande de dépôt mobile money envoyée. Autorisez le paiement sur VOTRE téléphone (prompt USSD de l'opérateur).",
            }, status=status.HTTP_202_ACCEPTED)

        secret = os.getenv("FLUTTERWAVE_SECRET_KEY", "")
        if not secret:
            return self._fail(recharge, "Paiement par carte momentanément indisponible (Flutterwave non configuré). Aucun montant n'a été débité.", status.HTTP_503_SERVICE_UNAVAILABLE)
        # Flutterwave exige une vraie adresse e-mail (reçu de paiement) : jamais d'adresse inventée.
        customer_email = meter.subscriber_email or os.getenv("FLUTTERWAVE_CUSTOMER_EMAIL", "")
        if not customer_email:
            return self._fail(recharge, "Ajoutez une adresse e-mail à votre profil (Paramètres) pour payer par carte. Aucun montant n'a été débité.", status.HTTP_400_BAD_REQUEST)
        amount_usd = Decimal(amount_cdf) / CDF_PER_USD  # taux officiel 1 USD = 2500 FC
        customer = {
            "email": customer_email,
            "name": f"{meter.subscriber_first_name} {meter.subscriber_last_name}".strip(),
        }
        if serializer.validated_data.get("phone_number"):
            customer["phonenumber"] = serializer.validated_data["phone_number"]
        try:
            status_code, body = _http_post_json(
                FLUTTERWAVE_CHECKOUT,
                {"Authorization": f"Bearer {secret}"},
                {
                    "tx_ref": reference,
                    "amount": f"{amount_usd:.2f}",
                    "currency": "USD",
                    "redirect_url": os.getenv("FLUTTERWAVE_REDIRECT_URL", "") or request.build_absolute_uri("/api/payments/flutterwave/verify/"),
                    "customer": customer,
                },
            )
        except Exception as exc:  # pragma: no cover - dépend du réseau
            return self._fail(recharge, f"Échec de l'appel Flutterwave sandbox : {exc}", status.HTTP_502_BAD_GATEWAY)
        data = body.get("data") if isinstance(body, dict) else None
        link = data.get("link") if isinstance(data, dict) else None
        if not link:
            return self._fail(recharge, "Flutterwave n'a pas fourni de page de paiement. Aucun paiement n'a été débité.", status.HTTP_502_BAD_GATEWAY)
        return Response({"provider": "flutterwave", "tx_ref": reference, "http_status": status_code, "status": body.get("status"), "link": link, "detail": "Complétez le paiement sur la page sécurisée Flutterwave ; le crédit sera ajouté après confirmation."}, status=status.HTTP_202_ACCEPTED)


class FlutterwaveWebhookView(APIView):
    """Webhook Flutterwave signé : vérification, idempotence, traçabilité."""

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        configured_hash = os.getenv("FLW_SECRET_HASH", "")
        provided_hash = request.headers.get("verif-hash", "")
        if not configured_hash or not provided_hash or not hmac.compare_digest(configured_hash.encode(), provided_hash.encode()):
            return Response({"received": False, "error": "Signature webhook invalide."}, status=status.HTTP_401_UNAUTHORIZED)

        body = request.data if isinstance(request.data, dict) else {}
        data = body.get("data") if isinstance(body.get("data"), dict) else {}
        event_id = str(body.get("webhook_id") or data.get("id") or "")
        if not event_id:
            return Response({"received": False, "error": "Identifiant d'événement manquant."}, status=status.HTTP_400_BAD_REQUEST)

        # Idempotence : un même événement est rejoué sans insertion multiple
        PaymentEvent.objects.update_or_create(
            event_id=f"flutterwave:{event_id}",
            defaults={"provider": "FLUTTERWAVE", "status": str(data.get("status") or body.get("event") or "RECEIVED"), "payload": body},
        )

        tx_ref = str(data.get("tx_ref") or "")
        if tx_ref and str(data.get("status") or "").lower() == "successful":
            recharge = pending_recharge_by_reference(tx_ref)
            # Crédit uniquement si le montant et la devise confirmés couvrent la recharge.
            if recharge is not None and payment_covers_recharge(recharge, data.get("amount"), data.get("currency")):
                complete_pending_recharge(recharge)
        return Response({"received": True}, status=status.HTTP_200_OK)


class FlutterwaveRedirectView(APIView):
    """Retour de la page hébergée Flutterwave (redirect_url) : vérifie via l'API Flutterwave
    et complète la recharge en attente. Contrat réel : GET /v3/transactions/{id}/verify.
    Permet à la recharge carte Visa de se compléter SANS webhook externe (utile en local).

    Les paramètres de l'URL de retour sont contrôlés par le navigateur de l'abonné : ils ne
    prouvent rien. Seule la réponse de l'API Flutterwave (appel serveur à serveur) crédite."""

    authentication_classes = []
    permission_classes = [AllowAny]

    def _html(self, message: str, ok: bool) -> HttpResponse:
        color = "#059669" if ok else "#dc2626"
        title = "Paiement confirmé ✅" if ok else "Paiement non validé"
        return HttpResponse(
            f"<!doctype html><html lang='fr'><head><meta charset='utf-8'><title>Paiement — Virunga Smart Energy</title></head>"
            f"<body style='font-family:system-ui;text-align:center;padding:40px;background:#f8fafc'>"
            f"<div style='max-width:480px;margin:auto;background:#fff;border:1px solid #e2e8f0;border-radius:16px;padding:28px'>"
            f"<h2 style='color:{color}'>{title}</h2>"
            f"<p>{message}</p>"
            f"<a href='/' style='display:inline-block;margin-top:16px;background:#059669;color:#fff;padding:10px 18px;border-radius:8px;text-decoration:none'>Retour à mon espace abonné</a>"
            f"</div></body></html>"
        )

    def get(self, request):
        tx_ref = str(request.query_params.get("tx_ref", ""))
        transaction_id = str(request.query_params.get("transaction_id", ""))
        if not tx_ref:
            return self._html("Référence de transaction manquante : revenez à votre espace et réessayez.", False)

        recharge = pending_recharge_by_reference(tx_ref)
        if recharge is None:
            return self._html("Aucune recharge en attente pour cette référence.", False)

        secret = os.getenv("FLUTTERWAVE_SECRET_KEY", "")
        if not secret or not transaction_id.isdigit():
            return self._html("Le paiement n'a pas pu être vérifié auprès de Flutterwave. Aucun crédit n'a été ajouté.", False)
        try:
            _, body = _http_get_json(
                FLUTTERWAVE_VERIFY.format(id=transaction_id),
                {"Authorization": f"Bearer {secret}"},
            )
        except Exception:  # pragma: no cover - dépend du réseau
            return self._html("Flutterwave est momentanément injoignable. Aucun crédit n'a été ajouté ; réessayez dans un instant.", False)
        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, dict):
            data = {}
        verified = (
            str(data.get("status", "")).lower() == "successful"
            and str(data.get("tx_ref", "")) == tx_ref
            and payment_covers_recharge(recharge, data.get("amount"), data.get("currency"))
        )
        if verified:
            complete_pending_recharge(recharge)
            recharge.refresh_from_db()
            return self._html(f"Votre recharge de {float(recharge.energy_kwh)} kWh a été appliquée. Nouveau solde : {float(recharge.meter.balance_kwh)} kWh.", True)
        return self._html("Le paiement n'a pas été confirmé par Flutterwave. Aucun crédit n'a été ajouté.", False)


def _pawapay_digest_ok(request) -> bool:
    """Vérifie l'intégrité (Content-Digest) d'un callback PawaPay si la vérification est activée.

    La vérification RFC-9421 (signature asymétrique) reste optionnelle/en aval ; ici on valide
    que le corps reçu n'a pas été altéré, uniquement si PAWAPAY_VERIFY_CALLBACK=true.
    """
    if os.getenv("PAWAPAY_VERIFY_CALLBACK") != "true":
        return True
    header = request.META.get("HTTP_CONTENT_DIGEST", "")
    if not header:
        return False
    match = re.fullmatch(r"sha-(512|256)=:(.*):", header.strip())
    if not match:
        return False
    algo, digest_b64 = match.group(1), match.group(2)
    body_bytes = request.body
    if algo == "512":
        digest = base64.b64encode(hashlib.sha512(body_bytes).digest())
    else:
        digest = base64.b64encode(hashlib.sha256(body_bytes).digest())
    return hmac.compare_digest(digest, digest_b64.encode("utf-8"))


def _pawapay_fetch_deposit(deposit_id: str) -> tuple[int, dict]:
    """Statut d'un dépôt lu directement chez PawaPay (GET /v2/deposits/{depositId}).

    C'est la seule source de vérité avant de créditer : le callback entrant n'est pas
    authentifié par un secret partagé, son contenu seul ne suffit donc pas.
    """
    token = _pawapay_token()
    status_code, body = _http_get_json(f"{_pawapay_deposits_url()}/{deposit_id}", {"Authorization": f"Bearer {token}"})
    data = body.get("data", body) if isinstance(body, dict) else body
    if isinstance(data, list):
        data = data[0] if data else {}
    return status_code, data if isinstance(data, dict) else {}


def _settle_pawapay_deposit(recharge: Recharge, data: dict) -> str:
    """Applique à la recharge le statut confirmé par PawaPay. Retourne APPLIED, FAILED, MISMATCH ou PENDING."""
    deposit_status = str(data.get("status") or "").upper()
    if deposit_status in ("COMPLETED", "SUCCESSFUL"):
        same_deposit = str(data.get("depositId") or recharge.provider_reference) == recharge.provider_reference
        if not same_deposit or not payment_covers_recharge(recharge, data.get("amount") or data.get("depositedAmount"), data.get("currency")):
            return "MISMATCH"
        complete_pending_recharge(recharge)
        return "APPLIED"
    if deposit_status in ("FAILED", "REJECTED"):
        Recharge.objects.filter(pk=recharge.pk, status=Recharge.STATUS_PENDING).update(status=Recharge.STATUS_FAILED)
        return "FAILED"
    return "PENDING"


class PawaPayCallbackView(APIView):
    """Callback (webhook) PawaPay : réception du statut final d'un dépôt, idempotent.

    Le corps suit le format réel (docs.pawapay.io) : {depositId, status, customerMessage, ...}.
    Le callback ne fait que DÉCLENCHER une vérification : le statut et le montant sont relus
    chez PawaPay avant tout crédit. Retourne 200 dès que l'événement est enregistré.
    """

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        if not _pawapay_digest_ok(request):
            return Response({"received": False, "error": "Intégrité du callback invalide."}, status=status.HTTP_401_UNAUTHORIZED)

        body = request.data if isinstance(request.data, dict) else {}
        deposit_id = str(body.get("depositId") or "")
        if not deposit_id:
            return Response({"received": False, "error": "depositId manquant."}, status=status.HTTP_400_BAD_REQUEST)
        status_val = str(body.get("status") or "").upper()

        # Idempotence : un même depositId rejoué n'entre qu'une fois (pas de double crédit).
        PaymentEvent.objects.update_or_create(
            event_id=f"pawapay:{deposit_id}",
            defaults={"provider": "PAWAPAY", "status": status_val, "payload": body},
        )

        recharge = pending_recharge_by_reference(deposit_id)
        if recharge is None or not _pawapay_token():
            return Response({"received": True, "verified": False}, status=status.HTTP_200_OK)
        try:
            _, data = _pawapay_fetch_deposit(deposit_id)
        except Exception:  # pragma: no cover - dépend du réseau
            # PawaPay injoignable : la recharge reste en attente, le polling de statut la complétera.
            return Response({"received": True, "verified": False}, status=status.HTTP_200_OK)
        outcome = _settle_pawapay_deposit(recharge, data)
        return Response({"received": True, "verified": outcome != "PENDING", "outcome": outcome}, status=status.HTTP_200_OK)


class PawaPayDepositStatusView(APIView):
    """Statut d'un dépôt PawaPay — utile en local (sans exposer de callback) et pour la page d'attente.

    Interroge GET /v2/deposits/{depositId} (check-deposit-status) côté abonné authentifié.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, deposit_id: str):
        meter = require_subscriber_meter(request)
        recharge = Recharge.objects.filter(meter=meter, provider_reference=deposit_id).first()
        if recharge is None:
            return Response({"detail": "Dépôt introuvable pour cet abonné."}, status=status.HTTP_404_NOT_FOUND)

        result = {"deposit_id": deposit_id, "status": recharge.status}
        # Déjà soldée (par le callback, par exemple) : inutile de réinterroger PawaPay.
        if recharge.status == Recharge.STATUS_PENDING:
            if not _pawapay_token():
                return Response({"detail": "Paiement mobile money momentanément indisponible (PawaPay non configuré)."}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
            try:
                status_code, data = _pawapay_fetch_deposit(deposit_id)
            except Exception as exc:  # pragma: no cover - dépend du réseau
                return Response({"detail": f"Échec de la vérification du statut PawaPay : {exc}"}, status=status.HTTP_502_BAD_GATEWAY)
            outcome = _settle_pawapay_deposit(recharge, data)
            result.update({
                "http_status": status_code,
                "status": str(data.get("status") or "").upper(),
                "customer_message": data.get("customerMessage", ""),
                "provider_transaction_id": data.get("providerTransactionId", ""),
            })
            if outcome == "MISMATCH":
                result["failed"] = True
                result["detail"] = "Le montant confirmé par PawaPay ne correspond pas à la recharge demandée. Aucun crédit n'a été ajouté ; contactez le support."
            recharge.refresh_from_db()

        if recharge.status == Recharge.STATUS_APPLIED:
            meter.refresh_from_db()
            result.update({"applied": True, "recharge_id": recharge.id, "balance_kwh": float(meter.balance_kwh)})
        elif recharge.status == Recharge.STATUS_FAILED:
            result["failed"] = True
            result.setdefault("detail", "Paiement refusé par le réseau.")
        return Response(result)


class ReceiptView(APIView):
    """Téléchargement d'un reçu PDF réel après chaque recharge."""

    permission_classes = [IsAuthenticated]

    def get(self, request, recharge_id):
        # Un identifiant non numérique levait une ValueError (erreur 500) : 404 propre.
        if not str(recharge_id).isdigit():
            return Response({"detail": "Recharge introuvable."}, status=status.HTTP_404_NOT_FOUND)
        try:
            recharge = Recharge.objects.select_related("meter__sector").get(id=int(recharge_id))
        except Recharge.DoesNotExist:
            return Response({"detail": "Recharge introuvable."}, status=status.HTTP_404_NOT_FOUND)
        if not request.user.is_staff and recharge.meter.owner_open_id != request.user.username:
            return Response({"detail": "Cette recharge ne vous appartient pas."}, status=status.HTTP_403_FORBIDDEN)

        subscriber_name = f"{recharge.meter.subscriber_first_name} {recharge.meter.subscriber_last_name}".strip()
        pdf_bytes = generate_receipt_pdf(recharge, recharge.meter, subscriber_name)
        response = HttpResponse(pdf_bytes, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="recu-{recharge.id}.pdf"'
        return response


class AssistantView(APIView):
    """Agent IA : utilise DeepSeek (si configuré) sur les données réelles, sinon moteur de règles."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        question = str(request.data.get("question", "")).strip()
        if len(question) < 2:
            return Response({"answer": "Veuillez préciser votre question."}, status=status.HTTP_400_BAD_REQUEST)
        meter = subscriber_meter_for(request.user)
        if not meter:
            return Response({"answer": "Aucun compteur réel n'est associé à votre compte. Le mode DEMO ne peut pas fournir une réponse personnalisée."})
        # LLM DeepSeek : uniquement si une clé est configurée et hors mode test
        # (les tests restent déterministes sur le moteur de règles).
        if settings.DEEPSEEK_API_KEY and os.getenv("DJANGO_TESTING") != "true":
            try:
                answer = deepseek_chat(
                    system_prompt=assistant_system_prompt(meter),
                    user_question=question,
                    api_key=settings.DEEPSEEK_API_KEY,
                    base_url=settings.DEEPSEEK_BASE_URL,
                    model=settings.DEEPSEEK_MODEL,
                    timeout=settings.DEEPSEEK_TIMEOUT,
                )
                if answer:
                    return Response({"answer": answer, "engine": "deepseek"})
            except Exception as exc:
                # Repli honnête sur le moteur de règles si l'API est indisponible.
                return Response({
                    "answer": assistant_answer(meter, question),
                    "engine": "rules",
                    "note": f"DeepSeek momentanément indisponible : {exc}",
                })
        return Response({"answer": assistant_answer(meter, question), "engine": "rules"})


class AdminOverviewView(APIView):
    """Statistiques d'exploitation en lecture seule — uniquement des données réelles."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not request.user.is_staff:
            return Response({"detail": "Accès administrateur requis."}, status=status.HTTP_403_FORBIDDEN)
        check_heartbeats()
        total = Meter.objects.count()
        online = Meter.objects.filter(device_status="ONLINE").count()
        low_balance = Meter.objects.filter(balance_kwh__lt=5).count()
        # Calcul réel par secteur (agrégé en base)
        sectors = Sector.objects.annotate(
            total=Count("meters"),
            online=Count("meters", filter=Q(meters__device_status="ONLINE")),
            offline=Count("meters", filter=Q(meters__device_status="OFFLINE")),
        ).order_by("name")
        sector_rows = [
            {"name": sector.name, "territory": sector.territory, "online": sector.online, "offline": sector.offline, "total": sector.total}
            for sector in sectors
        ]
        open_alerts = Alert.objects.filter(acknowledged_at__isnull=True).count()
        fraud_attempts = Alert.objects.filter(kind="TOKEN_REUTILISE", created_at__gte=timezone.now() - timedelta(days=30)).count()
        return Response({
            "fraudAttempts30d": fraud_attempts,
            "totalMeters": total,
            "onlineMeters": online,
            "lowBalanceMeters": low_balance,
            "sectors": sector_rows,
            "openAlerts": open_alerts,
        })


DAILY_PERIODS = [
    ("Nuit", range(0, 6)),
    ("Matin", range(6, 12)),
    ("Après-midi", range(12, 18)),
    ("Soirée", range(18, 24)),
]

WEEKDAY_LABELS = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"]


def daily_consumption_breakdown(hourly_entries):
    """Répartit la consommation horaire en 4 périodes de la journée.

    Les données proviennent des télémétries persistées (aucune valeur inventée) :
    chaque entrée horaire est affectée à sa période selon son heure.
    """
    totals = {name: 0.0 for name, _ in DAILY_PERIODS}
    for entry in hourly_entries:
        hour = int(entry.get("label", "00:00")[:2])
        for name, hours in DAILY_PERIODS:
            if hour in hours:
                totals[name] += float(entry.get("kwh", 0.0))
                break
    return [{"label": name, "kwh": round(value, 3)} for name, value in totals.items()]


def weekly_consumption_breakdown(telemetry_rows, reference=None):
    """Consommation par jour calendaire sur les 7 derniers jours.

    L'énergie cumulée du compteur ne fait qu'augmenter : la consommation d'un
    jour = énergie au dernier relevé du jour − énergie au premier relevé du
    jour. Les jours sans relevé sont renvoyés à 0 kWh (aucune donnée inventée).
    """
    reference = timezone.localtime(reference or timezone.now())
    by_day = {}
    for row in telemetry_rows:
        key = timezone.localtime(row.applied_at).strftime("%Y-%m-%d")
        energy = float(row.energy_kwh)
        low, high = by_day.get(key, (None, None))
        by_day[key] = (
            energy if low is None else min(low, energy),
            energy if high is None else max(high, energy),
        )
    breakdown = []
    for index in range(6, -1, -1):
        day = (reference - timedelta(days=index)).date()
        key = day.strftime("%Y-%m-%d")
        low, high = by_day.get(key, (None, None))
        kwh = 0.0 if low is None else round(max(high - low, 0.0), 3)
        breakdown.append({"label": WEEKDAY_LABELS[day.weekday()], "date": key, "kwh": kwh})
    return breakdown


def hourly_series(telemetry_rows, recharges=None, start=None, end=None):
    """Série horaire : consommation = différence d'énergie cumulée.

    L'énergie du compteur est cumulée ; la consommation d'une heure est la différence
    entre le dernier relevé de cette heure et le dernier relevé connu avant elle.

    Avec ``start``/``end``, toutes les heures de la fenêtre sont rendues, dans l'ordre,
    sur une échelle de temps régulière :
    - heure couverte par des relevés : consommation mesurée ;
    - heures sans relevé ENTRE deux relevés : l'énergie mesurée entre ces deux relevés
      (exacte, le compteur est cumulatif) est répartie également sur la période et ces
      heures sont marquées ``estimated: true`` (index estimé), au lieu d'un pic
      artificiel sur la première heure après le trou ;
    - heures sans relevé avant le premier ou après le dernier : 0 kWh, ``no_data: true``.
    """
    first_by_hour, last_by_hour = {}, {}
    for row in telemetry_rows:
        key = timezone.localtime(row.applied_at).replace(minute=0, second=0, microsecond=0)
        energy = float(row.energy_kwh)
        first_by_hour.setdefault(key, energy)
        last_by_hour[key] = energy
    recharge_by_hour = {}
    for recharge in recharges or []:
        if recharge.applied_at:
            key = timezone.localtime(recharge.applied_at).replace(minute=0, second=0, microsecond=0)
            recharge_by_hour[key] = recharge.source

    if start is not None:
        hour = timezone.localtime(start).replace(minute=0, second=0, microsecond=0)
        last = timezone.localtime(end or timezone.now()).replace(minute=0, second=0, microsecond=0)
        slots = []
        while hour <= last:
            slots.append(hour)
            hour += timedelta(hours=1)
    else:
        # Sans fenêtre : du premier au dernier relevé, sans trou dans l'échelle de temps.
        slots = []
        if last_by_hour:
            hour, last = min(last_by_hour), max(last_by_hour)
            while hour <= last:
                slots.append(hour)
                hour += timedelta(hours=1)

    values = {key: {"kwh": 0.0, "no_data": True} for key in slots}
    known = sorted(last_by_hour)
    for index, key in enumerate(known):
        if index == 0:
            # Premier relevé de la fenêtre : seule la consommation interne à l'heure est connue.
            values[key] = {"kwh": max(last_by_hour[key] - first_by_hour[key], 0.0)}
            continue
        previous = known[index - 1]
        span = int((key - previous).total_seconds() // 3600)  # heures couvertes depuis le relevé précédent
        energy = max(last_by_hour[key] - last_by_hour[previous], 0.0)
        if span <= 1:
            values[key] = {"kwh": energy}
            continue
        share = energy / span
        for step in range(1, span + 1):
            values[previous + timedelta(hours=step)] = {"kwh": share, "estimated": True}

    points = []
    for key in slots:
        value = values.get(key, {"kwh": 0.0, "no_data": True})
        entry = {"label": key.strftime("%H:00"), "date": key.strftime("%Y-%m-%d"), "kwh": round(value["kwh"], 3)}
        if value.get("no_data"):
            entry["no_data"] = True
        if value.get("estimated"):
            entry["estimated"] = True
        if key in recharge_by_hour:
            entry["recharge"] = recharge_by_hour[key]
        points.append(entry)
    return points


def daily_series(telemetry_rows, start_date, end_date, weekday_labels=False):
    """Série journalière entre deux dates incluses.

    Chaque jour = énergie au dernier relevé du jour − énergie au premier relevé.
    Un jour sans relevé vaut 0 kWh (aucune donnée inventée).
    """
    by_day = {}
    for row in telemetry_rows:
        key = timezone.localtime(row.applied_at).strftime("%Y-%m-%d")
        energy = float(row.energy_kwh)
        low, high = by_day.get(key, (None, None))
        by_day[key] = (
            energy if low is None else min(low, energy),
            energy if high is None else max(high, energy),
        )
    points = []
    for offset in range((end_date - start_date).days + 1):
        day = start_date + timedelta(days=offset)
        key = day.strftime("%Y-%m-%d")
        low, high = by_day.get(key, (None, None))
        kwh = 0.0 if low is None else round(max(high - low, 0.0), 3)
        points.append(
            {
                "label": WEEKDAY_LABELS[day.weekday()] if weekday_labels else day.strftime("%d/%m"),
                "date": key,
                "kwh": kwh,
            }
        )
    return points


class BudgetView(APIView):
    """Lecture et mise à jour du plafond de consommation (mode budget)."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        meter = require_subscriber_meter(request)
        budget = getattr(meter, "budget", None)
        meter.refresh_from_db()
        return Response({
            "limit_kwh": float(budget.limit_kwh) if budget else 0,
            "warning_percentage": budget.warning_percentage if budget else 80,
            "balance_kwh": float(meter.balance_kwh),
        })

    def post(self, request):
        meter = require_subscriber_meter(request)
        try:
            limit = Decimal(str(request.data.get("limit_kwh", "")))
        except (TypeError, ValueError, ArithmeticError):
            return Response({"detail": "Plafond invalide."}, status=status.HTTP_400_BAD_REQUEST)
        if limit <= 0 or limit > 100000:
            return Response({"detail": "Plafond hors limites (0–100 000 kWh)."}, status=status.HTTP_400_BAD_REQUEST)
        # Seuil d'avertissement : validé AVANT toute écriture, puis persisté.
        # Avant, il était accepté par l'API puis silencieusement ignoré (la base
        # gardait 80 % quoi qu'envoie le client) : la mise à jour n'était pas fidèle.
        warning = None
        raw_warning = request.data.get("warning_percentage")
        if raw_warning not in (None, ""):
            try:
                warning = int(raw_warning)
            except (TypeError, ValueError):
                return Response({"detail": "Seuil d'avertissement invalide (pourcentage de 1 à 100)."}, status=status.HTTP_400_BAD_REQUEST)
            if not 1 <= warning <= 100:
                return Response({"detail": "Seuil d'avertissement hors limites (1 à 100 %)."}, status=status.HTTP_400_BAD_REQUEST)
        budget, created = BudgetSetting.objects.get_or_create(meter=meter, defaults={"limit_kwh": limit})
        if created:
            if warning is not None:
                budget.warning_percentage = warning
            budget.save()
        else:
            budget.limit_kwh = limit
            fields = ["limit_kwh"]
            if warning is not None:
                budget.warning_percentage = warning
                fields.append("warning_percentage")
            budget.save(update_fields=fields)
        detect_anomalies(meter)
        meter.refresh_from_db()
        return Response({"limit_kwh": float(budget.limit_kwh), "warning_percentage": budget.warning_percentage, "balance_kwh": float(meter.balance_kwh)}, status=status.HTTP_200_OK)


class EnergyPlanViewSet(viewsets.ViewSet):
    """Programmes d'énergie de l'abonné : « je veux utiliser X kWh ».

    Deux modes : DAILY (objectif pour la journée en cours) et WINDOW (objectif
    pour une plage horaire journalière, ex. 18 h–22 h). Le suivi renvoyé est
    calculé en direct depuis les télémétries ; le programme avertit mais ne coupe
    jamais l'alimentation (la coupure reste régie par le solde).
    """

    permission_classes = [IsAuthenticated]

    def _meter(self, request):
        return require_subscriber_meter(request)

    def _plan_or_404(self, request, pk):
        meter = self._meter(request)
        plan = meter.energy_plans.filter(pk=pk).first()
        if plan is None:
            return None, Response({"detail": "Programme d'énergie introuvable."}, status=status.HTTP_404_NOT_FOUND)
        return plan, None

    @staticmethod
    def _parse_target(raw):
        try:
            target = Decimal(str(raw))
        except (TypeError, ValueError, ArithmeticError):
            return None, "Objectif invalide : indiquez un nombre de kWh."
        if target <= 0 or target > 100000:
            return None, "Objectif hors limites (0–100 000 kWh)."
        return target.quantize(Decimal("0.001")), None

    @staticmethod
    def _parse_hours(mode, start_raw, end_raw):
        """Heures de la plage horaire : obligatoires et cohérentes en mode WINDOW."""
        if mode != EnergyPlan.MODE_WINDOW:
            return (None, None, None)
        try:
            start = int(start_raw)
            end = int(end_raw)
        except (TypeError, ValueError):
            return (None, None, "Précisez l'heure de début et l'heure de fin (0 à 23).")
        if not (0 <= start <= 23) or not (0 <= end <= 23):
            return (None, None, "Les heures doivent être comprises entre 0 et 23.")
        if start >= end:
            return (None, None, "L'heure de début doit précéder l'heure de fin (une plage par jour, sans chevaucher minuit).")
        return (start, end, None)

    @staticmethod
    def _parse_warning(raw):
        if raw in (None, ""):
            return 80, None
        try:
            value = int(raw)
        except (TypeError, ValueError):
            return None, "Seuil d'avertissement invalide (pourcentage de 1 à 100)."
        if not 1 <= value <= 100:
            return None, "Seuil d'avertissement hors limites (1 à 100 %)."
        return value, None

    def list(self, request):
        meter = self._meter(request)
        return Response({
            "plans": energy_plan_states(meter),
            "max_plans": PLAN_MAX_PER_METER,
            "modes": [{"code": EnergyPlan.MODE_DAILY, "label": "Aujourd'hui"},
                      {"code": EnergyPlan.MODE_WINDOW, "label": "Plage horaire"}],
        })

    def create(self, request):
        meter = self._meter(request)
        if meter.energy_plans.count() >= PLAN_MAX_PER_METER:
            return Response({"detail": f"Vous avez déjà {PLAN_MAX_PER_METER} programmes d'énergie. Supprimez-en un pour en créer un nouveau."},
                            status=status.HTTP_400_BAD_REQUEST)
        mode = str(request.data.get("mode") or EnergyPlan.MODE_DAILY).upper()
        if mode not in dict(EnergyPlan.MODE_CHOICES):
            return Response({"detail": "Mode invalide (DAILY ou WINDOW)."}, status=status.HTTP_400_BAD_REQUEST)
        target, error = self._parse_target(request.data.get("target_kwh"))
        if error:
            return Response({"detail": error}, status=status.HTTP_400_BAD_REQUEST)
        start_hour, end_hour, error = self._parse_hours(mode, request.data.get("start_hour"), request.data.get("end_hour"))
        if error:
            return Response({"detail": error}, status=status.HTTP_400_BAD_REQUEST)
        warning, error = self._parse_warning(request.data.get("warning_percentage"))
        if error:
            return Response({"detail": error}, status=status.HTTP_400_BAD_REQUEST)

        plan = EnergyPlan.objects.create(
            meter=meter, mode=mode, target_kwh=target, warning_percentage=warning,
            start_hour=start_hour, end_hour=end_hour,
        )
        # Un programme peut être déjà dépassé (objectif plus bas que la consommation du jour) :
        # l'alerte correspondante est créée immédiatement.
        dispatch_alerts(meter, evaluate_energy_plans(meter))
        return Response(energy_plan_status(plan), status=status.HTTP_201_CREATED)

    def partial_update(self, request, pk=None):
        plan, error_response = self._plan_or_404(request, pk)
        if error_response is not None:
            return error_response
        mode = str(request.data.get("mode") or plan.mode).upper()
        if mode not in dict(EnergyPlan.MODE_CHOICES):
            return Response({"detail": "Mode invalide (DAILY ou WINDOW)."}, status=status.HTTP_400_BAD_REQUEST)
        target = plan.target_kwh
        if "target_kwh" in request.data:
            target, error = self._parse_target(request.data.get("target_kwh"))
            if error:
                return Response({"detail": error}, status=status.HTTP_400_BAD_REQUEST)
        if mode == EnergyPlan.MODE_WINDOW:
            start_hour, end_hour, error = self._parse_hours(
                mode,
                request.data.get("start_hour", plan.start_hour),
                request.data.get("end_hour", plan.end_hour),
            )
            if error:
                return Response({"detail": error}, status=status.HTTP_400_BAD_REQUEST)
        else:
            start_hour, end_hour = None, None
        warning = plan.warning_percentage
        if "warning_percentage" in request.data:
            warning, error = self._parse_warning(request.data.get("warning_percentage"))
            if error:
                return Response({"detail": error}, status=status.HTTP_400_BAD_REQUEST)
        is_active = plan.is_active
        if "is_active" in request.data:
            raw = request.data.get("is_active")
            is_active = raw if isinstance(raw, bool) else str(raw).lower() in ("true", "1", "oui")

        plan.mode = mode
        plan.target_kwh = target
        plan.warning_percentage = warning
        plan.start_hour = start_hour
        plan.end_hour = end_hour
        plan.is_active = is_active
        plan.save()
        return Response(energy_plan_status(plan))

    def destroy(self, request, pk=None):
        plan, error_response = self._plan_or_404(request, pk)
        if error_response is not None:
            return error_response
        # Les alertes de quota désignent CE programme par son identifiant
        # (« PLAN_QUOTA_DEPASSE_<id> ») : sans lui elles deviennent orphelines et
        # resteraient affichées comme alertes en cours sur un objectif supprimé.
        # Elles partent donc avec le programme : la suppression est répercutée
        # fidèlement en base, comme le reste de son cycle de vie.
        meter = plan.meter
        plan_id = plan.id
        plan.delete()
        Alert.objects.filter(
            meter=meter,
            kind__in=[f"PLAN_QUOTA_DEPASSE_{plan_id}", f"PLAN_QUOTA_APPROCHE_{plan_id}"],
        ).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class DashboardViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated]

    def list(self, request):
        # Aucune donnée inventée : un compte sans compteur rattaché reçoit 403.
        meter = require_subscriber_meter(request)
        check_heartbeats()
        meter.refresh_from_db()
        pending_command = meter.relay_commands.filter(status=RelayCommand.PENDING).first()

        # Consommation des dernières 24 h, heure par heure, avec annotations de recharge.
        # L'énergie est CUMULÉE : la consommation d'une heure = différence d'énergie
        # cumulée entre la fin de l'heure et la fin de l'heure précédente.
        since = timezone.now() - timedelta(hours=24)
        telemetry_rows = list(meter.telemetry.filter(applied_at__gte=since).order_by("applied_at"))
        recharges_24h = meter.recharges.filter(status=Recharge.STATUS_APPLIED, applied_at__gte=since)
        # Même calcul que /api/consumption/?period=24h (une seule implémentation, heure locale).
        consumption = hourly_series(telemetry_rows, recharges_24h, start=since)

        # Répartition pour les camemberts : journalière (4 périodes) et
        # hebdomadaire (7 jours calendaires), calculées depuis les télémétries
        # persistées — jamais de valeur inventée.
        consumption_daily = daily_consumption_breakdown(consumption)
        week_rows = list(meter.telemetry.filter(applied_at__gte=timezone.now() - timedelta(days=7)).order_by("applied_at"))
        consumption_weekly = weekly_consumption_breakdown(week_rows)

        budget = getattr(meter, "budget", None)
        credit = credit_status(meter)
        last_telemetry = meter.telemetry.order_by("-applied_at").first()
        return Response({
            "mode": "DEMO" if meter.is_demo else "PERSISTED",
            "meter": {"id": meter.meter_id, "location": meter.sector.territory, "sector": meter.sector.name,
                      "device_status": meter.device_status, "relay_status": meter.relay_status == "ON",
                      "signal_strength": meter.signal_gsm, "firmware_version": meter.firmware_version},
            "telemetry": {"voltage": float(meter.voltage_v), "current": float(meter.current_a), "power": float(meter.power_w),
                          "energy_consumed": float(meter.energy_kwh)},
            "balance": {"kwh": float(meter.balance_kwh), "cdf": float(meter.balance_kwh * CDF_PER_KWH), "usd": float(meter.balance_kwh * USD_PER_KWH)},
            "cdf_per_usd": float(CDF_PER_USD),
            "tariff": {"cdf_per_kwh": float(CDF_PER_KWH), "usd_per_kwh": float(USD_PER_KWH)},
            "credit": {"percent": credit["percent"], "reference_kwh": credit["reference_kwh"],
                       "threshold": credit["threshold"], "thresholds": list(CREDIT_THRESHOLDS)},
            "notifications": notification_channels(meter),
            "estimate_hours": estimate_hours(meter),
            "consumption": consumption,
            "consumption_daily": consumption_daily,
            # Avis publiés par l'exploitant (coupures, maintenance) pour le secteur du compteur.
            "broadcasts": [
                {"id": b.id, "kind": b.kind, "title": b.title, "body": b.body,
                 "starts_at": b.starts_at, "ends_at": b.ends_at, "published_at": b.published_at,
                 "sector": b.sector.name if b.sector else None}
                for b in visible_broadcasts(meter)
            ],
            "consumption_weekly": consumption_weekly,
            "budget": {"used_kwh": round(sum(item["kwh"] for item in consumption), 3),
                       "limit_kwh": float(budget.limit_kwh) if budget else 0},
            "energy_plans": energy_plan_states(meter),
            "recharges": [
                {"id": str(recharge.id), "source": recharge.source, "energy_kwh": float(recharge.energy_kwh), "status": recharge.status,
                 "applied_at": recharge.applied_at.isoformat() if recharge.applied_at else None,
                 "synced_at": recharge.synced_at.isoformat()}
                for recharge in meter.recharges.filter(status=Recharge.STATUS_APPLIED).order_by("-applied_at")[:10]
            ],
            "alerts": [
                {"id": alert.id, "kind": alert.kind, "severity": alert.severity, "message": alert.message, "created_at": alert.created_at.isoformat()}
                for alert in meter.alerts.filter(acknowledged_at__isnull=True)[:10]
            ],
            "last_telemetry_at": last_telemetry.applied_at.isoformat() if last_telemetry else None,
            "relay_command": {"id": pending_command.id, "desired_state": pending_command.requested_state, "status": pending_command.status} if pending_command else None,
        })


class AlertAcknowledgeView(APIView):
    """L'abonné marque une alerte comme lue : elle quitte la liste des alertes ouvertes."""

    permission_classes = [IsAuthenticated]

    def post(self, request, alert_id: int):
        meter = require_subscriber_meter(request)
        updated = meter.alerts.filter(pk=alert_id, acknowledged_at__isnull=True).update(acknowledged_at=timezone.now())
        if not updated and not meter.alerts.filter(pk=alert_id).exists():
            return Response({"detail": "Alerte introuvable."}, status=status.HTTP_404_NOT_FOUND)
        notify_telemetry_refresh(meter)
        return Response({"acknowledged": True, "open_alerts": meter.alerts.filter(acknowledged_at__isnull=True).count()})


class SubscriberProfileView(APIView):
    """Coordonnées de contact de l'abonné (destinataires des alertes) et état des canaux."""

    permission_classes = [IsAuthenticated]

    def _payload(self, meter) -> dict:
        return {**subscriber_payload(meter), "channels": notification_channels(meter)}

    def get(self, request):
        meter = require_subscriber_meter(request)
        return Response(self._payload(meter))

    def post(self, request):
        meter = require_subscriber_meter(request)
        serializer = SubscriberProfileSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        profile = subscriber_for(meter)
        if profile is not None:
            # Source de vérité : le profil Subscriber, recopié ensuite sur le compteur.
            if "email" in data:
                profile.email = data["email"]
            if "phone" in data:
                profile.whatsapp_phone = to_e164(data["phone"]) or data["phone"]
            if "phone_2" in data:
                profile.whatsapp_phone_2 = to_e164(data["phone_2"]) or data["phone_2"]
            if "address" in data:
                profile.address = data["address"]
            profile.save(update_fields=["email", "whatsapp_phone", "whatsapp_phone_2", "address", "updated_at"])
            sync_meter_identity(profile)
        else:
            # Compteur sans profil (comptes antérieurs à l'inscription) : seules les copies existent.
            fields = []
            for name in ("email", "phone", "address"):
                if name in data:
                    setattr(meter, f"subscriber_{name}", data[name])
                    fields.append(f"subscriber_{name}")
            if fields:
                meter.save(update_fields=fields)
        meter.refresh_from_db()
        return Response(self._payload(meter))


class DeviceListView(APIView):
    """Appareils connectés au compteur de l'abonné (page « Appareils »).

    Les lignes proviennent de champs persistés (état du compteur, fraîcheur de la
    télémétrie, signal GSM, dernière commande de relais) ; le champ ``origin``
    de chaque appareil indique sa source. Aucune donnée n'est inventée.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        meter = require_subscriber_meter(request)
        devices = connected_devices(meter)
        return Response(
            {
                "meter_id": meter.meter_id,
                "count": len(devices),
                "online": sum(1 for device in devices if device["state"] == "CONNECTE"),
                "devices": devices,
            }
        )


MAX_RANGE_DAYS = 92


class ConsumptionView(APIView):
    """Série de consommation de la période choisie (page « Consommation »).

    Périodes acceptées : ``24h`` (points horaires), ``7j``, ``30j`` (points
    journaliers) et ``custom`` avec ``from`` / ``to`` au format AAAA-MM-JJ
    (92 jours maximum). Les points proviennent des télémétries réellement
    persistées du compteur : aucun point n'est extrapolé, une journée sans
    relevé ressort à 0 kWh.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        meter = require_subscriber_meter(request)
        period = (request.query_params.get("period") or "24h").strip().lower()
        today = timezone.localdate()

        if period in {"24h", "24"}:
            since = timezone.now() - timedelta(hours=24)
            rows = list(
                meter.telemetry.filter(applied_at__gte=since).order_by("applied_at")
            )
            recharges = meter.recharges.filter(
                status=Recharge.STATUS_APPLIED, applied_at__gte=since
            )
            points = hourly_series(rows, recharges, start=since)
            start = end = today
            granularity, label = "hour", "Dernières 24 h"
        elif period in {"7j", "7", "30j", "30"}:
            days = 7 if period in {"7j", "7"} else 30
            start = today - timedelta(days=days - 1)
            end = today
            rows = list(
                meter.telemetry.filter(
                    applied_at__date__gte=start, applied_at__date__lte=end
                ).order_by("applied_at")
            )
            points = daily_series(rows, start, end, weekday_labels=days <= 7)
            granularity, label = "day", f"{days} derniers jours"
        elif period == "custom":
            raw_from = (request.query_params.get("from") or "").strip()
            raw_to = (request.query_params.get("to") or "").strip()
            try:
                start = date.fromisoformat(raw_from)
                end = date.fromisoformat(raw_to)
            except ValueError:
                return Response(
                    {
                        "detail": "Dates attendues au format AAAA-MM-JJ "
                        "(paramètres « from » et « to »)."
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if end < start:
                return Response(
                    {"detail": "La date de fin doit suivre la date de début."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if (end - start).days + 1 > MAX_RANGE_DAYS:
                return Response(
                    {"detail": f"Période limitée à {MAX_RANGE_DAYS} jours."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            rows = list(
                meter.telemetry.filter(
                    applied_at__date__gte=start, applied_at__date__lte=end
                ).order_by("applied_at")
            )
            points = daily_series(
                rows, start, end, weekday_labels=(end - start).days <= 6
            )
            granularity, label = "day", "Période personnalisée"
        else:
            return Response(
                {"detail": "Période inconnue (valeurs : 24h, 7j, 30j, custom)."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        total = round(sum(float(point["kwh"]) for point in points), 3)
        return Response(
            {
                "period": period,
                "label": label,
                "granularity": granularity,
                "from": start.isoformat(),
                "to": end.isoformat(),
                "days": (end - start).days + 1,
                "total_kwh": total,
                "max_kwh": max((float(point["kwh"]) for point in points), default=0.0),
                "points": points,
            }
        )


class NotificationTestView(APIView):
    """Envoie un message d'essai sur les canaux prêts et rapporte le résultat réel de chacun."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "notification_test"

    def post(self, request):
        meter = require_subscriber_meter(request)
        credit = credit_status(meter)
        level = f"{credit['percent']:.0f} %" if credit["percent"] is not None else "inconnu"
        results = send_notification(
            meter,
            f"Virunga Smart Energy — message d'essai (compteur {meter.meter_id})",
            f"Message d'essai Virunga Smart Energy. Compteur {meter.meter_id} : solde {Decimal(str(meter.balance_kwh)):.2f} kWh, niveau de crédit {level}.",
            purpose="ESSAI",
        )
        return Response({"results": results})


class RelayCommandView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = RelayCommandRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        meter = require_subscriber_meter(request)
        desired_state = serializer.validated_data["desired_state"]
        if desired_state == RelayCommand.ON and meter.balance_kwh <= 0:
            return Response({"detail": "Solde épuisé : rechargez votre crédit pour rétablir le courant."}, status=status.HTTP_409_CONFLICT)
        with transaction.atomic():
            meter.relay_commands.filter(status=RelayCommand.PENDING).update(status=RelayCommand.SUPERSEDED)
            command = RelayCommand.objects.create(meter=meter, requested_state=desired_state, requested_by=request.user.username)
        return Response({"id": command.id, "status": command.status, "desired_state": command.requested_state, "message": "Commande enregistrée. Elle sera fournie au compteur lors de sa prochaine télémétrie HTTPS signée."}, status=status.HTTP_202_ACCEPTED)


class NewsViewSet(viewsets.ModelViewSet):
    serializer_class = NewsArticleSerializer

    def get_permissions(self):
        if self.action in ["list", "retrieve"]:
            return [AllowAny()]
        return [IsAuthenticated()]

    def get_queryset(self):
        queryset = NewsArticle.objects.all()
        if self.request.user.is_authenticated and self.request.user.is_staff:
            return queryset
        return queryset.filter(is_published=True)

    def _require_staff(self):
        if not self.request.user.is_staff:
            raise PermissionDenied("Accès administrateur requis.")

    def perform_create(self, serializer):
        self._require_staff()
        serializer.save()

    def perform_update(self, serializer):
        self._require_staff()
        serializer.save()

    def perform_destroy(self, instance):
        self._require_staff()
        instance.delete()
