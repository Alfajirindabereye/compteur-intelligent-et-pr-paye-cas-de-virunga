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
import urllib.request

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
        if not same_deposit or not payment_covers_recharge(recharge, data.get("amount") or data.get("depositedAmount"), data.get("currency")):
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


def flutterwave_secret() -> str:
    return os.getenv("FLUTTERWAVE_SECRET_KEY", "")


def request_pawapay_deposit(reference: str, amount_cdf, phone: str, network: str) -> tuple[int, dict]:
    """Demande de dépôt PawaPay V2 (POST /v2/deposits) : l'abonné autorise ensuite sur son téléphone.

    Contrat réel : payer.accountDetails.{phoneNumber, provider} (docs.pawapay.io/v2).
    """
    return _http_post_json(
        _pawapay_deposits_url(),
        {"Authorization": f"Bearer {_pawapay_token()}"},
        {
            "depositId": reference,
            "amount": str(amount_cdf),
            "currency": "CDF",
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
    verified = (
        str(data.get("status", "")).lower() == "successful"
        and str(data.get("tx_ref", "")) == tx_ref
        and payment_covers_recharge(recharge, data.get("amount"), data.get("currency"))
    )
    if verified:
        complete_pending_recharge(recharge)
    return verified
