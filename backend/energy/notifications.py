"""Notifications sortantes : e-mail (SMTP), SMS (Twilio) et WhatsApp (Meta Cloud API / Twilio).

Uniquement les API officielles des prestataires, aucun intermédiaire :

- E-mail : SMTP Django. Gmail par défaut (mot de passe d'application, ~500 envois/jour) ;
  en volume, n'importe quel relais SMTP professionnel (Brevo, Amazon SES, SendGrid…)
  via ``EMAIL_HOST`` / ``EMAIL_PORT`` sans changer le code.
- SMS : API REST Twilio ``/2010-04-01/Accounts/{sid}/Messages.json`` (numéro
  ``TWILIO_SMS_FROM`` ou service de messagerie ``TWILIO_MESSAGING_SERVICE_SID``).
- WhatsApp : Meta Cloud API ``graph.facebook.com/{version}/{phone_id}/messages`` si
  ``WHATSAPP_CLOUD_TOKEN`` est défini, sinon Twilio WhatsApp.
- Telegram : Bot API officielle ``api.telegram.org/bot<jeton>/sendMessage``, GRATUITE
  (aucun coût par message, pas de modèle à faire approuver). L'abonné relie d'abord sa
  discussion au bot (lien de son espace abonné, cf. ``telegram.py``).

WhatsApp n'accepte un texte libre que dans les 24 h qui suivent un message du client.
Une alerte est un message à l'initiative de l'entreprise : il faut un MODÈLE approuvé
(``WHATSAPP_TEMPLATE_NAME`` chez Meta, ``TWILIO_WHATSAPP_CONTENT_SID`` chez Twilio)
avec une variable ``{{1}}`` qui reçoit le texte du message.

Chaque envoi est consigné dans ``NotificationLog`` (statut, identifiant du message chez
le prestataire, erreur). Un canal non configuré est signalé comme tel : aucun envoi
n'est jamais simulé comme réussi.
"""
import base64
import json
import logging
import os
import re
from decimal import Decimal
import smtplib
import socket
from concurrent.futures import ThreadPoolExecutor
import time
import urllib.error
import urllib.parse
import urllib.request

from django import db

from . import keypad_token
from django.conf import settings
from django.core.mail import EmailMessage
from django.core.mail.message import make_msgid

logger = logging.getLogger(__name__)

TWILIO_MESSAGES_URL = "https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
META_MESSAGES_URL = "https://graph.facebook.com/{version}/{phone_id}/messages"
# Version Graph API par défaut : v26.0 (juillet 2026). La v21.0 est retirée le 21/01/2027.
META_API_VERSION = "v26.0"
TELEGRAM_API_URL = "https://api.telegram.org/bot{token}/{method}"
CHANNELS = ("email", "sms", "whatsapp", "telegram")
# Types d'alerte poussés vers l'abonné hors de l'application.
NOTIFIED_PREFIXES = ("CREDIT_SEUIL_", "SOLDE_EPUISE", "PLAN_QUOTA_")
# Nouvelles tentatives sur erreur passagère (réseau, 429, 5xx) : 3 essais au total.
RETRY_DELAYS = (2, 6)
TRANSIENT_HTTP = {408, 429, 500, 502, 503, 504}


class DeliveryError(RuntimeError):
    def __init__(self, message: str, attempts: int = 1):
        super().__init__(message)
        self.attempts = attempts


def to_e164(raw: str) -> str:
    """Numéro au format international « +243… ». Chaîne vide si le numéro est inexploitable.

    Les numéros locaux RDC (0993…, 993…) reçoivent l'indicatif 243 ; un numéro
    déjà international (+250…, 00250…) est conservé.
    """
    text = (raw or "").strip()
    digits = re.sub(r"\D", "", text)
    if not digits:
        return ""
    if text.startswith("+"):
        pass
    elif digits.startswith("00"):
        digits = digits[2:]
    elif digits.startswith("0") and len(digits) == 10:
        digits = "243" + digits[1:]
    elif len(digits) == 9:
        digits = "243" + digits
    return f"+{digits}" if 10 <= len(digits) <= 15 else ""


