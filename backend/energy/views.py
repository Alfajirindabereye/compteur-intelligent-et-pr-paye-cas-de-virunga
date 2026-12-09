import hmac
import logging
import os
import re
import uuid
from datetime import timedelta
from decimal import ROUND_DOWN, Decimal

from django.conf import settings
from django.contrib.auth import authenticate
from django.db import IntegrityError, OperationalError, transaction
from django.db.models import Count, Q
from django.http import HttpResponse
from django.core.cache import cache
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from . import payments
from .accounts import (
    ACCESS_TOKEN_TTL,
    LOGIN_FAILED_DETAIL,
    SessionError,
    authenticate_by_name,
    compose_address,
    issue_admin_session,
    revoke_all_sessions,
    rotate_admin_refresh_token,
    secret_code_problems,
    unknown_identity_check,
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
from .broadcasts import visible_broadcasts
from .consumption import (daily_consumption_breakdown, daily_series, hourly_readings, hourly_series, local_day_start,
                          weekly_consumption_breakdown)
from .ingestion import apply_live_state, device_reply, is_newest, store_reading
from .models import Alert, BudgetSetting, EnergyPlan, Meter, NewsArticle, PaymentEvent, Recharge, RelayCommand, Sector, Subscriber
from .code_reset import (FORGOT_NEUTRAL_DETAIL, INVALID_LINK_DETAIL, has_reset_channel, reset_link,
                         send_reset_link, subscriber_for_token)
from .notifications import dispatch_alerts, notification_channels, run_in_background, send_notification, to_e164
from .telegram import link_state as telegram_link_state
from .pagination import StandardPagination, paginate
from .relay_commands import COMMAND_RATE_LIMIT, IdempotencyConflict, TooManyCommands
from .relay_commands import create_command as create_relay_command
from .relay_commands import describe as describe_relay_command
from .permissions import IsAdministrator, IsSubscriber
from .security import ADMIN_LOCK_SECONDS, admin_lock_remaining
from .serializers import (
    BATCH_MAX_RECORDS,
    BUFFERED_MAX_AGE,
    AdminLoginSerializer,
    CodeForgotSerializer,
    CodeResetSerializer,
    AssistantQuestionSerializer,
    BudgetSerializer,
    ConsumptionQuerySerializer,
    EnergyPlanSerializer,
    ManualTokenApplySerializer,
    ManualTokenIssueSerializer,
    NewsArticleSerializer,
    PaymentInitiateSerializer,
    RelayCommandInputSerializer,
    SubscriberLoginSerializer,
    SubscriberProfileSerializer,
    SubscriberRegisterSerializer,
    TelemetryPayloadSerializer,
    TokenRefreshSerializer,
)
from .services import (
    CDF_PER_KWH,
    CDF_PER_USD,
    CREDIT_THRESHOLDS,
    PLAN_MAX_PER_METER,
    USD_PER_KWH,
    apply_recharge,
    backup_token_problem,
    assistant_answer,
    assistant_system_prompt,
    check_heartbeats,
    complete_pending_recharge,
    record_contact,
    record_keypad_tokens,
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
    meter_secret,
    notify_telemetry_refresh,
    parse_manual_token,
    payment_covers_recharge,
    pending_credits,
    pending_recharge_by_reference,
    relay_off_reason,
    verify_signature,
)


logger = logging.getLogger(__name__)


REFRESH_COOKIE_NAME = "vse_refresh"
# Session du personnel (connexion « Espace personnel ») : cookie HTTP-only de session.
ADMIN_REFRESH_COOKIE_NAME = "vse_admin_refresh"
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
    # Secure dès que le site est servi en HTTPS (production) ; en HTTP local, le navigateur
    # refuserait un cookie Secure.
    secure = settings.HTTPS or (request.is_secure() if request is not None else not settings.DEBUG)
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
    # Nouvelle session à chaque connexion : la session déjà présente dans ce navigateur
    # (cookie) est révoquée, jamais réutilisée.
    previous = request.COOKIES.get(REFRESH_COOKIE_NAME, "")
    if previous:
        revoke_refresh_token(previous)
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
            # server_time : un compteur à l'horloge dérivée (message « trop ancien » ou « dans le
            # futur ») se recale et renvoie ses mesures au lieu de les perdre.
            return Response({"accepted": False, "errors": serializer.errors, "server_time": timezone.now().isoformat()},
                            status=status.HTTP_400_BAD_REQUEST)

        payload = serializer.validated_data
        reported_relay = RelayCommand.ON if payload["relay_status"] else RelayCommand.OFF
        try:
            with transaction.atomic():
                meter = Meter.objects.select_for_update().get(meter_id=payload["meter_id"])
                last_known = meter.telemetry.order_by("-applied_at").values_list("applied_at", flat=True).first()
                # Unicité du message_id : le champ est unique en base (rejet 409).
                telemetry = store_reading(meter, payload)
                recovered = record_contact(meter)
                # Codes saisis au clavier : AVANT les crédits (un code de secours saisi rend sa
                # recharge livrée, elle ne doit plus être renvoyée au compteur).
                keypad_acks, keypad_alerts = record_keypad_tokens(meter, payload.get("keypad_tokens") or [])
                if is_newest(meter, payload, last_known):
                    credits, pending_command, new_alerts = apply_live_state(
                        meter, payload, payload.get("credit_acks") or [], payload.get("command_acks") or [],
                        payload.get("command_received") or [])
                else:
                    # Mesure arrivée en retard (réseau lent, réessai) : gardée dans l'historique,
                    # mais elle ne remplace pas l'état courant, plus récent.
                    credits = pending_credits(meter, payload.get("credit_acks") or [])
                    pending_command, new_alerts, reported_relay = (
                        meter.relay_commands.filter(status__in=RelayCommand.ACTIVE).first(), [], None)
                if recovered is not None:
                    new_alerts = [*new_alerts, recovered]
                new_alerts = [*new_alerts, *keypad_alerts]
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
            **device_reply(meter, reported_relay, pending_command, credits, telemetry.id, keypad_acks),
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
                {"accepted": False, "error": f"Lot attendu : meter_id et 1 à {BATCH_MAX_RECORDS} mesures (records).",
                 "server_time": timezone.now().isoformat()},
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
                            last_ref = store_reading(meter, payload).id
                        stored.append(payload)
                        results[index] = {"index": index, "status": "stored"}
                    except IntegrityError:
                        results[index] = {"index": index, "status": "duplicate"}
                acked = sorted({ack for _, payload in valid for ack in payload.get("credit_acks") or []})
                command_acks = sorted({str(ack) for _, payload in valid for ack in payload.get("command_acks") or []})
                command_received = sorted({str(ack) for _, payload in valid for ack in payload.get("command_received") or []})
                keypad_acks, keypad_alerts = record_keypad_tokens(
                    meter, {sequence for _, payload in valid for sequence in payload.get("keypad_tokens") or []})
                recovered = record_contact(meter) if valid else None
                newest = stored[-1] if stored else None
                if newest and is_newest(meter, newest, last_known):
                    live = newest
                    credits, pending_command, new_alerts = apply_live_state(meter, newest, acked, command_acks, command_received)
                else:
                    credits = pending_credits(meter, acked)
                if recovered is not None:
                    new_alerts = [*new_alerts, recovered]
                new_alerts = [*new_alerts, *keypad_alerts]
        except Meter.DoesNotExist:
            return Response({"accepted": False, "error": "Compteur inconnu."}, status=status.HTTP_404_NOT_FOUND)
        except OperationalError:
            return Response({"accepted": False, "error": "Base temporairement verrouillée, réessayez."}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        if stored or recovered is not None:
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
            **device_reply(meter, reported_relay, pending_command, credits, last_ref, keypad_acks),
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
            check = (verify_secret(account, data["secret_code"]) if account
                     else unknown_identity_check(f"meter|{data['meter_code']}"))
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

        if not Meter.objects.filter(subscriber_code=data["meter_code"]).exists():
            return Response(
                {"detail": "Ce code compteur est inconnu. Vérifiez le code à 20 chiffres fourni par Virunga.",
                 "meter_code": ["Code compteur inconnu."]},
                status=status.HTTP_404_NOT_FOUND,
            )

        with transaction.atomic():
            # Compteur verrouillé : deux inscriptions simultanées du même compteur sont
            # traitées l'une après l'autre (la seconde reçoit 409 au lieu d'une erreur 500).
            # of=("self",) : seul le compteur est verrouillé, pas la ligne de son secteur.
            meter = Meter.objects.select_for_update(of=("self",)).select_related("sector").get(subscriber_code=data["meter_code"])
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


def _safe_next(requested: str, staff: bool) -> str:
    """Page où envoyer la personne après connexion, décidée par le serveur.

    Personnel : l'administration de l'application (``/admin``, ou une de ses sous-pages
    demandée avant la connexion). Autre compte : son tableau de bord (``/``). Jamais une
    adresse extérieure ni l'adresse du back-office (``ADMIN_URL_PATH``).
    """
    if not staff:
        return "/"
    path = (requested or "").strip()
    if re.fullmatch(r"/admin(/[A-Za-z0-9_\-/]*)?", path) and "//" not in path:
        return path
    return "/admin"


class AdminLoginView(APIView):
    """Connexion du personnel (``/connexion?espace=personnel``) : compte Django ``is_staff``.

    Réponse : jeton d'accès (gardé en mémoire par la page), cookie HTTP-only de session pour
    recharger la page sans se reconnecter, et ``redirect`` : la page où aller, choisie ici.
    """

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "admin_login"

    def post(self, request):
        serializer = AdminLoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        username = serializer.validated_data["username"]
        if admin_lock_remaining(username) == 0:
            # Message neutre : il ne dit pas si le compte existe.
            response = Response({"detail": "Trop d'essais. Réessayez dans 15 minutes."}, status=status.HTTP_429_TOO_MANY_REQUESTS)
            response["Retry-After"] = str(ADMIN_LOCK_SECONDS)
            return response
        user = authenticate(request, username=username, password=serializer.validated_data["password"])
        if user is None:
            return Response({"detail": "Identifiants incorrects."}, status=status.HTTP_401_UNAUTHORIZED)
        if not user.is_staff:
            # Compte valable mais hors personnel : aucun accès administrateur, retour à l'accueil.
            return Response({"redirect": _safe_next("", staff=False)})
        previous = request.COOKIES.get(ADMIN_REFRESH_COOKIE_NAME, "")
        if previous:
            revoke_refresh_token(previous)
        access_token, refresh_token = issue_admin_session(user)
        response = Response({
            "access_token": access_token,
            "token_type": "Bearer",
            "expires_in": int(ACCESS_TOKEN_TTL.total_seconds()),
            "admin": {"username": user.username},
            "redirect": _safe_next(serializer.validated_data["suivant"], staff=True),
        })
        _set_refresh_cookie(response, refresh_token, request, remember=False, cookie_name=ADMIN_REFRESH_COOKIE_NAME)
        return response


class AdminRefreshView(APIView):
    """Personnel : nouveau jeton d'accès depuis le cookie HTTP-only (page rechargée)."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "token_refresh"

    def post(self, request):
        token = request.COOKIES.get(ADMIN_REFRESH_COOKIE_NAME, "")
        if not token:
            return Response({"detail": "Aucune session."}, status=status.HTTP_401_UNAUTHORIZED)
        try:
            user, access_token, refresh_token = rotate_admin_refresh_token(token)
        except SessionError as exc:
            response = Response({"detail": str(exc)}, status=status.HTTP_401_UNAUTHORIZED)
            _clear_refresh_cookie(response, ADMIN_REFRESH_COOKIE_NAME)
            return response
        response = Response({
            "access_token": access_token, "token_type": "Bearer",
            "expires_in": int(ACCESS_TOKEN_TTL.total_seconds()), "admin": {"username": user.username},
        })
        _set_refresh_cookie(response, refresh_token, request, remember=False, cookie_name=ADMIN_REFRESH_COOKIE_NAME)
        return response


class AdminLogoutView(APIView):
    """Personnel : déconnexion, la session est révoquée en base et le cookie effacé."""

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        token = request.COOKIES.get(ADMIN_REFRESH_COOKIE_NAME, "")
        if token:
            revoke_refresh_token(token)
        response = Response({"logged_out": True})
        _clear_refresh_cookie(response, ADMIN_REFRESH_COOKIE_NAME)
        return response


class SubscriberCodeForgotView(APIView):
    """« Code oublié » : envoie un lien de réinitialisation aux contacts déjà enregistrés.

    Réponse identique dans tous les cas (compteur inconnu, sans e-mail ni Telegram…).
    """

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "code_reset"

    def post(self, request):
        serializer = CodeForgotSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        account = Subscriber.objects.select_related("meter").filter(meter_code=serializer.validated_data["meter_code"]).first()
        if account is not None and account.secret_hash and has_reset_channel(account):
            link = reset_link(request, account)
            run_in_background(send_reset_link, account, link)
        return Response({"detail": FORGOT_NEUTRAL_DETAIL})


class SubscriberCodeResetView(APIView):
    """Choix d'un nouveau code secret depuis le lien reçu (usage unique, 30 minutes)."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "code_reset"

    def post(self, request):
        serializer = CodeResetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        with transaction.atomic():
            account = subscriber_for_token(data["token"])
            if account is None:
                return Response({"detail": INVALID_LINK_DETAIL, "code": "link_invalid"}, status=status.HTTP_400_BAD_REQUEST)
            account = Subscriber.objects.select_for_update().select_related("meter").get(pk=account.pk)
            if subscriber_for_token(data["token"]) is None:  # utilisé entre-temps
                return Response({"detail": INVALID_LINK_DETAIL, "code": "link_invalid"}, status=status.HTTP_400_BAD_REQUEST)
            problems = secret_code_problems(data["secret_code"], (account.last_name, account.first_name, account.middle_name))
            if problems:
                return Response({"detail": problems[0], "secret_code": [problems[0]]}, status=status.HTTP_400_BAD_REQUEST)
            if secret_already_used_by_homonym(Subscriber, account.name_key, data["secret_code"], account.pk):
                return Response({"detail": "Choisissez un autre code secret.", "secret_code": ["Choisissez un autre code secret."]},
                                status=status.HTTP_400_BAD_REQUEST)
            set_secret(account, data["secret_code"])
            account.save(update_fields=["secret_hash", "failed_secret_attempts", "secret_locked_until", "updated_at"])
            revoke_all_sessions(account.meter.owner_open_id)
        return Response({"detail": "Votre nouveau code est enregistré. Connectez-vous avec votre nom, votre prénom et ce code."})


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

    permission_classes = [IsAdministrator]

    def post(self, request):
        serializer = ManualTokenIssueSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        meter = Meter.objects.filter(meter_id=serializer.validated_data["meter_id"]).first()
        if not meter:
            return Response({"detail": "Compteur inconnu."}, status=status.HTTP_404_NOT_FOUND)
        token, payload = issue_manual_token(meter, serializer.validated_data["energy_kwh"])
        return Response({"token": token, "payload": payload, "message": "Token à transmettre au client pour saisie au clavier du compteur."}, status=status.HTTP_201_CREATED)


KEYPAD_MAX_FAILURES = 5
KEYPAD_LOCK_SECONDS = 15 * 60


class ManualTokenApplyView(APIView):
    """Scénario B — saisie du code de recharge de 20 chiffres (simulation du clavier du compteur).

    Le compteur physique vérifie le code localement avec sa clé (sans internet),
    applique le crédit immédiatement, puis envoie l'événement au backend qui
    réconcilie le solde officiel (source=SAISIE_MANUELLE). Ici, le backend joue
    ce rôle : vérification + anti-rejeu de séquence + application. Comme un vrai
    clavier, il se bloque 15 min après 5 codes faux (pas d'essais au hasard).
    """

    permission_classes = [IsSubscriber]

    def post(self, request):
        serializer = ManualTokenApplySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        meter = require_subscriber_meter(request)

        failures_key = f"keypad-failures:{meter.pk}"
        if cache.get(failures_key, 0) >= KEYPAD_MAX_FAILURES:
            return Response({"detail": "Trop de codes faux : clavier bloqué 15 minutes.", "code": "keypad_locked",
                             "retry_after": KEYPAD_LOCK_SECONDS}, status=status.HTTP_429_TOO_MANY_REQUESTS)
        payload, error = parse_manual_token(serializer.validated_data["token"], meter)
        if error:
            failures = cache.get(failures_key, 0) + 1
            cache.set(failures_key, failures, KEYPAD_LOCK_SECONDS)
            remaining = max(0, KEYPAD_MAX_FAILURES - failures)
            return Response({"detail": error, "remaining_attempts": remaining}, status=status.HTTP_400_BAD_REQUEST)
        if payload.get("meter_id") != meter.meter_id:
            return Response({"detail": "Ce token ne correspond pas à votre compteur."}, status=status.HTTP_409_CONFLICT)
        if not isinstance(payload.get("sequence"), int):
            return Response({"detail": "Contenu du token illisible."}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            locked_meter = Meter.objects.select_for_update().get(pk=meter.pk)
            record = locked_meter.manual_tokens.filter(sequence=payload["sequence"]).first()
            if record is None or (record.token.isdigit() and record.energy_kwh != Decimal(str(payload["energy_kwh"]))):
                return Response({"detail": "Code de recharge inconnu (jamais émis pour ce compteur)."},
                                status=status.HTTP_409_CONFLICT)
            cache.delete(failures_key)
            if record.used_at is not None:
                # Anti-fraude : la tentative de réutilisation est tracée et signalée
                # (abonné + supervision), pas seulement refusée.
                Alert.objects.create(
                    meter=locked_meter, kind="TOKEN_REUTILISE", severity="WARNING",
                    message=f"Tentative de réutilisation du token n° {record.sequence} (déjà appliqué le "
                            f"{timezone.localtime(record.used_at):%d/%m/%Y à %H:%M}). Aucun crédit ajouté.",
                )
                return Response({"detail": "Token déjà utilisé (anti-rejeu) : tentative enregistrée."}, status=status.HTTP_409_CONFLICT)
            problem = backup_token_problem(record)
            if problem:
                return Response({"detail": problem, "code": "already_delivered"}, status=status.HTTP_409_CONFLICT)
            record.used_at = timezone.now()
            record.save(update_fields=["used_at"])
            if record.recharge_id is not None:
                # Code de secours d'un paiement en ligne : ce crédit est DÉJÀ compté dans le solde
                # officiel. Rien n'est ajouté ; le compteur applique la recharge une seule fois,
                # par son identifiant (accusé ``credit_acks``), qu'elle arrive par le réseau ou au clavier.
                locked_meter.refresh_from_db()
                return Response({
                    "applied": True, "backup": True, "recharge_id": record.recharge_id, "source": Recharge.SOURCE_APP,
                    "energy_kwh": float(record.energy_kwh), "balance_kwh": float(locked_meter.balance_kwh),
                    "applied_at": record.used_at.isoformat(), "relay_status": locked_meter.relay_status,
                    "detail": "Code de secours accepté : ces kWh de votre paiement sont comptés une seule fois.",
                }, status=status.HTTP_202_ACCEPTED)
            # Même transaction que le marquage : un échec du crédit ne « brûle » pas le token.
            # L'énergie créditée est celle enregistrée à l'émission, pas celle relue du token.
            recharge = apply_recharge(locked_meter, Recharge.SOURCE_MANUAL, record.energy_kwh, record.used_at, provider_reference=f"token-seq-{record.sequence}", notify=False)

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


def _amount_fields(recharge: Recharge) -> dict:
    """Énergie, montant choisi (et sa devise) et montant confirmé par le prestataire."""
    return {
        "energy_kwh": float(recharge.energy_kwh),
        "amount": float(recharge.amount) if recharge.amount is not None else None,
        "currency": recharge.currency or None,
        "paid_amount": float(recharge.paid_amount) if recharge.paid_amount is not None else None,
        "paid_currency": recharge.paid_currency or None,
    }


class PaymentInitiateView(APIView):
    """Scénario A — initiation d'un paiement en ligne (PawaPay mobile money ou carte Flutterwave).

    Ordre des contrôles : données, code secret, prestataire configuré, coordonnées du
    payeur ; la recharge « en attente » n'est créée qu'ensuite, juste avant l'appel au
    prestataire. Sans clé configurée, erreur explicite (jamais de succès simulé). Le
    crédit n'est appliqué qu'après confirmation serveur à serveur (callback, webhook ou
    vérification de statut).
    """

    permission_classes = [IsSubscriber]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "payment_initiate"

    @staticmethod
    def _fail(recharge, detail: str, http_status: int) -> Response:
        recharge.status = Recharge.STATUS_FAILED
        recharge.save(update_fields=["status"])
        return Response({"detail": detail}, status=http_status)

    def post(self, request):
        serializer = PaymentInitiateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        meter = require_subscriber_meter(request)
        # Achat validé par le code secret (vérifié serveur, même verrouillage que la connexion).
        account = subscriber_for(meter)
        if account is None:
            return Response({"detail": "Activez votre compte (code secret) avant de payer en ligne.", "code": "secret_not_set"},
                            status=status.HTTP_403_FORBIDDEN)
        check = verify_secret(account, data["secret_code"])
        if not check.ok:
            return _secret_refused(check, "payment")
        if data["provider"] == "pawapay":
            return self._pawapay(meter, data)
        return self._flutterwave(request, meter, data)

    @staticmethod
    def _pending_recharge(meter, amount, currency, reference) -> Recharge:
        # L'énergie est fixée ICI, d'après le montant choisi, et ne change plus ensuite ;
        # arrondi vers le bas : elle ne dépasse jamais le montant payé.
        rate = CDF_PER_KWH if currency == "CDF" else USD_PER_KWH
        energy_kwh = (Decimal(amount) / rate).quantize(Decimal("0.001"), rounding=ROUND_DOWN)
        return Recharge.objects.create(
            meter=meter, source=Recharge.SOURCE_APP, energy_kwh=energy_kwh,
            status=Recharge.STATUS_PENDING, applied_at=None, provider_reference=reference,
            amount=amount, currency=currency,
        )

    def _pawapay(self, meter, data) -> Response:
        if not payments.pawapay_configured():
            return Response({"detail": "Paiement mobile money momentanément indisponible (PawaPay non configuré). "
                                       "Aucun montant n'a été débité."}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        phone = payments.normalize_msisdn_for_cod(data.get("phone_number", ""))
        if not phone or not payments.valid_cod_msisdn(phone):
            return Response({"phone_number": ["Numéro mobile money invalide (format RDC : 243 + 9 chiffres)."],
                             "detail": "Numéro de téléphone mobile money invalide (format RDC attendu : 243 + 9 chiffres)."},
                            status=status.HTTP_400_BAD_REQUEST)
        network = data["network"]
        # PawaPay impose un depositId au format UUID.
        recharge = self._pending_recharge(meter, data["amount"], data["currency"], str(uuid.uuid4()))
        try:
            status_code, body = payments.request_pawapay_deposit(recharge.provider_reference, data["amount"], data["currency"],
                                                                 phone, network)
        except Exception:  # réseau, DNS, délai dépassé, réponse illisible
            logger.exception("Appel PawaPay impossible (dépôt %s)", recharge.provider_reference)
            return self._fail(recharge, "Le service de paiement mobile money ne répond pas. Aucun montant n'a été débité ; "
                                        "réessayez dans quelques minutes.", status.HTTP_502_BAD_GATEWAY)
        deposit_status = str(body.get("status") or "") if isinstance(body, dict) else ""
        # Le dépôt est accepté pour traitement : l'abonné autorise ensuite sur SON téléphone (USSD).
        if deposit_status.upper() not in ("ACCEPTED", "SUBMITTED", "COMPLETED"):
            logger.warning("Dépôt PawaPay %s refusé (HTTP %s, statut %r) %s", recharge.provider_reference, status_code,
                           deposit_status, payments.pawapay_failure(body))
            # Refusé d'emblée : la recharge ne doit pas rester indéfiniment en attente.
            detail = (payments.pawapay_failure_message(body, network) if isinstance(body, dict) and body.get("failureReason")
                      else "Le dépôt n'a pas été accepté par PawaPay. Aucun paiement n'a été débité.")
            return self._fail(recharge, detail, status.HTTP_502_BAD_GATEWAY)
        return Response({
            "provider": "pawapay", "deposit_id": recharge.provider_reference, "http_status": status_code,
            "status": deposit_status, "accepted": True, **_amount_fields(recharge),
            "detail": "Demande de dépôt mobile money envoyée. Autorisez le paiement sur VOTRE téléphone (prompt USSD de l'opérateur).",
        }, status=status.HTTP_202_ACCEPTED)


    def _flutterwave(self, request, meter, data) -> Response:
        if not payments.flutterwave_secret():
            return Response({"detail": "Paiement par carte momentanément indisponible (Flutterwave non configuré). "
                                       "Aucun montant n'a été débité."}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        # Flutterwave exige une vraie adresse e-mail (reçu de paiement) : jamais d'adresse inventée.
        customer_email = meter.subscriber_email or os.getenv("FLUTTERWAVE_CUSTOMER_EMAIL", "")
        if not customer_email:
            return Response({"detail": "Ajoutez une adresse e-mail à votre profil (Paramètres) pour payer par carte. "
                                       "Aucun montant n'a été débité."}, status=status.HTTP_400_BAD_REQUEST)
        customer = {"email": customer_email,
                    "name": f"{meter.subscriber_first_name} {meter.subscriber_last_name}".strip()}
        if data.get("phone_number"):
            customer["phonenumber"] = data["phone_number"]
        recharge = self._pending_recharge(meter, data["amount"], data["currency"], f"VSE-{meter.meter_id}-{uuid.uuid4().hex[:12]}")
        redirect_url = os.getenv("FLUTTERWAVE_REDIRECT_URL", "") or request.build_absolute_uri("/api/payments/flutterwave/verify/")
        try:
            status_code, body = payments.create_flutterwave_checkout(
                # La carte est toujours débitée en US$ : un montant choisi en FC est converti au taux officiel.
                recharge.provider_reference,
                data["amount"] if data["currency"] == "USD" else Decimal(data["amount"]) / CDF_PER_USD,
                customer, redirect_url)
        except Exception:  # réseau, DNS, délai dépassé, réponse illisible
            logger.exception("Appel Flutterwave impossible (référence %s)", recharge.provider_reference)
            return self._fail(recharge, "Le service de paiement par carte ne répond pas. Aucun montant n'a été débité ; "
                                        "réessayez dans quelques minutes.", status.HTTP_502_BAD_GATEWAY)
        link = (body.get("data") or {}).get("link") if isinstance(body, dict) and isinstance(body.get("data"), dict) else None
        if not link:
            logger.warning("Flutterwave sans lien de paiement (référence %s, HTTP %s)", recharge.provider_reference, status_code)
            return self._fail(recharge, "Flutterwave n'a pas fourni de page de paiement. Aucun paiement n'a été débité.",
                              status.HTTP_502_BAD_GATEWAY)
        return Response({
            "provider": "flutterwave", "tx_ref": recharge.provider_reference, "http_status": status_code,
            "status": body.get("status"), "link": link, **_amount_fields(recharge),
            "detail": "Complétez le paiement sur la page sécurisée Flutterwave ; le crédit sera ajouté après confirmation.",
        }, status=status.HTTP_202_ACCEPTED)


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
        title = "Paiement confirmé" if ok else "Paiement non validé"
        # Icônes Lucide (licence ISC) « circle-check » / « circle-x », en SVG intégré : pas d'emoji,
        # rendu identique sur tous les appareils.
        shape = ('<path d="m9 12 2 2 4-4"/>' if ok else '<path d="m15 9-6 6"/><path d="m9 9 6 6"/>')
        icon = (f"<svg xmlns='http://www.w3.org/2000/svg' width='48' height='48' viewBox='0 0 24 24' fill='none' "
                f"stroke='{color}' stroke-width='2' stroke-linecap='round' stroke-linejoin='round' aria-hidden='true'>"
                f"<circle cx='12' cy='12' r='10'/>{shape}</svg>")
        return HttpResponse(
            f"<!doctype html><html lang='fr'><head><meta charset='utf-8'><title>Paiement — Virunga Smart Energy</title></head>"
            f"<body style='font-family:system-ui;text-align:center;padding:40px;background:#f8fafc'>"
            f"<div style='max-width:480px;margin:auto;background:#fff;border:1px solid #e2e8f0;border-radius:16px;padding:28px'>"
            f"{icon}<h2 style='color:{color};margin-top:12px'>{title}</h2>"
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

        if not payments.flutterwave_secret() or not transaction_id.isdigit():
            return self._html("Le paiement n'a pas pu être vérifié auprès de Flutterwave. Aucun crédit n'a été ajouté.", False)
        try:
            data = payments.verify_flutterwave_transaction(transaction_id)
        except Exception:  # réseau, DNS, délai dépassé, réponse illisible
            logger.exception("Vérification Flutterwave impossible (transaction %s)", transaction_id)
            return self._html("Flutterwave est momentanément injoignable. Aucun crédit n'a été ajouté ; réessayez dans un instant.", False)
        if payments.settle_flutterwave_transaction(recharge, data, tx_ref):
            recharge.refresh_from_db()
            return self._html(f"Votre recharge de {float(recharge.energy_kwh)} kWh a été appliquée. Nouveau solde : {float(recharge.meter.balance_kwh)} kWh.", True)
        return self._html("Le paiement n'a pas été confirmé par Flutterwave. Aucun crédit n'a été ajouté.", False)


class PawaPayCallbackView(APIView):
    """Callback (webhook) PawaPay : réception du statut final d'un dépôt, idempotent.

    Le corps suit le format réel (docs.pawapay.io) : {depositId, status, customerMessage, ...}.
    Le callback ne fait que DÉCLENCHER une vérification : le statut et le montant sont relus
    chez PawaPay avant tout crédit. Retourne 200 dès que l'événement est enregistré.
    """

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        if not payments.pawapay_digest_ok(request):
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
        if recharge is None or not payments.pawapay_configured():
            return Response({"received": True, "verified": False}, status=status.HTTP_200_OK)
        try:
            _, data = payments.pawapay_fetch_deposit(deposit_id)
        except Exception:  # réseau, DNS, délai dépassé, réponse illisible
            # PawaPay injoignable : la recharge reste en attente, le polling de statut la complétera.
            logger.exception("Lecture du dépôt PawaPay %s impossible (callback)", deposit_id)
            return Response({"received": True, "verified": False}, status=status.HTTP_200_OK)
        outcome = payments.settle_pawapay_deposit(recharge, data)
        return Response({"received": True, "verified": outcome != "PENDING", "outcome": outcome}, status=status.HTTP_200_OK)


class PawaPayDepositStatusView(APIView):
    """Statut d'un dépôt PawaPay — utile en local (sans exposer de callback) et pour la page d'attente.

    Interroge GET /v2/deposits/{depositId} (check-deposit-status) côté abonné authentifié.
    """

    permission_classes = [IsSubscriber]

    def get(self, request, deposit_id: str):
        meter = require_subscriber_meter(request)
        recharge = Recharge.objects.filter(meter=meter, provider_reference=deposit_id).first()
        if recharge is None:
            return Response({"detail": "Dépôt introuvable pour cet abonné."}, status=status.HTTP_404_NOT_FOUND)

        result = {"deposit_id": deposit_id, "status": recharge.status}
        # Déjà soldée (par le callback, par exemple) : inutile de réinterroger PawaPay.
        if recharge.status == Recharge.STATUS_PENDING:
            if not payments.pawapay_configured():
                return Response({"detail": "Paiement mobile money momentanément indisponible (PawaPay non configuré)."}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
            try:
                status_code, data = payments.pawapay_fetch_deposit(deposit_id)
            except Exception:  # réseau, DNS, délai dépassé, réponse illisible
                logger.exception("Lecture du dépôt PawaPay %s impossible (statut)", deposit_id)
                return Response({"detail": "PawaPay ne répond pas pour le moment : le statut du paiement sera vérifié à nouveau "
                                           "dans un instant. Aucun crédit n'est perdu."}, status=status.HTTP_502_BAD_GATEWAY)
            outcome = payments.settle_pawapay_deposit(recharge, data)
            result.update({
                "http_status": status_code,
                "status": str(data.get("status") or "").upper(),
                "customer_message": data.get("customerMessage", ""),
                "provider_transaction_id": data.get("providerTransactionId", ""),
            })
            if outcome == "FAILED":
                logger.info("Dépôt PawaPay %s refusé : %s", deposit_id, payments.pawapay_failure(data))
                result["detail"] = payments.pawapay_failure_message(data)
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

    def get(self, request, recharge_id: int):
        recharge = Recharge.objects.select_related("meter__sector").filter(id=recharge_id, status=Recharge.STATUS_APPLIED).first()
        if recharge is None:
            return Response({"detail": "Recharge introuvable."}, status=status.HTTP_404_NOT_FOUND)
        if not request.user.is_staff and recharge.meter.owner_open_id != request.user.username:
            return Response({"detail": "Cette recharge ne vous appartient pas."}, status=status.HTTP_403_FORBIDDEN)

        subscriber_name = f"{recharge.meter.subscriber_first_name} {recharge.meter.subscriber_last_name}".strip()
        pdf_bytes = generate_receipt_pdf(recharge, recharge.meter, subscriber_name)
        response = HttpResponse(pdf_bytes, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="recu-{recharge.id}.pdf"'
        return response


class AssistantView(APIView):
    """Agent IA : DeepSeek (si configuré) sur les données réelles du compteur, sinon moteur de règles."""

    permission_classes = [IsSubscriber]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "assistant"

    def post(self, request):
        serializer = AssistantQuestionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        question = serializer.validated_data["question"]
        meter = require_subscriber_meter(request)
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
                return Response({"answer": answer, "engine": "deepseek"})
            except Exception:
                # Repli honnête sur le moteur de règles ; le détail technique reste dans le journal.
                logger.exception("Assistant DeepSeek indisponible : repli sur le moteur de règles")
                return Response({
                    "answer": assistant_answer(meter, question),
                    "engine": "rules",
                    "note": "L'assistant IA est momentanément indisponible : réponse du moteur de règles.",
                })
        return Response({"answer": assistant_answer(meter, question), "engine": "rules"})


class AdminOverviewView(APIView):
    """Statistiques d'exploitation en lecture seule — uniquement des données réelles."""

    permission_classes = [IsAdministrator]

    def get(self, request):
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


class BudgetView(APIView):
    """Lecture et mise à jour du plafond de consommation (mode budget)."""

    permission_classes = [IsSubscriber]

    @staticmethod
    def _payload(meter, budget) -> dict:
        return {
            "limit_kwh": float(budget.limit_kwh) if budget else 0,
            "warning_percentage": budget.warning_percentage if budget else 80,
            "balance_kwh": float(meter.balance_kwh),
        }

    def get(self, request):
        meter = require_subscriber_meter(request)
        return Response(self._payload(meter, BudgetSetting.objects.filter(meter=meter).first()))

    def post(self, request):
        meter = require_subscriber_meter(request)
        serializer = BudgetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = {"limit_kwh": serializer.validated_data["limit_kwh"]}
        # Seuil d'avertissement : persisté seulement s'il est fourni (sinon la valeur en base est gardée).
        if "warning_percentage" in serializer.validated_data:
            values["warning_percentage"] = serializer.validated_data["warning_percentage"]
        with transaction.atomic():
            budget, _ = BudgetSetting.objects.update_or_create(meter=meter, defaults=values)
            detect_anomalies(meter)
        meter.refresh_from_db()
        return Response(self._payload(meter, budget))

    def delete(self, request):
        """Retire le plafond : l'abonné revient à « aucun plafond » (idempotent)."""
        meter = require_subscriber_meter(request)
        BudgetSetting.objects.filter(meter=meter).delete()
        notify_telemetry_refresh(meter)
        return Response(status=status.HTTP_204_NO_CONTENT)


class EnergyPlanViewSet(viewsets.ViewSet):
    """Programmes d'énergie de l'abonné : « je veux utiliser X kWh ».

    Deux modes : DAILY (objectif pour la journée en cours) et WINDOW (objectif
    pour une plage horaire journalière, ex. 18 h–22 h). Le suivi renvoyé est
    calculé en direct depuis les télémétries ; le programme avertit mais ne coupe
    jamais l'alimentation (la coupure reste régie par le solde).
    """

    permission_classes = [IsSubscriber]

    @staticmethod
    def _not_found() -> Response:
        return Response({"detail": "Programme d'énergie introuvable."}, status=status.HTTP_404_NOT_FOUND)

    def list(self, request):
        meter = require_subscriber_meter(request)
        return Response({
            "plans": energy_plan_states(meter),
            "max_plans": PLAN_MAX_PER_METER,
            "modes": [{"code": EnergyPlan.MODE_DAILY, "label": "Aujourd'hui"},
                      {"code": EnergyPlan.MODE_WINDOW, "label": "Plage horaire"}],
        })

    def create(self, request):
        meter = require_subscriber_meter(request)
        serializer = EnergyPlanSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        with transaction.atomic():
            # Compteur verrouillé : deux créations simultanées ne dépassent pas la limite.
            Meter.objects.select_for_update().filter(pk=meter.pk).first()
            if meter.energy_plans.count() >= PLAN_MAX_PER_METER:
                return Response({"detail": f"Vous avez déjà {PLAN_MAX_PER_METER} programmes d'énergie. "
                                           "Supprimez-en un pour en créer un nouveau."}, status=status.HTTP_400_BAD_REQUEST)
            plan = EnergyPlan.objects.create(
                meter=meter, mode=data["mode"], target_kwh=data["target_kwh"],
                warning_percentage=data.get("warning_percentage", 80),
                start_hour=data["start_hour"], end_hour=data["end_hour"],
            )
        # Un programme peut être déjà dépassé (objectif plus bas que la consommation du jour) :
        # l'alerte correspondante est créée immédiatement.
        dispatch_alerts(meter, evaluate_energy_plans(meter))
        return Response(energy_plan_status(plan), status=status.HTTP_201_CREATED)

    def partial_update(self, request, pk=None):
        meter = require_subscriber_meter(request)
        plan = meter.energy_plans.filter(pk=pk).first() if str(pk).isdigit() else None
        if plan is None:
            return self._not_found()
        serializer = EnergyPlanSerializer(plan, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        for field, value in serializer.validated_data.items():
            setattr(plan, field, value)
        plan.save()
        return Response(energy_plan_status(plan))

    def destroy(self, request, pk=None):
        meter = require_subscriber_meter(request)
        plan = meter.energy_plans.filter(pk=pk).first() if str(pk).isdigit() else None
        if plan is None:
            return self._not_found()
        # Les alertes de quota désignent CE programme par son identifiant
        # (« PLAN_QUOTA_DEPASSE_<id> ») : elles partent avec lui, dans la même
        # transaction, sinon elles resteraient affichées sur un objectif supprimé.
        with transaction.atomic():
            Alert.objects.filter(
                meter=meter,
                kind__in=[f"PLAN_QUOTA_DEPASSE_{plan.id}", f"PLAN_QUOTA_APPROCHE_{plan.id}"],
            ).delete()
            plan.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class DashboardViewSet(viewsets.ViewSet):
    """Instantané du tableau de bord abonné (``/api/dashboard/``), relu à chaque signal WebSocket."""

    permission_classes = [IsSubscriber]

    def list(self, request):
        # Aucune donnée inventée : un compte sans compteur rattaché reçoit 403.
        meter = require_subscriber_meter(request)
        check_heartbeats()
        meter.refresh_from_db()
        pending_command = meter.relay_commands.filter(status__in=RelayCommand.ACTIVE).first()
        last_command = meter.relay_commands.first()

        # Consommation des dernières 24 h, heure par heure, avec annotations de recharge.
        # L'énergie est CUMULÉE : la consommation d'une heure = différence d'énergie
        # cumulée entre la fin de l'heure et la fin de l'heure précédente.
        since = timezone.now() - timedelta(hours=24)
        telemetry_rows = hourly_readings(meter.telemetry.filter(applied_at__gte=since))
        recharges_24h = meter.recharges.filter(status=Recharge.STATUS_APPLIED, applied_at__gte=since)
        # Même calcul que /api/consumption/?period=24h (une seule implémentation, heure locale).
        consumption = hourly_series(telemetry_rows, recharges_24h, start=since)

        # Répartition pour les camemberts : journalière (4 périodes) et
        # hebdomadaire (7 jours calendaires), calculées depuis les télémétries
        # persistées — jamais de valeur inventée.
        consumption_daily = daily_consumption_breakdown(consumption)
        week_rows = hourly_readings(meter.telemetry.filter(applied_at__gte=timezone.now() - timedelta(days=7)))
        consumption_weekly = weekly_consumption_breakdown(week_rows)

        budget = getattr(meter, "budget", None)
        credit = credit_status(meter)
        last_telemetry = meter.telemetry.order_by("-applied_at").first()
        relay_reason = relay_off_reason(meter)
        return Response({
            "mode": "DEMO" if meter.is_demo else "PERSISTED",
            "meter": {"id": meter.meter_id, "location": meter.sector.territory, "sector": meter.sector.name,
                      "device_status": meter.device_status,
                      # État RÉEL : celui que le compteur a mesuré (dernière mesure), pas l'état voulu.
                      "relay_status": (last_telemetry.relay_status if last_telemetry else meter.relay_status) == "ON",
                      # État VOULU par le serveur et sa raison (SOLDE_EPUISE, ISOLEMENT_ABONNE ou null),
                      # calculés à l'instant : une demande compte dès qu'elle est acceptée, sans
                      # attendre la prochaine mesure du compteur.
                      "relay_desired": relay_reason is None,
                      "relay_reason": relay_reason,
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
                {"id": str(recharge.id), "source": recharge.source, "status": recharge.status,
                 "applied_at": recharge.applied_at.isoformat() if recharge.applied_at else None,
                 "synced_at": recharge.synced_at.isoformat(), **_amount_fields(recharge)}
                for recharge in meter.recharges.filter(status=Recharge.STATUS_APPLIED).order_by("-applied_at")[:10]
            ],
            "alerts": [
                {"id": alert.id, "kind": alert.kind, "severity": alert.severity, "message": alert.message, "created_at": alert.created_at.isoformat()}
                for alert in meter.alerts.filter(acknowledged_at__isnull=True)[:10]
            ],
            "last_telemetry_at": last_telemetry.applied_at.isoformat() if last_telemetry else None,
            # Commande en cours (en attente, envoyée ou reçue) et dernière commande, quel que soit
            # son statut (l'abonné voit ainsi une commande échouée ou expirée).
            "relay_command": describe_relay_command(pending_command, with_events=False) if pending_command else None,
            "last_relay_command": describe_relay_command(last_command, with_events=False) if last_command else None,
        })


class AlertAcknowledgeView(APIView):
    """L'abonné marque une alerte comme lue : elle quitte la liste des alertes ouvertes."""

    permission_classes = [IsSubscriber]

    def post(self, request, alert_id: int):
        meter = require_subscriber_meter(request)
        updated = meter.alerts.filter(pk=alert_id, acknowledged_at__isnull=True).update(acknowledged_at=timezone.now())
        if not updated and not meter.alerts.filter(pk=alert_id).exists():
            return Response({"detail": "Alerte introuvable."}, status=status.HTTP_404_NOT_FOUND)
        notify_telemetry_refresh(meter)
        return Response({"acknowledged": True, "open_alerts": meter.alerts.filter(acknowledged_at__isnull=True).count()})


class SubscriberProfileView(APIView):
    """Coordonnées de contact de l'abonné (destinataires des alertes) et état des canaux."""

    permission_classes = [IsSubscriber]

    def _payload(self, meter) -> dict:
        # Telegram (gratuit) : discussion reliée ? lien « Relier Telegram » pour la relier.
        return {**subscriber_payload(meter), "channels": notification_channels(meter),
                "telegram": telegram_link_state(subscriber_for(meter))}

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
            # Source de vérité : le profil Subscriber, recopié sur le compteur dans la même transaction.
            if "phone_2" in data and "phone" not in data and data["phone_2"] \
                    and to_e164(data["phone_2"]) == profile.whatsapp_phone:
                return Response({"phone_2": ["Les deux responsables doivent avoir des numéros différents."],
                                 "detail": "Les deux responsables doivent avoir des numéros différents."},
                                status=status.HTTP_400_BAD_REQUEST)
            if "email" in data:
                profile.email = data["email"]
            if "phone" in data:
                profile.whatsapp_phone = to_e164(data["phone"])
            if "phone_2" in data:
                profile.whatsapp_phone_2 = to_e164(data["phone_2"])
            if "address" in data:
                profile.address = data["address"]
            with transaction.atomic():
                profile.save(update_fields=["email", "whatsapp_phone", "whatsapp_phone_2", "address", "updated_at"])
                sync_meter_identity(profile)
        else:
            # Compteur sans profil (comptes antérieurs à l'inscription) : seules les copies existent.
            fields = []
            for name in ("email", "phone", "address"):
                if name in data:
                    setattr(meter, f"subscriber_{name}", to_e164(data[name]) if name == "phone" else data[name])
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

    permission_classes = [IsSubscriber]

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


class ConsumptionView(APIView):
    """Série de consommation de la période choisie (page « Consommation »).

    Périodes acceptées : ``24h`` (points horaires), ``7j``, ``30j`` (points
    journaliers) et ``custom`` avec ``from`` / ``to`` au format AAAA-MM-JJ
    (92 jours maximum). Les points proviennent des télémétries réellement
    persistées du compteur : une heure sans relevé est marquée ``no_data``, un
    trou entre deux relevés est réparti et marqué ``estimated``.
    """

    permission_classes = [IsSubscriber]

    def get(self, request):
        meter = require_subscriber_meter(request)
        query = ConsumptionQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        period = query.validated_data["period"]
        today = timezone.localdate()

        if period == "24h":
            since = timezone.now() - timedelta(hours=24)
            rows = hourly_readings(meter.telemetry.filter(applied_at__gte=since))
            recharges = meter.recharges.filter(status=Recharge.STATUS_APPLIED, applied_at__gte=since)
            points = hourly_series(rows, recharges, start=since)
            start = end = today
            granularity, label = "hour", "Dernières 24 h"
        else:
            if period == "custom":
                start, end = query.validated_data["date_from"], query.validated_data["date_to"]
                label = "Période personnalisée"
            else:
                days = 7 if period == "7j" else 30
                start, end = today - timedelta(days=days - 1), today
                label = f"{days} derniers jours"
            # Bornes en date-heure (jours locaux) et non « applied_at__date » : une fonction
            # appliquée à la colonne empêchait l'index (compteur, applied_at) de servir.
            rows = hourly_readings(meter.telemetry.filter(applied_at__gte=local_day_start(start),
                                                          applied_at__lt=local_day_start(end + timedelta(days=1))))
            points = daily_series(rows, start, end, weekday_labels=(end - start).days <= 6)
            granularity = "day"

        return Response({
            "period": period,
            "label": label,
            "granularity": granularity,
            "from": start.isoformat(),
            "to": end.isoformat(),
            "days": (end - start).days + 1,
            "total_kwh": round(sum(float(point["kwh"]) for point in points), 3),
            "max_kwh": max((float(point["kwh"]) for point in points), default=0.0),
            "points": points,
        })


class NotificationTestView(APIView):
    """Envoie un message d'essai sur les canaux prêts et rapporte le résultat réel de chacun."""

    permission_classes = [IsSubscriber]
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
    """Commandes du relais de l'abonné : création idempotente (POST) et historique (GET).

    POST : transmise au compteur à sa prochaine télémétrie signée. En-tête facultatif
    ``Idempotency-Key`` (1 à 64 caractères : lettres, chiffres, « - », « _ ») : un renvoi avec
    la même clé rend la commande déjà créée (200) au lieu d'en créer une seconde (202).
    GET : commandes du compteur, les plus récentes d'abord, avec l'historique de chacune.
    """

    permission_classes = [IsSubscriber]

    def get(self, request):
        meter = require_subscriber_meter(request)
        queryset = meter.relay_commands.prefetch_related("events")
        rows, pagination = paginate(request, queryset, default_size=20)
        return Response({"commands": [describe_relay_command(command) for command in rows], "pagination": pagination})

    def post(self, request):
        serializer = RelayCommandInputSerializer(data={"desired_state": request.data.get("desired_state"),
                                                         "idempotency_key": request.headers.get("Idempotency-Key", "")})
        serializer.is_valid(raise_exception=True)
        meter = require_subscriber_meter(request)
        desired_state = serializer.validated_data["desired_state"]
        key = serializer.validated_data["idempotency_key"]
        if desired_state == RelayCommand.ON and meter.balance_kwh <= 0:
            return Response({"detail": "Solde épuisé : rechargez votre crédit pour rétablir le courant."}, status=status.HTTP_409_CONFLICT)
        try:
            command, created = create_relay_command(meter, desired_state, request.user.username, key)
        except TooManyCommands:
            return Response({"detail": f"Trop de commandes en peu de temps (au plus {COMMAND_RATE_LIMIT} par heure) : "
                                       "patientez avant de couper ou rétablir à nouveau, pour protéger le relais et vos appareils."},
                            status=status.HTTP_429_TOO_MANY_REQUESTS)
        except IdempotencyConflict:
            return Response({"detail": "Cette clé d'idempotence a déjà servi pour une autre commande.",
                             "idempotency_key": ["Déjà utilisée pour une demande différente."]},
                            status=status.HTTP_422_UNPROCESSABLE_ENTITY)
        message = ("Commande enregistrée. Elle sera fournie au compteur lors de sa prochaine télémétrie HTTPS signée."
                   if created else "Cette commande est déjà enregistrée : aucune nouvelle commande n'a été créée.")
        return Response({**describe_relay_command(command), "created": created, "message": message},
                        status=status.HTTP_202_ACCEPTED if created else status.HTTP_200_OK)


class NewsViewSet(viewsets.ModelViewSet):
    """Actualités : lecture publique des articles publiés, écriture réservée aux administrateurs."""

    serializer_class = NewsArticleSerializer
    pagination_class = StandardPagination

    def get_permissions(self):
        if self.action in ("list", "retrieve"):
            return [AllowAny()]
        return [IsAdministrator()]

    def get_queryset(self):
        queryset = NewsArticle.objects.all()
        if self.request.user.is_authenticated and self.request.user.is_staff:
            return queryset
        return queryset.filter(is_published=True)
