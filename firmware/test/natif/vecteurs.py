"""Produit vecteurs.h à partir du code Python du SERVEUR (source de vérité des codes).

    python firmware/test/natif/vecteurs.py      (depuis la racine du dépôt)

Les tests natifs du firmware comparent son calcul à ces valeurs : un écart d'un seul bit entre
l'ESP32 et Django fait échouer `lancer.py`.
"""
import hashlib
import hmac
import json
import sys
from decimal import Decimal
from pathlib import Path

RACINE = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(RACINE / "backend"))

from energy.keypad_token import encode, meter_key  # noqa: E402  (chemin ajouté juste avant)

SECRET = "secret-de-test-des-codes"  # noqa: S105  (secret de TEST, publié avec les vecteurs)
COMPTEUR = "VSE-TEST-001"
CODES = [(1, 1), (1, 5000), (42, 12345), (1000, 250), (262143, 2097151), (77, 1500)]
HMACS = [
    ("key", "The quick brown fox jumps over the lazy dog"),
    ("cle-commune-0123456789" * 4, '{"meter_id":"VSE-1","records":[]}' * 9),  # clé et message > 64 octets
    ("", ""),
]


def c_string(text: str) -> str:
    return json.dumps(text)  # guillemets et barres obliques échappés comme en C


def main() -> None:
    key = meter_key(SECRET, COMPTEUR)
    lignes = [
        "// Vecteurs produits par backend/energy/keypad_token.py et hashlib (scripts : test/natif/vecteurs.py).",
        "#pragma once",
        "#include <stdint.h>",
        "static const uint8_t KEY[32] = {" + ", ".join(f"0x{octet:02x}" for octet in key) + "};",
        "struct CodeVector { const char* code; uint32_t sequence; uint32_t energy_wh; };",
        "static const CodeVector CODES[] = {",
    ]
    for sequence, wh in CODES:
        code = encode(key, sequence, Decimal(wh) / 1000)
        lignes.append(f'  {{"{code}", {sequence}, {wh}}},')
    lignes.append("};")
    autre = encode(meter_key(SECRET, "VSE-TEST-002"), 42, Decimal("12.345"))
    lignes.append(f'static const char* CODE_OTHER_METER = "{autre}";')
    lignes.append("struct HmacVector { const char* key; const char* message; const char* hex; };")
    lignes.append("static const HmacVector HMACS[] = {")
    for cle, message in HMACS:
        empreinte = hmac.new(cle.encode(), message.encode(), hashlib.sha256).hexdigest()
        lignes.append(f"  {{{c_string(cle)}, {c_string(message)}, \"{empreinte}\"}},")
    lignes.append("};")
    sortie = Path(__file__).with_name("vecteurs.h")
    sortie.write_text("\n".join(lignes) + "\n", encoding="utf-8", newline="\n")
    print(f"{sortie} écrit")


if __name__ == "__main__":
    main()
