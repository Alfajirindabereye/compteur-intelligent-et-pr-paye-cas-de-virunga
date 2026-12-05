# Protocole compteur ↔ serveur

Contrat commun au firmware ESP32 (`compteur_vse/`) et au simulateur Python
(`backend/energy/device_storage.py`, `simulate_meter`). La source de vérité est le serveur
(`backend/energy/serializers.py`, `views.py`, `ingestion.py`).

## Requêtes

| Route | Corps |
|---|---|
| `POST /api/iot/telemetry` | une mesure (objet JSON) |
| `POST /api/iot/telemetry/batch` | `{"meter_id": "…", "records": [mesure, …]}` — 200 au plus, 7 jours au plus |

En-tête `X-Virunga-Signature` : HMAC-SHA256, **en hexadécimal**, des **octets exacts** du corps
(clé : `Meter.hmac_secret`, créée par `firmware_config`). Sans signature valide : 401.

### Mesure

```json
{
  "message_id": "10111213-1415-4617-9819-1a1b1c1d1e1f",
  "meter_id": "VSE-GOM-000101",
  "device_timestamp": "2026-12-05T12:00:00.000+00:00",
  "voltage": 221.4, "current": 2.25, "power": 480.0,
  "energy_consumed": 1043.252, "balance_kwh": 12.5,
  "relay_status": true, "signal_strength": 64,
  "device_status": "ONLINE", "firmware_version": "esp32-1.0.0",
  "credit_acks": [7], "command_acks": ["6f1c2e8a-…"],
  "keypad_tokens": [42], "tamper": true
}
```

- `message_id` : UUID v4 unique ; un rejeu est refusé (409).
- `device_timestamp` : UTC ; une mesure **directe** doit avoir moins de 10 min et pas plus de
  5 min d'avance ; dans un lot, 7 jours au plus.
- Cohérence physique : bornes de tension / courant, `power ≤ voltage × max(current, 1) × 1,15`.
- `balance_kwh` : **solde local du compteur**, qui fait autorité ; le serveur y ajoute les
  crédits pas encore accusés.
- Accusés (`credit_acks`, `command_acks`, `keypad_tokens`) : répétés à chaque envoi jusqu'à ce
  que le serveur ne les propose plus ; dans un lot, seulement sur la mesure la plus récente.
- `tamper` : capot ouvert → alerte `BOITIER_OUVERT`.

## Réponse (202)

```json
{
  "accepted": true,
  "server_time": "2026-12-05T12:00:01.500000+00:00",
  "credits": [{"id": 12, "energy_kwh": 5.0}, {"id": 13, "energy_kwh": 2.5, "token_sequence": 42}],
  "relay_command": {"command_id": "6f1c2e8a-…", "desired_state": "OFF", "reason": "…"},
  "keypad_acks": [42]
}
```

Lot : en plus `stored`, `duplicate`, `rejected` (résultat par mesure).

| Champ | Ce que fait le compteur |
|---|---|
| `server_time` | Recale son horloge (présent aussi dans les 400) |
| `credits` | Ajoute chaque crédit **une fois par `id`**, puis l'accuse dans `credit_acks`. Si `token_sequence` correspond à un code déjà tapé au clavier, le crédit est accusé **sans** être ajouté (code de secours d'un paiement en ligne) |
| `relay_command` | `command_id` commençant par `auto-` : règle du solde, rien à accuser. Sinon commande de l'abonné, accusée dans `command_acks`. Jamais de courant sans crédit local. `reason: "isolement_abonne"` : coupure que seul le serveur lève |
| `keypad_acks` | Séquences des codes clavier enregistrées : plus besoin de les répéter |

## Erreurs

| Statut | Signification | Compteur |
|---|---|---|
| 400 + « trop ancien » / « dans le futur » | Horloge dérivée | Recale sur `server_time`, ré-horodate la file, renvoie |
| 400 (autre) | Mesure invalide | L'écarte |
| 409 | Déjà reçue (réponse perdue) | L'écarte |
| 401 / 403 / 404 | Clé ou compteur inconnus | Garde les mesures, réessaie plus tard |
| 0, 408, 429, 5xx | Réseau, surcharge | Garde, attente croissante (5 s → 5 min, ±20 %) |

## Codes de recharge de 20 chiffres

Bloc de 64 bits : séquence (18 bits) | énergie en Wh (21 bits) | MAC (25 bits), chiffré par un
Feistel à 4 tours. PRF = HMAC-SHA256(clé, étiquette + valeur sur 8 octets gros-boutiste),
8 premiers octets. Clé du compteur = HMAC-SHA256(`VIRUNGA_TOKEN_SECRET`,
`"vse-keypad-v1:" + meter_id`) : elle ne vérifie que les codes de CE compteur. Référence :
`backend/energy/keypad_token.py` ; firmware : `vse_clavier_code.cpp` (vecteurs communs dans
`test/natif/vecteurs.h`).

Anti-rejeu local : fenêtre glissante de 1024 séquences. Après saisie, la séquence part dans
`keypad_tokens` jusqu'à son accusé `keypad_acks` ; le serveur marque le code utilisé (refusé
ensuite dans l'application web) et inscrit la recharge sans toucher au solde.