def template_parameter(text: str) -> str:
    """Texte accepté comme variable de modèle WhatsApp.

    Meta refuse (erreurs 131009 / 132018) une variable contenant un retour à la ligne,
    une tabulation ou plus de 4 espaces consécutives ; longueur limitée à 1024.
    """
    flat = re.sub(r"\s*[\r\n\t]+\s*", " · ", (text or "").strip())
    flat = re.sub(r" {4,}", "   ", flat)
    return flat[:1024]


def _post(url: str, headers: dict, data: bytes, timeout: int = 15) -> tuple[int, dict]:
    """POST sans dépendance externe. Retourne (statut HTTP, corps JSON)."""
    if settings.TESTING:  # jamais d'appel réel à un prestataire pendant les tests
        raise DeliveryError("envoi réel interdit pendant les tests")
    request = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read().decode("utf-8"))
        except Exception:
            body = {"message": str(exc.reason)}
        return exc.code, body


def _sleep(seconds: float) -> None:
    if not settings.TESTING:
        time.sleep(seconds)


def _post_with_retry(url: str, headers: dict, data: bytes) -> tuple[int, dict, int]:
    """POST avec nouvelles tentatives sur erreur passagère. Retourne (statut, corps, essais)."""
    attempt = 0
    while True:
        attempt += 1
        try:
            status_code, body = _post(url, headers, data)
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as exc:
            if attempt > len(RETRY_DELAYS):
                raise DeliveryError(f"prestataire injoignable : {exc}", attempt) from exc
            _sleep(RETRY_DELAYS[attempt - 1])
            continue
        if status_code in TRANSIENT_HTTP and attempt <= len(RETRY_DELAYS):
            _sleep(RETRY_DELAYS[attempt - 1])
            continue
        return status_code, body, attempt


# ---------------------------------------------------------------------------
# Prestataires
# ---------------------------------------------------------------------------
def _twilio_configured() -> bool:
    return bool(os.getenv("TWILIO_ACCOUNT_SID") and os.getenv("TWILIO_AUTH_TOKEN"))


def _twilio_post(fields: dict) -> tuple[str, int]:
    callback = os.getenv("TWILIO_STATUS_CALLBACK_URL", "")
    if callback:  # accusés delivered / read / failed renvoyés vers /api/webhooks/twilio/status/
        fields = {**fields, "StatusCallback": callback}
    sid, token = os.getenv("TWILIO_ACCOUNT_SID", ""), os.getenv("TWILIO_AUTH_TOKEN", "")
    credentials = base64.b64encode(f"{sid}:{token}".encode()).decode("ascii")
    status_code, response, attempts = _post_with_retry(
        TWILIO_MESSAGES_URL.format(sid=sid),
        {"Authorization": f"Basic {credentials}", "Content-Type": "application/x-www-form-urlencoded"},
        urllib.parse.urlencode(fields).encode("utf-8"),
    )
    if status_code >= 300:
        raise DeliveryError(f"Twilio HTTP {status_code} : {response.get('message', 'envoi refusé')}", attempts)
    return str(response.get("sid", "")), attempts


def _twilio_send(sender: str, recipient: str, body: str) -> tuple[str, int]:
    """Message texte Twilio (SMS, ou WhatsApp dans la fenêtre de 24 h)."""
    return _twilio_post({"From": sender, "To": recipient, "Body": body})


def _twilio_sms(phone: str, body: str) -> tuple[str, int]:
    service = os.getenv("TWILIO_MESSAGING_SERVICE_SID", "")
    if service:
        # Service de messagerie : choix automatique de l'expéditeur (numéro ou nom alphanumérique).
        return _twilio_post({"MessagingServiceSid": service, "To": phone, "Body": body})
    return _twilio_send(os.getenv("TWILIO_SMS_FROM", ""), phone, body)


