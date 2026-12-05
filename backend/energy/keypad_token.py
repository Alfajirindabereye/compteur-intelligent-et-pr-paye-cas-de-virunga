"""Code de recharge à 20 chiffres, saisi au clavier numérique du compteur.

Même principe que les compteurs prépayés du marché (norme STS) : le code se tape sur un
pavé de 0 à 9 et le compteur le vérifie SEUL, sans réseau, avec une clé qui lui est propre.

Construction (64 bits, écrits en décimal sur 20 chiffres, car 2^64 < 10^20) :

    séquence (18 bits) | énergie en Wh (21 bits) | code d'authentification (25 bits)

puis le bloc est chiffré par un réseau de Feistel à 4 tours (HMAC-SHA256 comme fonction de
tour). Le chiffrement rend les codes imprévisibles : deux recharges successives ne se
ressemblent pas, et l'énergie ou la séquence ne se lisent pas dans les chiffres.

Sécurité :
- la clé du compteur est dérivée de la clé des tokens (serveur seul) et de l'identifiant du
  compteur : un code fait pour un compteur est refusé par tous les autres ; un compteur
  démonté ne livre que SA clé, jamais celle qui fabrique les codes des autres ;
- 25 bits d'authentification : une chance sur 33 millions par essai au hasard, et le clavier
  se bloque après 5 codes faux (``views.ManualTokenApplyView``) ;
- la séquence, unique par compteur, empêche de rejouer un code déjà saisi.

Module sans dépendance à Django : c'est exactement ce que le firmware embarquerait.
"""
import hashlib
import hmac
from decimal import ROUND_DOWN, Decimal

SEQUENCE_BITS = 18
ENERGY_BITS = 21
MAC_BITS = 25
MAX_SEQUENCE = (1 << SEQUENCE_BITS) - 1          # 262 143 codes par compteur
MAX_ENERGY_WH = (1 << ENERGY_BITS) - 1           # 2 097,151 kWh par code
DIGITS = 20
ROUNDS = 4


class KeypadTokenError(ValueError):
    """Code refusé : mal saisi, falsifié ou destiné à un autre compteur."""


def meter_key(token_secret: str, meter_id: str) -> bytes:
    """Clé propre à un compteur, installée dans son firmware lors de sa mise en service."""
    return hmac.new(token_secret.encode(), b"vse-keypad-v1:" + meter_id.encode(), hashlib.sha256).digest()


def _prf(key: bytes, label: bytes, value: int, size: int) -> int:
    digest = hmac.new(key, label + value.to_bytes(8, "big"), hashlib.sha256).digest()
    return int.from_bytes(digest[:8], "big")


def _mac(key: bytes, data: int) -> int:
    return _prf(key, b"mac", data, 8) >> (64 - MAC_BITS)


def _feistel(key: bytes, block: int, decrypt: bool = False) -> int:
    left, right = block >> 32, block & 0xFFFFFFFF
    rounds = range(ROUNDS - 1, -1, -1) if decrypt else range(ROUNDS)
    for index in rounds:
        if decrypt:
            left, right = right ^ (_prf(key, bytes([index]), left, 8) & 0xFFFFFFFF), left
        else:
            left, right = right, left ^ (_prf(key, bytes([index]), right, 8) & 0xFFFFFFFF)
    return (left << 32) | right


def energy_to_wh(energy_kwh) -> int:
    """kWh → Wh entiers (le code porte l'énergie au Wh près, arrondi vers le bas)."""
    return int((Decimal(str(energy_kwh)) * 1000).to_integral_value(rounding=ROUND_DOWN))


def encode(key: bytes, sequence: int, energy_kwh) -> str:
    """Code de 20 chiffres pour ``energy_kwh`` (au Wh près), numéro ``sequence``."""
    energy_wh = energy_to_wh(energy_kwh)
    if not 1 <= sequence <= MAX_SEQUENCE:
        raise KeypadTokenError(f"Numéro de code hors limites (1 à {MAX_SEQUENCE}).")
    if not 1 <= energy_wh <= MAX_ENERGY_WH:
        raise KeypadTokenError("Énergie hors limites pour un code (0,001 à 2 097 kWh).")
    data = (sequence << ENERGY_BITS) | energy_wh
    block = (data << MAC_BITS) | _mac(key, data)
    return f"{_feistel(key, block):0{DIGITS}d}"


def normalize(text: str) -> str:
    """Garde les chiffres : « 1234 5678-9012… » → « 12345678 9012… » sans séparateurs."""
    return "".join(character for character in str(text) if character.isdigit())


def looks_like_keypad_code(text: str) -> bool:
    cleaned = str(text).replace(" ", "").replace("-", "")
    return cleaned.isdigit() and len(cleaned) == DIGITS


def decode(key: bytes, text: str) -> tuple[int, Decimal]:
    """(séquence, énergie en kWh) d'un code valide pour cette clé ; ``KeypadTokenError`` sinon."""
    digits = normalize(text)
    if len(digits) != DIGITS:
        raise KeypadTokenError(f"Le code de recharge compte {DIGITS} chiffres.")
    number = int(digits)
    if number >= 1 << 64:
        raise KeypadTokenError("Code de recharge invalide pour ce compteur.")
    block = _feistel(key, number, decrypt=True)
    data, mac = block >> MAC_BITS, block & ((1 << MAC_BITS) - 1)
    if not hmac.compare_digest(mac.to_bytes(4, "big"), _mac(key, data).to_bytes(4, "big")):
        raise KeypadTokenError("Code de recharge invalide pour ce compteur.")
    sequence, energy_wh = data >> ENERGY_BITS, data & MAX_ENERGY_WH
    if sequence < 1 or energy_wh < 1:
        raise KeypadTokenError("Code de recharge invalide pour ce compteur.")
    return sequence, Decimal(energy_wh) / 1000


def group(digits: str) -> str:
    """Affichage lisible : « 1234 5678 9012 3456 7890 »."""
    digits = normalize(digits)
    return " ".join(digits[index:index + 4] for index in range(0, len(digits), 4))
