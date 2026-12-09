"""« Code oublié » : lien de réinitialisation à usage unique, valable 30 minutes.

- L'abonné donne le code de son compteur (20 chiffres). La réponse est TOUJOURS la même,
  que le compteur existe ou non, qu'un e-mail ou un Telegram soit lié ou non.
- Le lien part seulement vers les contacts déjà enregistrés : l'adresse e-mail du profil et
  la discussion Telegram reliée. Jamais vers une adresse fournie dans la demande.
- Le jeton est signé (``django.core.signing``, clé ``SECRET_KEY``) et contient une empreinte
  du code secret haché actuel : dès que le code change, le lien ne vaut plus rien (usage
  unique), sans table supplémentaire. Il expire au bout de ``RESET_TTL``.
- Le nouveau code suit la règle habituelle (8 caractères, lettres, chiffres, signe), reste
  haché, lève le blocage et ferme toutes les sessions ouvertes du compte.
"""
from __future__ import annotations

import hashlib
import os
from datetime import timedelta

from django.core import signing

from .models import Subscriber

RESET_TTL = timedelta(minutes=30)
_SALT = "energy.code_reset"
FORGOT_NEUTRAL_DETAIL = (
    "Si une adresse e-mail ou un compte Telegram est lié à ce compteur, un lien pour choisir "
    "un nouveau code vient d'y être envoyé (valable 30 minutes). Sinon, contactez un agent ou "
    "votre revendeur."
)
INVALID_LINK_DETAIL = "Ce lien n'est plus valable. Demandez-en un nouveau."


def _fingerprint(subscriber: Subscriber) -> str:
    return hashlib.sha256((subscriber.secret_hash or "").encode()).hexdigest()[:20]


def make_reset_token(subscriber: Subscriber) -> str:
    return signing.dumps({"s": subscriber.pk, "f": _fingerprint(subscriber)}, salt=_SALT, compress=True)


def subscriber_for_token(token: str) -> Subscriber | None:
    """Abonné du lien, ou ``None`` si le lien est faux, expiré ou déjà utilisé."""
    try:
        data = signing.loads(token, salt=_SALT, max_age=RESET_TTL.total_seconds())
    except signing.BadSignature:  # comprend SignatureExpired
        return None
    subscriber = Subscriber.objects.select_related("meter").filter(pk=data.get("s")).first()
    if subscriber is None or not subscriber.secret_hash or data.get("f") != _fingerprint(subscriber):
        return None
    return subscriber


def public_base_url(request) -> str:
    """Adresse publique du site, pour le lien envoyé (jamais l'adresse du back-office)."""
    configured = os.getenv("VSE_PUBLIC_URL", "").strip()
    if configured:
        return configured.rstrip("/")
    domain = os.getenv("VSE_DOMAIN", "").strip()
    if domain:
        return f"https://{domain}"
    return request.build_absolute_uri("/").rstrip("/")


def reset_link(request, subscriber: Subscriber) -> str:
    return f"{public_base_url(request)}/?code-oublie={make_reset_token(subscriber)}"


def send_reset_link(subscriber: Subscriber, link: str) -> dict:
    """Envoie le lien par e-mail et Telegram seulement (jamais SMS ni WhatsApp : coût, partage)."""
    from .notifications import _deliver_all, notification_channels, telegram_chats

    meter = subscriber.meter
    statuses = notification_channels(meter)
    for channel in ("sms", "whatsapp"):
        statuses[channel] = "disabled"
    targets = {"email": [meter.subscriber_email], "sms": [], "whatsapp": [], "telegram": telegram_chats(meter)}
    minutes = int(RESET_TTL.total_seconds() // 60)
    body = (
        "Virunga Smart Energy : vous avez demandé à changer votre code secret.\n"
        f"Ouvrez ce lien pour en choisir un nouveau (valable {minutes} minutes, une seule fois) :\n"
        f"{link}\n"
        "Si vous n'avez rien demandé, ignorez ce message : votre code actuel reste valable."
    )
    return _deliver_all(targets, statuses, "Votre nouveau code secret", body, purpose="CODE_OUBLIE", meter=meter)


def has_reset_channel(subscriber: Subscriber) -> bool:
    from .notifications import notification_channels

    statuses = notification_channels(subscriber.meter)
    return statuses.get("email") == "ready" or statuses.get("telegram") == "ready"