def _twilio_whatsapp(phone: str, body: str) -> tuple[str, int]:
    sender = "whatsapp:" + os.getenv("TWILIO_WHATSAPP_FROM", "").removeprefix("whatsapp:")
    content_sid = os.getenv("TWILIO_WHATSAPP_CONTENT_SID", "")
    if content_sid:
        # Modèle approuvé (Content API) : obligatoire hors fenêtre de 24 h.
        return _twilio_post({"From": sender, "To": f"whatsapp:{phone}", "ContentSid": content_sid,
                             "ContentVariables": json.dumps({"1": template_parameter(body)})})
    return _twilio_send(sender, f"whatsapp:{phone}", body)


def _meta_whatsapp_send(recipient: str, body: str) -> tuple[str, int]:
    token = os.getenv("WHATSAPP_CLOUD_TOKEN", "")
    phone_id = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
    template = os.getenv("WHATSAPP_TEMPLATE_NAME", "")
    message = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": recipient.lstrip("+")}
    if template:
        # Hors de la fenêtre de 24 h, Meta n'accepte qu'un modèle approuvé : le texte de
        # l'alerte est passé (sans retour à la ligne) comme unique variable du corps.
        message.update({
            "type": "template",
            "template": {
                "name": template,
                "language": {"code": os.getenv("WHATSAPP_TEMPLATE_LANG") or "fr"},
                "components": [{"type": "body", "parameters": [{"type": "text", "text": template_parameter(body)}]}],
            },
        })
    else:
        message.update({"type": "text", "text": {"preview_url": False, "body": body[:4096]}})
    status_code, response, attempts = _post_with_retry(
        META_MESSAGES_URL.format(version=os.getenv("WHATSAPP_API_VERSION") or META_API_VERSION, phone_id=phone_id),
        {"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json.dumps(message).encode("utf-8"),
    )
    if status_code >= 300:
        error = (response.get("error") or {}) if isinstance(response, dict) else {}
        code = f" (code {error['code']})" if error.get("code") else ""
        raise DeliveryError(f"WhatsApp Cloud API HTTP {status_code}{code} : {error.get('message', 'envoi refusé')}", attempts)
    messages = response.get("messages") or [{}]
    return str(messages[0].get("id", "")), attempts


def _telegram_configured() -> bool:
    return bool(os.getenv("TELEGRAM_BOT_TOKEN", "").strip())


def telegram_call(method: str, payload: dict, *, retry: bool = True, timeout: int = 15) -> tuple[int, dict, int]:
    """Appel de la Bot API Telegram. Retourne (statut, corps, essais).

    Le jeton fait partie de l'URL : il n'est jamais journalisé (les erreurs ne citent que
    le code et la description rendus par Telegram).
    """
    url = TELEGRAM_API_URL.format(token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(), method=method)
    headers, data = {"Content-Type": "application/json"}, json.dumps(payload).encode("utf-8")
    if retry:
        return _post_with_retry(url, headers, data)
    status_code, body = _post(url, headers, data, timeout=timeout)
    return status_code, body, 1


def _telegram_send(chat_id: str, body: str) -> tuple[str, int]:
    status_code, response, attempts = telegram_call(
        "sendMessage", {"chat_id": chat_id, "text": body[:4096], "disable_web_page_preview": True})
    if status_code >= 300 or not response.get("ok"):
        code = response.get("error_code", status_code)
        raise DeliveryError(f"Telegram HTTP {code} : {response.get('description', 'envoi refusé')}", attempts)
    return str((response.get("result") or {}).get("message_id", "")), attempts


def _email_send(recipient: str, subject: str, body: str) -> tuple[str, int]:
    message_id = make_msgid(domain=(settings.DEFAULT_FROM_EMAIL.split("@")[-1] or None))
    message = EmailMessage(subject, body, settings.DEFAULT_FROM_EMAIL, [recipient], headers={"Message-ID": message_id})
    attempt = 0
    while True:
        attempt += 1
        try:
            message.send(fail_silently=False)
            return message_id, attempt
        except (smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError, socket.timeout, TimeoutError, ConnectionError) as exc:
            if attempt > len(RETRY_DELAYS):
                raise DeliveryError(f"serveur SMTP injoignable : {exc}", attempt) from exc
            _sleep(RETRY_DELAYS[attempt - 1])
        except smtplib.SMTPException as exc:  # authentification, destinataire refusé… : définitif
            raise DeliveryError(f"SMTP : {exc}", attempt) from exc


def _whatsapp_provider() -> str:
    if os.getenv("WHATSAPP_CLOUD_TOKEN") and os.getenv("WHATSAPP_PHONE_NUMBER_ID"):
        return "meta"
    if _twilio_configured() and os.getenv("TWILIO_WHATSAPP_FROM"):
        return "twilio"
    return ""


def _whatsapp_send(phone: str, body: str) -> tuple[str, int]:
    if _whatsapp_provider() == "meta":
        return _meta_whatsapp_send(phone, body)
    return _twilio_whatsapp(phone, body)


def configured_channels() -> dict:
    """Canaux utilisables côté serveur (indépendamment des coordonnées du destinataire)."""
    return {
        "email": bool(settings.EMAIL_HOST_USER and settings.EMAIL_HOST_PASSWORD),
        "sms": _twilio_configured() and bool(os.getenv("TWILIO_SMS_FROM") or os.getenv("TWILIO_MESSAGING_SERVICE_SID")),
        "whatsapp": bool(_whatsapp_provider()),
        "telegram": _telegram_configured(),
    }


# ---------------------------------------------------------------------------
# Envoi journalisé
# ---------------------------------------------------------------------------
def _deliver(channel: str, recipient: str, subject: str, body: str, *, purpose: str,
             meter=None, reseller=None, alert=None) -> str:
    """Un envoi vers UN destinataire, consigné dans NotificationLog. Retourne ``sent`` ou ``error: …``."""
    from .models import NotificationLog

    provider = {"email": "smtp", "sms": "twilio", "whatsapp": _whatsapp_provider() or "twilio",
                "telegram": "telegram"}[channel]
    try:
        if channel == "email":
            message_id, attempts = _email_send(recipient, subject, body)
        elif channel == "sms":
            message_id, attempts = _twilio_sms(recipient, body)
        elif channel == "telegram":
            message_id, attempts = _telegram_send(recipient, body)
        else:
            message_id, attempts = _whatsapp_send(recipient, body)
        outcome, error = NotificationLog.STATUS_SENT, ""
    except Exception as exc:  # un canal en panne ne bloque ni les autres ni la télémétrie
        message_id, attempts = "", getattr(exc, "attempts", 1)
        outcome, error = NotificationLog.STATUS_FAILED, str(exc)[:500]
        logger.warning("Envoi %s (%s) vers %s en échec : %s", channel, purpose, recipient, exc)
    try:
        NotificationLog.objects.create(
            meter=meter, reseller=reseller, alert=alert, purpose=purpose, channel=channel, provider=provider,
            recipient=recipient[:254], status=outcome, provider_message_id=message_id[:128], error=error, attempts=attempts,
        )
    except Exception:  # le journal ne doit jamais empêcher l'envoi
        logger.exception("Journal de notification impossible à écrire")
    return "sent" if outcome == NotificationLog.STATUS_SENT else f"error: {error}"


def _deliver_all(targets: dict, statuses: dict, subject: str, body: str, **context) -> dict:
    """Envoie sur chaque canal ``ready`` à tous ses destinataires ; un échec = ``error: …``."""
    results = dict(statuses)
    for channel in CHANNELS:
        if results[channel] != "ready":
            continue
        outcomes = [_deliver(channel, recipient, subject, body, **context) for recipient in targets[channel]]
        errors = [outcome for outcome in outcomes if outcome != "sent"]
        results[channel] = errors[0] if errors and len(errors) == len(outcomes) else "sent"
    return results


def contact_phones(meter) -> list[str]:
    """Numéros (E.164, sans doublon) des responsables du ménage : principal puis second."""
    numbers = [meter.subscriber_phone]
    account = getattr(meter, "subscriber_account", None) if meter.pk else None
    try:
        if account is not None:
            numbers.append(account.whatsapp_phone_2)
    except Exception:  # noqa: S110 — profil absent ou supprimé : seul le numéro principal sert
        pass
    phones = []
    for raw in numbers:
        phone = to_e164(raw)
        if phone and phone not in phones:
            phones.append(phone)
    return phones


def telegram_chats(meter) -> list[str]:
    """Discussion Telegram reliée par l'abonné (liste vide si aucune)."""
    account = getattr(meter, "subscriber_account", None) if meter.pk else None
    chat = getattr(account, "telegram_chat_id", "") if account is not None else ""
    return [chat] if chat else []


def _subscriber_preferences(meter) -> dict:
    # Telegram : l'abonné l'a relié lui-même et le coupe en envoyant /stop au bot.
    try:
        account = meter.subscriber_account
    except Exception:
        return {"email": True, "sms": True, "whatsapp": True, "telegram": True}
    return {"email": account.email_alerts_enabled, "sms": True, "whatsapp": account.whatsapp_alerts_enabled,
            "telegram": True}


def notification_channels(meter) -> dict:
    """État de chaque canal pour un abonné : ``ready``, ``no_contact`` ou ``not_configured``."""
    configured = configured_channels()
    has_contact = {
        "email": bool(meter.subscriber_email),
        "sms": bool(contact_phones(meter)),
        "whatsapp": bool(contact_phones(meter)),
        "telegram": bool(telegram_chats(meter)),
    }
    return {
        channel: "not_configured" if not configured[channel] else "ready" if has_contact[channel] else "no_contact"
        for channel in CHANNELS
    }


def send_notification(meter, subject: str, body: str, *, purpose: str = "ESSAI", alert=None,
                      respect_preferences: bool = False) -> dict:
    """Envoie le message à l'abonné sur chaque canal prêt. Retourne le résultat par canal.

    Valeurs : ``sent``, ``not_configured``, ``no_contact``, ``disabled`` (l'abonné a coupé ce
    canal pour les alertes) ou ``error: <détail>``. Les DEUX responsables du ménage reçoivent
    les SMS / WhatsApp. ``respect_preferences`` vaut True pour les alertes ; un token acheté
    ou un message d'essai demandé par l'abonné part toujours.
    """
    statuses = notification_channels(meter)
    if respect_preferences:
        for channel, enabled in _subscriber_preferences(meter).items():
            if not enabled and statuses[channel] == "ready":
                statuses[channel] = "disabled"
    phones = contact_phones(meter)
    targets = {"email": [meter.subscriber_email], "sms": phones, "whatsapp": phones, "telegram": telegram_chats(meter)}
    return _deliver_all(targets, statuses, subject, body, purpose=purpose, meter=meter, alert=alert)


def reseller_contacts(reseller) -> dict:
    phones = []
    for raw in (reseller.phone, reseller.phone_2):
        phone = to_e164(raw)
        if phone and phone not in phones:
            phones.append(phone)
    return {"email": [reseller.email] if reseller.email else [], "sms": phones, "whatsapp": phones, "telegram": []}


def notify_reseller(reseller, subject: str, body: str, purpose: str = "REVENDEUR") -> dict:
    """Message au revendeur (dossier reçu, agrément, suspension…) sur e-mail, SMS et WhatsApp."""
    configured = configured_channels()
    targets = reseller_contacts(reseller)
    statuses = {
        channel: "not_configured" if not configured[channel] else "ready" if targets[channel] else "no_contact"
        for channel in CHANNELS
    }
    return _deliver_all(targets, statuses, subject, body, purpose=purpose, reseller=reseller)


# Envois en tâche de fond : un réservoir BORNÉ de fils (et non un fil par envoi) pour
# qu'un afflux de ventes ou d'alertes ne crée pas des centaines de fils ; les envois en
# trop attendent leur tour dans la file. Taille réglable (VIRUNGA_BACKGROUND_WORKERS).
_BACKGROUND = ThreadPoolExecutor(max_workers=int(os.getenv("VIRUNGA_BACKGROUND_WORKERS", "4")),
                                 thread_name_prefix="vse-envoi")


def _background_task(function, args, kwargs) -> None:
    try:
        function(*args, **kwargs)
    except Exception:  # l'erreur est journalisée : rien ne remonte vers la réponse déjà envoyée
        logger.exception("Tâche de fond en échec : %s", getattr(function, "__name__", function))
    finally:
        # Chaque fil a sa propre connexion à la base : la rendre une fois la tâche finie.
        db.connection.close()


def run_in_background(function, *args, **kwargs) -> None:
    """Les prestataires peuvent être lents : jamais dans le chemin de la réponse HTTP."""
    if settings.TESTING:
        function(*args, **kwargs)
        return
    _BACKGROUND.submit(_background_task, function, args, kwargs)


def alert_message(meter, alert) -> tuple[str, str]:
    name = f"{meter.subscriber_first_name} {meter.subscriber_last_name}".strip() or "abonné"
    if alert.kind.startswith("PLAN_QUOTA_"):
        subject = f"Virunga Smart Energy — programme d'énergie (compteur {meter.meter_id})"
        body = (
            f"Bonjour {name},\n{alert.message}\n"
            f"Compteur {meter.meter_id}. Suivez votre consommation en direct dans l'espace abonné, "
            f"rubrique « Programme d'énergie ».\n"
            "Virunga Smart Energy"
        )
        return subject, body
    subject = f"Virunga Smart Energy — alerte crédit (compteur {meter.meter_id})"
    body = (
        f"Bonjour {name},\n{alert.message}\n"
        f"Compteur {meter.meter_id}. Rechargez depuis votre espace abonné ou chez un revendeur agréé pour éviter la coupure.\n"
        "Virunga Smart Energy"
    )
    return subject, body


def payment_receipt_message(recharge, token: str) -> tuple[str, str]:
    """Confirmation de paiement : montant, énergie, nouveau solde et code de secours."""
    from .payments import display_amount

    meter = recharge.meter
    name = f"{meter.subscriber_first_name} {meter.subscriber_last_name}".strip() or "abonné"
    code = meter.subscriber_code or meter.meter_id
    if recharge.amount is not None:
        paid = display_amount(recharge.paid_amount if recharge.paid_amount is not None else recharge.amount,
                              recharge.paid_currency or recharge.currency)
        line = f"Nous avons bien reçu votre paiement de {paid}."
    else:
        line = "Nous avons bien reçu votre paiement."
    subject = f"Virunga Smart Energy — paiement reçu (compteur {code})"
    body = (
        f"Bonjour {name},\n{line}\n"
        f"+{recharge.energy_kwh.normalize():f} kWh crédités sur le compteur {code} ; nouveau solde : "
        f"{meter.balance_kwh.quantize(Decimal('0.01'))} kWh. Le compteur reçoit le crédit automatiquement.\n"
        f"Code de secours, seulement si le compteur ne l'a pas reçu (coupure réseau) — à saisir au clavier, "
        f"valable une fois (20 chiffres) :\n{keypad_token.group(token)}\n"
        f"Référence : {recharge.provider_reference}\n"
        "Virunga Smart Energy"
    )
    return subject, body


def dispatch_payment_receipt(recharge_id: int, token: str) -> None:
    """Envoie la confirmation de paiement (e-mail, SMS, WhatsApp) en tâche de fond.

    Message transactionnel : il part même si l'abonné a coupé les ALERTES (comme un token).
    """
    from .models import Recharge

    def run():
        recharge = Recharge.objects.select_related("meter").get(pk=recharge_id)
        results = send_notification(recharge.meter, *payment_receipt_message(recharge, token), purpose="PAIEMENT")
        logger.info("Confirmation de paiement %s (compteur %s) : %s", recharge.provider_reference,
                    recharge.meter.meter_id, results)

    run_in_background(run)


def dispatch_alerts(meter, alerts) -> None:
    """Pousse vers l'abonné les alertes de crédit qui viennent d'être créées.

    Les envois partent dans un fil séparé : un prestataire lent ne doit jamais
    retarder la réponse de télémétrie attendue par le compteur.
    """
    to_send = [alert for alert in alerts if alert.kind.startswith(NOTIFIED_PREFIXES)]
    if not to_send:
        return

    def run():
        for alert in to_send:
            results = send_notification(meter, *alert_message(meter, alert), purpose="ALERTE", alert=alert,
                                        respect_preferences=True)
            logger.info("Alerte %s (compteur %s) : %s", alert.kind, meter.meter_id, results)

    run_in_background(run)


def send_whatsapp_to(phone_raw: str, body: str, *, purpose: str = "TOKEN", meter=None, reseller=None) -> str:
    """WhatsApp vers un numéro libre (ex. client d'un revendeur). ``sent``, ``not_configured``,
    ``no_contact`` ou ``error: …`` — jamais simulé comme réussi."""
    phone = to_e164(phone_raw)
    if not phone:
        return "no_contact"
    if not configured_channels()["whatsapp"]:
        return "not_configured"
    return _deliver("whatsapp", phone, "", body, purpose=purpose, meter=meter, reseller=reseller)


# Explication en clair des codes d'erreur les plus fréquents (Meta / Twilio).
ERROR_HINTS = {
    "131030": "Meta (mode test) : ajoutez ce numéro à la liste des destinataires autorisés dans l'application Meta.",
    "131047": "Meta : plus de 24 h sans message du client ; seul un modèle approuvé (WHATSAPP_TEMPLATE_NAME) passe.",
    "132001": "Meta : le modèle n'existe pas ou n'est pas encore approuvé (vérifiez le nom et la langue fr).",
    "132000": "Meta : le nombre de variables ne correspond pas au modèle (il doit avoir une seule variable {{1}}).",
    "131009": "Meta : valeur de paramètre refusée (texte trop long ou caractères interdits).",
    "133010": "Meta : le numéro expéditeur n'est pas encore enregistré sur la Cloud API.",
    "(code 190)": "Meta : jeton expiré ou faux (le jeton temporaire ne dure que 24 h ; utilisez un jeton d'utilisateur système).",
    "63015": "Twilio bac à sable : le destinataire doit d'abord envoyer « join <mot-clé> » au numéro du bac à sable.",
    "63016": "Twilio : fenêtre de 24 h fermée ; utilisez un modèle approuvé (TWILIO_WHATSAPP_CONTENT_SID).",
    "63007": "Twilio : TWILIO_WHATSAPP_FROM n'est pas un expéditeur WhatsApp de votre compte.",
    "20003": "Twilio : Account SID ou Auth Token incorrect.",
    "21211": "Twilio : numéro du destinataire invalide.",
    "21608": "Twilio (compte d'essai) : ce numéro doit d'abord être vérifié dans la console.",
    "Telegram HTTP 401": "Telegram : TELEGRAM_BOT_TOKEN incorrect (copiez le jeton donné par @BotFather).",
    "Telegram HTTP 403": "Telegram : l'abonné a bloqué le bot ; il doit le rouvrir et renvoyer le lien de liaison.",
    "Telegram HTTP 400": "Telegram : discussion introuvable ; l'abonné doit relier à nouveau Telegram depuis son espace.",
    "SMTPAuthenticationError": "Gmail : utilisez un « mot de passe d'application » (validation en 2 étapes activée).",
    "535": "SMTP : identifiant ou mot de passe refusé (Gmail : mot de passe d'application requis).",
}


def explain_error(message: str) -> str:
    return next((hint for code, hint in ERROR_HINTS.items() if code in (message or "")), "")
