"""Prestataires de paiement : PawaPay (mobile money RDC) et Flutterwave (carte).

Contrats DOCUMENTÉS des prestataires, jamais inventés. Les vues de ``views.py`` ne
font que le HTTP ; tout ce qui parle aux prestataires ou décide d'un crédit est ici.
Règle : une recharge n'est créditée qu'après confirmation SERVEUR À SERVEUR du statut,
de la référence, du montant et de la devise (``services.payment_covers_recharge``).
"""
import base64
import hashlib
import hmac
import json
import os
import re
import urllib.error
import logging
import urllib.request
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.utils import timezone

from .models import Recharge
from .services import complete_pending_recharge, payment_covers_recharge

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
# Limites de dépôt par réseau ET par devise, relevées le 5 décembre 2026 sur la configuration
# active de PawaPay (GET /v2/active-conf?country=COD&operationType=DEPOSIT) :
# (minimum, maximum, décimales autorisées). Un montant hors limites est refusé AVANT l'appel,
# avec un message clair, au lieu d'un rejet de l'opérateur après coup.
PAWAPAY_LIMITS = {
    ("AIRTEL_COD", "CDF"): (Decimal("100"), Decimal("6250000"), 2),
    ("AIRTEL_COD", "USD"): (Decimal("0.1"), Decimal("2500"), 2),
    ("ORANGE_COD", "CDF"): (Decimal("10"), Decimal("1000000"), 2),
    ("ORANGE_COD", "USD"): (Decimal("0.01"), Decimal("2500"), 2),
    ("VODACOM_MPESA_COD", "CDF"): (Decimal("500"), Decimal("1000000"), 0),
    ("VODACOM_MPESA_COD", "USD"): (Decimal("0.5"), Decimal("2500"), 2),
}
CURRENCY_LABELS = {"CDF": "FC", "USD": "US$"}


def format_amount(amount, currency: str) -> str:
    """Montant au format attendu par les prestataires : « 5000 » (FC entiers), « 2.50 » (US$)."""
    value = Decimal(str(amount))
    return f"{value:.0f}" if currency == "CDF" else f"{value:.2f}"


def display_amount(amount, currency: str) -> str:
    """Montant lisible pour l'abonné : « 5 000 FC », « 2,50 US$ »."""
    value = Decimal(str(amount))
    if currency == "CDF":
        text = f"{value:,.0f}".replace(",", " ")
    else:
        text = f"{value:,.2f}".replace(",", " ").replace(".", ",")
    return f"{text} {CURRENCY_LABELS.get(currency, currency)}"


def pawapay_amount_problem(amount, currency: str, network: str) -> str:
    """Motif de refus d'un montant pour ce réseau et cette devise, ou chaîne vide s'il convient."""
    limits = PAWAPAY_LIMITS.get((network, currency))
    if limits is None:
        return "Ce réseau n'accepte pas cette devise."
    low, high, decimals = limits
    value = Decimal(str(amount))
    label = PAWAPAY_PROVIDER_LABELS.get(network, network)
    if value < low or value > high:
        return (f"{label} accepte de {display_amount(low, currency)} à {display_amount(high, currency)} "
                f"par paiement.")
    if value != value.quantize(Decimal(1).scaleb(-decimals)):
        return f"{label} n'accepte pas de centimes pour un paiement en {CURRENCY_LABELS[currency]}."
    return ""


def record_confirmed_amount(recharge: Recharge, amount, currency) -> None:
    """Garde le montant et la devise CONFIRMÉS par le prestataire (même s'ils ne suffisent pas)."""
    currency = str(currency or "").upper()
    try:
        value = Decimal(str(amount))
    except (InvalidOperation, ValueError, TypeError):
        return
    if currency in CURRENCY_LABELS and value >= 0:
        Recharge.objects.filter(pk=recharge.pk).update(paid_amount=value.quantize(Decimal("0.01")), paid_currency=currency)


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


def normalize_msisdn_for_cod(raw: str) -> str:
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


def valid_cod_msisdn(normalized: str) -> bool:
    """Un MSISDN DRC valide = '243' + 9 chiffres (Airtel/Orange/Vodacom mobiles RDC)."""
    return bool(re.fullmatch(r"243\d{9}", normalized))


def pawapay_digest_ok(request) -> bool:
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


def pawapay_fetch_deposit(deposit_id: str) -> tuple[int, dict]:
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


