# Firmware du compteur (ESP32, Arduino)

Programme du boîtier physique : ESP32 + SIM800L (GSM) + PZEM-004T v3 + écran LCD 20x4 + clavier
4x4 + relais. Il parle **exactement le même protocole** que le simulateur du serveur
(`manage.py simulate_meter`) : mesures signées HMAC-SHA256, crédits et ordres de relais accusés,
store & forward, codes de recharge de 20 chiffres vérifiés **hors réseau**. Contrat détaillé :
[PROTOCOLE.md](PROTOCOLE.md).

| Dossier / fichier | Rôle |
|---|---|
| `compteur_vse/compteur_vse.ino` | Programme principal (2 tâches : interface sur le cœur 1, réseau sur le cœur 0) |
| `compteur_vse/config.h` | Broches, rythmes d'envoi, modem |
| `compteur_vse/config_compteur.h` | **Secrets** du compteur (clés, serveur, APN) — généré, jamais versionné |
| `vse_sha256`, `vse_clavier_code`, `vse_journal`, `vse_protocole`, `vse_logique`, `vse_envoi` | Cœur portable, sans Arduino, testé sur PC |
| `vse_materiel`, `vse_capteur`, `vse_reseau` | Matériel : écran, clavier, buzzer, LED, relais, capot, PZEM, GSM / Wi-Fi |
| `wokwi/` | Montage simulé (Wokwi) pour tester sans matériel |
| `test/natif/` | Tests du cœur sur PC, vecteurs tirés du code Python du serveur |

## Câblage

| Organe | Broches ESP32 |
|---|---|
| SIM800L (GSM) | RX **16** ← TX du modem, TX **17** → RX du modem |
| PZEM-004T v3 | RX **35** ← TX du PZEM, TX **23** → RX du PZEM |
| LCD 20x4 I2C (0x27) | SDA **21**, SCL **22** |
| Clavier 4x4 | lignes **13, 12, 14, 27**, colonnes **26, 25, 33, 32** |
| Buzzer | **15** |
| Relais de coupure | **4** |
| LED verte / rouge | **18** / **19** (résistance 220 Ω) |
| Contact du capot (boîtier) | **5** → masse quand le capot est fermé (pull-up interne) |

Points d'attention :

- **SIM800L** : alimentation 3,7–4,2 V capable de **2 A en pointe** (batterie Li-ion ou
  régulateur dédié + condensateur 1000 µF). Alimenté par le 3,3 V ou le 5 V de l'ESP32, il
  redémarre à chaque émission. Ses broches sont en 2,8 V : un diviseur sur la ligne TX 17 → RX
  du modem est conseillé.
- **GPIO 12** (ligne 2 du clavier) est une broche de démarrage : ne pas appuyer sur le clavier
  pendant la mise sous tension.
- **GPIO 35** est une entrée seule : elle convient pour la réception du PZEM.
- **PZEM-004T** : côté 5 V, sa ligne TX vers la broche 35 passe par un diviseur (5 V → 3,3 V).
- **Relais** : `RELAY_ACTIVE_LEVEL` dans `config.h` (`HIGH` par défaut ; `LOW` pour la plupart des
  modules à optocoupleur). Le relais est ouvert tant que l'état du compteur n'est pas relu.

## Mise en service d'un compteur

1. Créer le compteur dans `/gestion/` (identifiant, secteur, code de 20 chiffres).
2. Sur le serveur, générer sa configuration :

   ```bash
   cd backend
   .venv\Scripts\python manage.py firmware_config --meter VSE-GOM-000101 --server https://compteur.exemple.cd --apn internet
   ```

   La commande crée la **clé HMAC propre** du compteur (la clé commune est ensuite refusée pour
   lui) et écrit `firmware/compteur_vse/config_compteur.h` : identifiant, clé HMAC, clé des codes
   de recharge (32 octets, propre à ce compteur), serveur, APN. **Ce fichier est secret** : exclu
   par `.gitignore`, à garder seulement sur le poste qui programme le boîtier.
3. Compiler et flasher (PlatformIO, `pip install platformio`) :

   ```bash
   cd firmware
   pio run -e compteur -t upload
   pio device monitor -b 115200
   ```

Sans `config_compteur.h`, le firmware compile avec `config_compteur.exemple.h` (clé fictive) :
le serveur refuse alors ses mesures (401), ce qui est voulu.

## TLS du SIM800L (TLS 1.0 seulement)

Le TLS intégré au SIM800L s'arrête à **TLS 1.0**, refusé par tout serveur HTTPS moderne (Caddy
exige TLS 1.2 ou 1.3). La solution retenue :

