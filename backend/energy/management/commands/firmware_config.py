"""Fichier de configuration du firmware ESP32 d'un compteur (mise en service).

    python manage.py firmware_config --meter VSE-GOM-000101 --server https://compteur.exemple.cd
    python manage.py firmware_config --meter VSE-GOM-000101 --server http://192.168.1.20:8000 --apn internet

Écrit ``firmware/compteur_vse/config_compteur.h`` (ou ``--output``) avec :

- l'identifiant du compteur et SA clé HMAC (créée si le compteur n'en a pas encore : la clé
  commune est alors refusée pour lui) ;
- sa clé des codes de recharge (32 octets, dérivée de VIRUNGA_TOKEN_SECRET : elle ne permet de
  vérifier que les codes de CE compteur) ;
- l'adresse du serveur et les paramètres du réseau mobile.

Le fichier contient des secrets : il est exclu du dépôt (.gitignore) et ne doit être copié
que sur le poste qui programme le boîtier.
"""
import secrets
from pathlib import Path
from urllib.parse import urlparse

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from energy.management.commands.provision_meter_key import KEY_BYTES
from energy.models import Meter
from energy.services import meter_token_key

DEFAULT_OUTPUT = Path(settings.BASE_DIR).parent / "firmware" / "compteur_vse" / "config_compteur.h"


def _c_string(value: str) -> str:
    if any(character in value for character in '"\\\n\r'):
        raise CommandError(f"Caractère interdit dans la valeur : {value!r}.")
    return f'"{value}"'


def render_header(meter_id: str, hmac_key: str, keypad_key: bytes, server: str, apn: str, apn_user: str,
                  apn_password: str) -> str:
    url = urlparse(server)
    if url.scheme not in ("http", "https") or not url.hostname:
        raise CommandError("--server attend une adresse http(s)://hôte[:port].")
    tls = url.scheme == "https"
    port = url.port or (443 if tls else 80)
    key_bytes = ", ".join(f"0x{byte:02x}" for byte in keypad_key)
    return f"""// Configuration du compteur {meter_id}, générée par `manage.py firmware_config`.
// SECRET : ne jamais versionner ni partager (exclu par .gitignore).
#pragma once
#include <stdint.h>

#define VSE_METER_ID {_c_string(meter_id)}
// Clé HMAC propre du compteur : signe chaque mesure (en-tête X-Virunga-Signature).
#define VSE_HMAC_KEY {_c_string(hmac_key)}
// Clé des codes de recharge de 20 chiffres (vérifiés hors réseau, au clavier).
static const uint8_t VSE_KEYPAD_KEY[32] = {{{key_bytes}}};

#define VSE_SERVER_HOST {_c_string(url.hostname)}
#define VSE_SERVER_PORT {port}
#define VSE_USE_TLS {1 if tls else 0}

// Réseau mobile (APN de l'opérateur de la carte SIM).
#define VSE_APN {_c_string(apn)}
#define VSE_APN_USER {_c_string(apn_user)}
#define VSE_APN_PASSWORD {_c_string(apn_password)}
"""


class Command(BaseCommand):
    help = "Écrit le fichier config_compteur.h du firmware ESP32 d'un compteur (clés et serveur)."

    def add_arguments(self, parser):
        parser.add_argument("--meter", required=True, help="Identifiant du compteur (meter_id).")
        parser.add_argument("--server", required=True, help="Adresse du serveur, ex. https://compteur.exemple.cd")
        parser.add_argument("--apn", default="internet", help="APN de l'opérateur mobile (défaut : internet).")
        parser.add_argument("--apn-user", default="")
        parser.add_argument("--apn-password", default="")
        parser.add_argument("--output", default=str(DEFAULT_OUTPUT), help="Fichier à écrire.")

    def handle(self, *args, **options):
        with transaction.atomic():
            meter = Meter.objects.select_for_update().filter(meter_id=options["meter"]).first()
            if meter is None:
                raise CommandError(f"Compteur inconnu : {options['meter']} (créez-le d'abord dans le back-office).")
            created = not meter.hmac_secret
            if created:
                meter.hmac_secret = secrets.token_urlsafe(KEY_BYTES)
                Meter.objects.filter(pk=meter.pk).update(hmac_secret=meter.hmac_secret)
        header = render_header(meter.meter_id, meter.hmac_secret, meter_token_key(meter), options["server"],
                               options["apn"], options["apn_user"], options["apn_password"])
        output = Path(options["output"])
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(header, encoding="utf-8", newline="\n")
        if meter.is_demo:
            self.stderr.write(self.style.WARNING("Compteur de démonstration : à ne pas installer chez un abonné."))
        if urlparse(options["server"]).scheme == "http":
            # Démonstration Wokwi derrière ngrok gratuit (TLS de l'ESP32 émulé trop lent) : les
            # mesures restent signées, mais les réponses du serveur circulent en clair.
            self.stderr.write(self.style.WARNING(
                "Adresse http:// : échanges sans TLS, pour la démonstration Wokwi seulement. "
                "Un vrai compteur doit utiliser https://."))
        self.stdout.write(self.style.SUCCESS(
            f"{output} écrit pour {meter.meter_id}"
            + (" (clé propre créée : la clé commune est désormais refusée pour ce compteur)." if created else ".")))
        self.stdout.write("Fichier SECRET : à copier seulement sur le poste qui programme le boîtier.")
