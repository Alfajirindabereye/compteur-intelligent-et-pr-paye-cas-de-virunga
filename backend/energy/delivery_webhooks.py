"""Accusés de livraison WhatsApp / SMS envoyés par les prestataires (webhooks).

- Meta WhatsApp Cloud API : ``/api/webhooks/whatsapp/``
  * GET  : vérification de l'abonnement (``hub.verify_token`` = ``WHATSAPP_VERIFY_TOKEN``) ;
  * POST : statuts ``sent / delivered / read / failed``, signés ``X-Hub-Signature-256``
    (HMAC-SHA256 du corps brut avec ``WHATSAPP_APP_SECRET``). Sans secret configuré,
    tout POST est refusé : un webhook non signé permettrait de falsifier le journal.
- Twilio (SMS et WhatsApp) : ``/api/webhooks/twilio/status/`` (StatusCallback),
  signé ``X-Twilio-Signature`` (HMAC-SHA1 de l'URL + paramètres triés, clé = Auth Token).

Le statut est rattaché à l'envoi par l'identifiant du message chez le prestataire
(``NotificationLog.provider_message_id`` : wamid Meta, SID Twilio).
"""
import base64
import hashlib
import hmac
import json
import logging
import os

from django.http import HttpResponse, HttpResponseForbidden
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from .models import NotificationLog

logger = logging.getLogger(__name__)
# Ordre de progression : un accusé plus ancien n'écrase jamais un état plus avancé.
RANK = {"queued": 0, "accepted": 0, "sending": 1, "sent": 1, "delivered": 2, "read": 3,
        "undelivered": 4, "failed": 4}


def record_status(message_id: str, state: str, error: str = "") -> int:
    state = (state or "").lower()
    if not message_id or state not in RANK:
        return 0
    updated = 0
    for log in NotificationLog.objects.filter(provider_message_id=message_id):
        if RANK.get(log.delivery_status, -1) > RANK[state]:
            continue
        log.delivery_status = state
        log.delivery_error = error[:300]
        log.delivery_updated_at = timezone.now()
        log.save(update_fields=["delivery_status", "delivery_error", "delivery_updated_at"])
        updated += 1
    return updated


@csrf_exempt
def meta_whatsapp_webhook(request):
    if request.method == "GET":
        expected = os.getenv("WHATSAPP_VERIFY_TOKEN", "")
        provided = request.GET.get("hub.verify_token", "")
        if (request.GET.get("hub.mode") == "subscribe" and expected
                and hmac.compare_digest(provided.encode(), expected.encode())):
            return HttpResponse(request.GET.get("hub.challenge", ""), content_type="text/plain")
        return HttpResponseForbidden("Vérification refusée.")
    if request.method != "POST":
        return HttpResponse(status=405)
    secret = os.getenv("WHATSAPP_APP_SECRET", "")
    signature = request.headers.get("X-Hub-Signature-256", "")
    expected = "sha256=" + hmac.new(secret.encode(), request.body, hashlib.sha256).hexdigest()
    if not secret or not hmac.compare_digest(signature.encode(), expected.encode()):
        logger.warning("Webhook WhatsApp refusé : signature absente ou invalide")
        return HttpResponseForbidden("Signature invalide.")
    try:
        payload = json.loads(request.body or b"{}")
    except ValueError:
        return HttpResponse(status=400)
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            for status in (change.get("value") or {}).get("statuses", []):
                errors = status.get("errors") or [{}]
                detail = errors[0].get("title") or errors[0].get("message") or ""
                code = errors[0].get("code")
                record_status(status.get("id", ""), status.get("status", ""), f"{code} {detail}".strip() if code else detail)
    return HttpResponse("ok")


def twilio_signature_ok(request) -> bool:
    token = os.getenv("TWILIO_AUTH_TOKEN", "")
    if not token:
        return False
    url = os.getenv("TWILIO_STATUS_CALLBACK_URL") or request.build_absolute_uri()
    data = url + "".join(f"{key}{request.POST[key]}" for key in sorted(request.POST.keys()))
    digest = base64.b64encode(hmac.new(token.encode(), data.encode("utf-8"), hashlib.sha1).digest()).decode()
    return hmac.compare_digest(digest, request.headers.get("X-Twilio-Signature", ""))


@csrf_exempt
def twilio_status_webhook(request):
    if request.method != "POST":
        return HttpResponse(status=405)
    if not twilio_signature_ok(request):
        logger.warning("Callback Twilio refusé : signature invalide")
        return HttpResponseForbidden("Signature invalide.")
    code = request.POST.get("ErrorCode", "")
    record_status(request.POST.get("MessageSid", ""), request.POST.get("MessageStatus", ""),
                  f"code {code}" if code else "")
    return HttpResponse("ok")