def settle_pawapay_deposit(recharge: Recharge, data: dict) -> str:
    """Applique à la recharge le statut confirmé par PawaPay. Retourne APPLIED, FAILED, MISMATCH ou PENDING."""
    deposit_status = str(data.get("status") or "").upper()
    if deposit_status in ("COMPLETED", "SUCCESSFUL"):
        same_deposit = str(data.get("depositId") or recharge.provider_reference) == recharge.provider_reference
        paid = data.get("amount") or data.get("depositedAmount")
        if same_deposit:
            record_confirmed_amount(recharge, paid, data.get("currency"))
        if not same_deposit or not payment_covers_recharge(recharge, paid, data.get("currency")):
            return "MISMATCH"
        complete_pending_recharge(recharge)
        return "APPLIED"
    if deposit_status in ("FAILED", "REJECTED"):
        Recharge.objects.filter(pk=recharge.pk, status=Recharge.STATUS_PENDING).update(status=Recharge.STATUS_FAILED)
        return "FAILED"
    return "PENDING"


def pawapay_configured() -> bool:
    return bool(_pawapay_token())


PAWAPAY_CUSTOMER_MESSAGE = "VSE recharge"


def pawapay_failure(body) -> str:
    """Motif d'un refus PawaPay (« CODE : message »), pour le journal du serveur."""
    reason = body.get("failureReason") if isinstance(body, dict) else None
    if not isinstance(reason, dict):
        return ""
    return f"{reason.get('failureCode', '')} : {reason.get('failureMessage', '')}".strip(" :")


# Motifs de refus PawaPay expliqués à l'abonné (failureReason.failureCode).
PAWAPAY_FAILURE_MESSAGES = {
    "PAYER_NOT_FOUND": "Ce numéro n'a pas de compte mobile money chez l'opérateur choisi.",
    "PAYMENT_NOT_APPROVED": "Le paiement n'a pas été confirmé sur le téléphone (code PIN refusé ou délai dépassé).",
    "INSUFFICIENT_BALANCE": "Solde mobile money insuffisant pour ce montant.",
    "PAYER_LIMIT_REACHED": "Plafond de transactions mobile money atteint pour ce numéro.",
    "WALLET_LIMIT_REACHED": "Plafond de transactions mobile money atteint pour ce numéro.",
    "AMOUNT_OUT_OF_BOUNDS": "Montant hors des limites acceptées par l'opérateur.",
    "INVALID_PHONE_NUMBER": "Numéro de téléphone mobile money invalide.",
    "PROVIDER_TEMPORARILY_UNAVAILABLE": "L'opérateur mobile money est momentanément indisponible : réessayez plus tard.",
}
# Bac à sable PawaPay : seuls ses numéros de test aboutissent ; un vrai numéro y est refusé
# (PAYER_NOT_FOUND). Numéros « paiement réussi » de la documentation PawaPay (test_numbers).
PAWAPAY_SANDBOX_SUCCESS_NUMBERS = {
    "AIRTEL_COD": "243973456789",
    "ORANGE_COD": "243893456789",
    "VODACOM_MPESA_COD": "243813456789",
}


def pawapay_sandbox() -> bool:
    return not os.getenv("PAWAPAY_BASE_URL") and os.getenv("PAWAPAY_ENV", "sandbox") != "production"


def pawapay_failure_message(body, network: str = "") -> str:
    """Motif de refus lisible par l'abonné ; en bac à sable, rappelle le numéro de test à utiliser."""
    reason = body.get("failureReason") if isinstance(body, dict) else None
    code = str(reason.get("failureCode") or "") if isinstance(reason, dict) else ""
    message = PAWAPAY_FAILURE_MESSAGES.get(code, "Paiement refusé par le réseau mobile money.")
    if pawapay_sandbox():
        if not network and isinstance(body, dict):
            payer = body.get("payer") if isinstance(body.get("payer"), dict) else {}
            details = payer.get("accountDetails") if isinstance(payer.get("accountDetails"), dict) else {}
            network = str(details.get("provider") or "")
        test_number = PAWAPAY_SANDBOX_SUCCESS_NUMBERS.get(network)
        if test_number:
            message += (f" Mode test PawaPay (sandbox) : seuls les numéros de test sont acceptés, "
                        f"par exemple {test_number} pour {PAWAPAY_PROVIDER_LABELS[network]}.")
    return f"{message} Aucun montant n'a été débité."


def flutterwave_secret() -> str:
    return os.getenv("FLUTTERWAVE_SECRET_KEY", "")