- le modem ne transporte que du **TCP brut** (TinyGSM) ;
- le **TLS 1.2 est fait par l'ESP32** (mbedTLS, bibliothèque `SSLClient`), avec vérification
  du certificat du serveur par l'autorité racine de Let's Encrypt (`certificats.h`, ISRG Root
  X1 et X2) ;
- la vérification des dates du certificat exige l'heure : elle vient du réseau mobile (NITZ,
  `AT+CLTS=1`), sinon du NTP du modem, sinon de l'en-tête `Date` d'une requête en clair sur le
  port 80 du serveur ; l'heure fine vient ensuite de `server_time`.

Cette solution fonctionne avec n'importe quel modem 2G/4G (SIM800L, SIM7600, A7670), sans
dépendre de son micrologiciel. En plus du TLS, chaque mesure est signée HMAC : même un relais
TLS mal configuré ne permettrait pas de fabriquer une mesure.

## Envoi adapté au GSM

- Une mesure toutes les **15 s**, envoyées toutes les **60 s** sur une connexion TLS **gardée
  ouverte** (keep-alive : une poignée de main TLS en 2G coûte plusieurs secondes et ≈ 5 Ko).
- File en flash (LittleFS, ≈ 62 h de mesures) : rien n'est perdu pendant une coupure réseau
  ou de courant.
- Arriéré envoyé par **lots de 25 mesures** (≈ 8 Ko) sur `/api/iot/telemetry/batch` : un lot
  coupé en route est simplement renvoyé, le serveur reconnaît les doublons par `message_id`.
- Échecs : attente doublée à chaque fois (5 s → 5 min) avec une gigue de ±20 %, pour que des
  centaines de compteurs ne reviennent pas tous à la même seconde.
- Saisie d'un code au clavier ou ouverture du capot : envoi immédiat, sans attendre la minute.

## Utilisation par l'abonné

| Touche | Action |
|---|---|
| `0`–`9` | Saisir un code de recharge (20 chiffres) |
| `#` | Valider le code |
| `*` | Effacer le dernier chiffre |
| `C` | Annuler la saisie |
| `A` | Détails : identifiant, index, tension, puissance, version |
| `B` | Réseau : signal, mesures en attente, heure UTC |

Le code est vérifié **par le compteur seul** (pas de réseau nécessaire), crédité une seule fois,
puis signalé au serveur à la prochaine connexion. 5 codes faux bloquent le clavier 15 minutes.
LED verte : courant fourni ; rouge fixe : coupé ; rouge clignotante : crédit faible ou capot
ouvert.

## Tester dans Wokwi (sans matériel)

Le montage `wokwi/diagram.json` reprend **les mêmes broches**. Seules différences de la cible
`wokwi` : Wi-Fi `Wokwi-GUEST` au lieu du GSM, et un **potentiomètre** (GPIO 34) qui règle la
charge de la maison (0 à 3 kW, consommation accélérée × 60 : une minute simulée débite une heure)
au lieu du PZEM. L'interrupteur à glissière simule le capot.

1. Démarrer le serveur : `cd backend` puis `.venv\Scripts\python manage.py runserver`.
2. Générer la configuration vers le serveur du PC, joignable depuis Wokwi par la passerelle :

   ```bash
   .venv\Scripts\python manage.py firmware_config --meter VSF-DEMO-ALF-001 --server http://host.wokwi.internal:8000
   ```

3. Compiler : `cd firmware` puis `pio run -e wokwi`.
4. VS Code, extension **Wokwi Simulator** : ouvrir `firmware/wokwi/wokwi.toml`, puis
   « Wokwi: Start Simulator ». Le tableau de bord de l'abonné (`/`) montre les mesures en
   direct ; une recharge payée sur le site arrive sur l'écran du compteur.

Pour tester un code de 20 chiffres : en générer un dans l'espace d'administration ou de
revendeur pour ce compteur, puis le taper au clavier simulé et valider par `#`.

## Tests

```bash
pip install platformio ziglang      # ziglang : compilateur C++ si g++ est absent (Windows)
cd firmware
pio pkg install                     # bibliothèques (ArduinoJson pour les tests natifs)
python test/natif/lancer.py         # 175 vérifications du cœur sur PC
pio run -e compteur -e wokwi        # compilation des deux cibles
```

Les vecteurs (`test/natif/vecteurs.h`) sont produits par le code Python du serveur
(`python firmware/test/natif/vecteurs.py`) : un écart d'un seul bit entre l'ESP32 et Django
sur les codes de recharge ou la signature HMAC fait échouer les tests. Les trames écrites dans
`test/natif/trames/` sont rejouées telles quelles contre Django par
`backend/energy/tests_firmware.py`. La CI exécute tout cela (job `firmware`).
