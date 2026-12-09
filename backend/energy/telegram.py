"""Telegram : liaison d'un abonné à une discussion, et traitement des messages reçus par le bot.

Telegram est un canal d'alerte GRATUIT (Bot API officielle, aucun coût par message, aucun
modèle à faire approuver). Un bot ne peut écrire qu'à quelqu'un qui lui a parlé : l'abonné
ouvre donc une fois le lien ``https://t.me/<bot>?start=<code>`` (bouton « Relier Telegram »
de son espace, ou ``manage.py telegram_bot --link <compteur>``). Telegram envoie alors
« /start <code> » au bot ; ``manage.py telegram_bot`` relève ce message et enregistre la
discussion sur le profil (``Subscriber.telegram_chat_id``). « /stop » la délie.

Le code de liaison est signé (HMAC dérivé de ``DJANGO_SECRET_KEY``) : connaître un numéro
de compteur ne suffit pas pour recevoir ses alertes.
"""
import hashlib
import hmac
import logging
import os
import re

from django.conf import settings

from .models import Subscriber
from .notifications import DeliveryError, telegram_call

logger = logging.getLogger(__name__)

CODE_PATTERN = re.compile(r"^(\d{1,12})_([0-9a-f]{24})$")
HELP = (
    "Ce bot envoie les alertes de crédit de Virunga Smart Energy.\n"
    "Pour relier votre compteur, ouvrez le lien « Relier Telegram » de votre espace abonné.\n"
    "Envoyez /stop pour ne plus recevoir les alertes."
)


def bot_username() -> str:
    return os.getenv("TELEGRAM_BOT_USERNAME", "").strip().lstrip("@")


def _signature(pk: int) -> str:
    key = hmac.new(settings.SECRET_KEY.encode(), b"virunga-telegram-link-v1", hashlib.sha256).digest()
    return hmac.new(key, f"subscriber:{pk}".encode(), hashlib.sha256).hexdigest()[:24]


def link_code(subscriber: Subscriber) -> str:
    """Paramètre ``start`` du lien (lettres, chiffres et « _ », 64 caractères au plus)."""
    return f"{subscriber.pk}_{_signature(subscriber.pk)}"


def subscriber_from_code(code: str) -> Subscriber | None:
    match = CODE_PATTERN.match((code or "").strip())
    if not match or not hmac.compare_digest(match.group(2), _signature(int(match.group(1)))):
        return None
    return Subscriber.objects.select_related("meter").filter(pk=int(match.group(1))).first()


def deep_link(subscriber: Subscriber | None, username: str = "") -> str:
    """Lien de liaison, ou chaîne vide si Telegram n'est pas configuré."""
    username = username or bot_username()
    if subscriber is None or not username or not os.getenv("TELEGRAM_BOT_TOKEN", "").strip():
        return ""
    return f"https://t.me/{username}?start={link_code(subscriber)}"


def link_state(subscriber: Subscriber | None) -> dict:
    """État renvoyé à l'espace abonné : discussion reliée ? lien pour la relier."""
    return {"linked": bool(subscriber and subscriber.telegram_chat_id), "link": deep_link(subscriber)}


def reply(chat_id: str, text: str) -> None:
    try:
        status_code, body, _ = telegram_call("sendMessage", {"chat_id": chat_id, "text": text})
        if status_code >= 300 or not body.get("ok"):
            logger.warning("Réponse Telegram refusée : %s", body.get("description", status_code))
    except DeliveryError as exc:
        logger.warning("Réponse Telegram impossible : %s", exc)


def handle_update(update: dict) -> str:
    """Traite un message reçu par le bot. Retourne ce qui a été fait (pour le journal)."""
    message = update.get("message") or {}
    chat = message.get("chat") or {}
    text = (message.get("text") or "").strip()
    if chat.get("type") != "private" or "id" not in chat:
        return "ignoré"
    chat_id = str(chat["id"])
    command, _, argument = text.partition(" ")
    command = command.split("@")[0].lower()
    if command == "/start" and argument.strip():
        subscriber = subscriber_from_code(argument)
        if subscriber is None:
            reply(chat_id, "Lien de liaison invalide. Ouvrez à nouveau « Relier Telegram » depuis votre espace abonné.")
            return "lien invalide"
        Subscriber.objects.filter(pk=subscriber.pk).update(telegram_chat_id=chat_id)
        reply(chat_id, (
            f"Bonjour {subscriber.first_name}, votre compteur {subscriber.meter.meter_id} est relié.\n"
            "Vous recevrez ici les alertes de crédit (15 %, 10 %, 5 %, 3 % et 1 %) et les confirmations "
            "de paiement.\nEnvoyez /stop pour ne plus les recevoir.\nVirunga Smart Energy"
        ))
        return f"relié au compteur {subscriber.meter.meter_id}"
    if command == "/stop":
        count = Subscriber.objects.filter(telegram_chat_id=chat_id).update(telegram_chat_id="")
        reply(chat_id, "Vous ne recevrez plus les alertes ici. Pour les réactiver, ouvrez à nouveau "
                       "« Relier Telegram » depuis votre espace abonné." if count else HELP)
        return f"délié ({count} compteur(s))" if count else "aide"
    reply(chat_id, HELP)
    return "aide"