def request_pawapay_deposit(reference: str, amount, currency: str, phone: str, network: str) -> tuple[int, dict]:
    """Demande de dépôt PawaPay V2 (POST /v2/deposits) : l'abonné autorise ensuite sur son téléphone.

    Contrat réel : payer.accountDetails.{phoneNumber, provider} (docs.pawapay.io/v2).
    """
    return _http_post_json(
        _pawapay_deposits_url(),
        {"Authorization": f"Bearer {_pawapay_token()}"},
        {
            "depositId": reference,
            "amount": format_amount(amount, currency),
            "currency": currency,
            "payer": {"type": "MMO", "accountDetails": {"phoneNumber": phone, "provider": network}},
            # V2 : « customerMessage » (4 à 22 caractères, lettres, chiffres, espaces), affiché
            # à l'abonné sur son téléphone. « statementDescription » (V1) est refusé :
            # REJECTED / UNSUPPORTED_PARAMETER.
            "customerMessage": PAWAPAY_CUSTOMER_MESSAGE,
        },
    )


def create_flutterwave_checkout(reference: str, amount_usd, customer: dict, redirect_url: str) -> tuple[int, dict]:
    """Page de paiement hébergée Flutterwave (POST /v3/payments)."""
    return _http_post_json(
        FLUTTERWAVE_CHECKOUT,
        {"Authorization": f"Bearer {flutterwave_secret()}"},
        {"tx_ref": reference, "amount": f"{amount_usd:.2f}", "currency": "USD",
         "redirect_url": redirect_url, "customer": customer},
    )


def verify_flutterwave_transaction(transaction_id: str) -> dict:
    """Transaction relue chez Flutterwave (GET /v3/transactions/{id}/verify) ; ``{}`` si illisible."""
    _, body = _http_get_json(FLUTTERWAVE_VERIFY.format(id=transaction_id), {"Authorization": f"Bearer {flutterwave_secret()}"})
    data = body.get("data") if isinstance(body, dict) else None
    return data if isinstance(data, dict) else {}


def settle_flutterwave_transaction(recharge: Recharge, data: dict, tx_ref: str) -> bool:
    """Crédite la recharge si Flutterwave confirme le statut, la référence, le montant et la devise."""
    if str(data.get("tx_ref", "")) == tx_ref:
        record_confirmed_amount(recharge, data.get("amount"), data.get("currency"))
    verified = (
        str(data.get("status", "")).lower() == "successful"
        and str(data.get("tx_ref", "")) == tx_ref
        and payment_covers_recharge(recharge, data.get("amount"), data.get("currency"))
    )
    if verified:
        complete_pending_recharge(recharge)
    return verified


# --- Recharges restées « en attente » -------------------------------------------------------
# Un paiement abandonné (demande ignorée sur le téléphone, page de carte fermée) ne reçoit
# jamais de retour : sans ce balayage, la recharge restait « en attente » pour toujours.
logger = logging.getLogger(__name__)
PENDING_RECHECK_AFTER = timedelta(minutes=15)
PENDING_EXPIRE_AFTER = timedelta(hours=24)


def sweep_pending_recharges(now=None) -> dict:
    """Relit chez PawaPay les recharges en attente depuis 15 min, puis classe « échouée »
    celles qui le sont encore après 24 h.

    Jamais de crédit sans confirmation du prestataire (``settle_pawapay_deposit``). Une
    recharge n'est classée échouée que si le prestataire n'a PAS confirmé le paiement :
    si PawaPay ne répond pas, elle reste en attente (on ne conclut rien sans réponse), et un
    écart de montant (MISMATCH) reste en attente pour le support. Les paiements par carte
    (référence « VSE-… ») sont confirmés par leur webhook en quelques minutes : au-delà de
    24 h sans confirmation, ils sont classés échoués.
    """
    now = now or timezone.now()
    summary = {"rechecked": 0, "applied": 0, "failed": 0, "expired": 0}
    pending = (Recharge.objects.filter(status=Recharge.STATUS_PENDING, source=Recharge.SOURCE_APP,
                                       synced_at__lt=now - PENDING_RECHECK_AFTER)
               .exclude(provider_reference="").order_by("synced_at"))
    for recharge in pending.iterator():
        outcome = "PENDING"
        if not recharge.provider_reference.startswith("VSE-") and pawapay_configured():
            try:
                _, data = pawapay_fetch_deposit(recharge.provider_reference)
            except Exception:  # réseau, DNS, délai : on réessaiera au prochain passage
                logger.warning("Dépôt PawaPay %s illisible pendant le balayage", recharge.provider_reference)
                continue
            summary["rechecked"] += 1
            outcome = settle_pawapay_deposit(recharge, data)
        if outcome == "APPLIED":
            summary["applied"] += 1
        elif outcome == "FAILED":
            summary["failed"] += 1
        elif outcome == "PENDING" and recharge.synced_at < now - PENDING_EXPIRE_AFTER:
            summary["expired"] += Recharge.objects.filter(
                pk=recharge.pk, status=Recharge.STATUS_PENDING).update(status=Recharge.STATUS_FAILED)
    return summary
