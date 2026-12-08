# Firmware du compteur (ESP32, Arduino)

Programme du boîtier physique : ESP32 + SIM800L (GSM) + PZEM-004T v3 + écran LCD 16x2 I2C + clavier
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
| `wokwi/` | Montage simulé (Wokwi) : schéma, puce PZEM-004T simulée avec 3 appareils, projet wokwi.com |
| `test/natif/` | Tests du cœur sur PC, vecteurs tirés du code Python du serveur |

## Câblage

| Organe | Broches ESP32 |
|---|---|
| SIM800L (GSM) | RX **16** ← TX du modem, TX **17** → RX du modem |
| PZEM-004T v3 | RX **35** ← TX du PZEM, TX **23** → RX du PZEM |
| LCD 16x2 I2C (0x27) | SDA **21**, SCL **22** |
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
- **PZEM-004T** : alimenté en **3,3 V par l'ESP32** (broches 5V/VCC du module TTL → 3V3, GND →
  GND) : ses signaux sont alors en 3,3 V et se branchent **directement**, sans diviseur. (Alimenté
  en 5 V, sa ligne TX vers la broche 35 demanderait un diviseur 5 V → 3,3 V.)
- **Relais** : module réglé sur **High** (cavalier H) : `RELAY_ACTIVE_LEVEL HIGH` dans `config.h`
  (réglé sur Low : mettre `LOW`). Le relais reste ouvert tant que l'état du compteur n'est pas relu.
- **LCD 16x2** : adaptateur I2C PCF8574 à l'adresse **0x27** (`LCD_I2C_ADDRESS` ; certains modules
  sont en 0x3F). Régler le contraste au potentiomètre bleu de l'adaptateur.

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
| `A` | Détails : identifiant du compteur, index (kWh) |
| `B` | Réseau : état, signal, mesures en attente, heure UTC |

Écran 16x2 (accueil) :

```
Solde   0.200kWh        <- solde local, au wattheure près
2250W 220.4V ok         <- puissance, tension, réseau (ok / --)
```

La 2e ligne devient `2250W credit 12%` sous 15 % du crédit, `COUPE: rechargez` quand le solde
est épuisé, `COUPE (demande)` après une coupure demandée par l'abonné, `! CAPOT OUVERT !` si le
boîtier est ouvert. À chaque seuil (15, 10, 5, 3, 1 %), un message `Credit a 10%` / `Rechargez
vite` s'affiche avec 3 bips, comme les alertes de l'application.

Le code est vérifié **par le compteur seul** (pas de réseau nécessaire), crédité une seule fois,
puis signalé au serveur à la prochaine connexion. 5 codes faux bloquent le clavier 15 minutes.
LED verte : courant fourni ; rouge fixe : coupé ; rouge clignotante : crédit faible ou capot
ouvert.

## Démonstration Wokwi (alertes et coupure)

Le montage `wokwi/diagram.json` reprend **les mêmes broches** que le compteur réel (écran 16x2,
clavier, buzzer, relais, LED, capot). Différences de la cible Wokwi : Wi-Fi `Wokwi-GUEST` au lieu
du GSM, et une **puce PZEM-004T simulée** (`wokwi/pzem-004t.chip.c`) au lieu du vrai module.

Cette puce parle le même protocole Modbus que le vrai PZEM (le firmware ne fait pas la
différence) et mesure les appareils de la maison simulée, **seulement quand le relais donne le
courant** :

| Appareil | Puissance | Commande |
|---|---|---|
| Ampoule (LED jaune) | 100 W | interrupteur à glissière |
| Télévision (LED bleue) | 150 W | interrupteur à glissière |
| Fer à repasser (LED orange) | 2 000 W | interrupteur à glissière |
| Charge supplémentaire | 0 à 20 A (jusqu'à ≈ 4,4 kW) | curseur de la puce PZEM (cliquer sur la puce) |

Le temps n'est **pas accéléré** : mesures réelles (220 V, P = U·I, horodatage exact), acceptées
par le serveur. La consommation rapide vient des grosses charges. Déroulé chronométré et étapes
devant le jury : [wokwi/DEMO_JURY.md](wokwi/DEMO_JURY.md).

Projet sur **wokwi.com** (navigateur) :

1. Configuration du compteur, vers l'adresse publique de l'application (tunnel) :

   ```bash
   cd backend
   .venv\Scripts\python manage.py firmware_config --meter VSF-DEMO-ALF-001 --server https://<adresse>.trycloudflare.com
   cd ..
   python firmware/wokwi/preparer_web.py
   ```

2. Sur wokwi.com, nouveau projet **ESP32 (Arduino)**, puis importer **tous** les fichiers de
   `firmware/wokwi/web/` (menu des fichiers → « Upload file(s)… »), en remplaçant `sketch.ino` et
   `diagram.json`. Démarrer la simulation (▶). `partitions.csv` donne à LittleFS sa partition
   « spiffs » (absente de la table par défaut de Wokwi) ; sans elle, ou si la flash fait défaut,
   le compteur garde ses mesures et son état en RAM (500 mesures) et continue d'envoyer.

`web/` contient les **clés** du compteur (`config_compteur.h`) : dossier exclu du dépôt ; garder
le projet Wokwi privé (ou supprimer `config_compteur.h` du projet après la démonstration). Une
nouvelle adresse de tunnel demande de relancer ces deux commandes.

TLS dans Wokwi : le processeur émulé rend les calculs sur courbes elliptiques très lents, et
Cloudflare fermait la connexion pendant la négociation (« SSL - The connection indicated an
EOF »). La cible Wokwi utilise donc son propre client TLS 1.2 (`vse_tls_wokwi.cpp`, mbedTLS) qui
propose d'abord les suites à **échange de clés RSA** : seulement des opérations RSA à clé
publique côté ESP32. Le certificat reste vérifié (GTS Root R1) et le nom du serveur est envoyé
(SNI). Essayé sur PC avec mbedTLS 3.6 contre le tunnel : négociation en ≈ 2 s. La console
affiche la durée de chaque négociation (`[TLS] …`). Le vrai compteur garde SSLClient et les
suites par défaut (ECDHE : confidentialité persistante).

HTTP simple : `firmware_config --server http://…` donne `VSE_USE_TLS 0` (port 80). Un tunnel
`*.trycloudflare.com` redirige toujours HTTP vers HTTPS (301).

**Tunnel ngrok (adresse fixe gratuite), configuration retenue pour la démonstration.** ngrok
gratuit coupe toute négociation TLS dont le client met plus de 2 s à répondre après le
ServerHello (mesuré le 8 déc. 2026 : 0 s de pause → accepté, 2 s et plus → coupé, quelles que
soient les suites). L'ESP32 émulé en met toujours davantage : la cible Wokwi passe donc par un
point d'entrée **http://** du même tunnel, le navigateur gardant **https://**. Les deux sont
ouverts par une seule commande (`deploy/ngrok-demo.yml`, sans jeton) :

```bash
ngrok start --all --config "%LOCALAPPDATA%\ngrok\ngrok.yml" --config deploy\ngrok-demo.yml
cd backend
.venv\Scripts\python manage.py firmware_config --meter VSF-DEMO-ALF-001 --server http://<adresse>.ngrok-free.dev
```

Sans TLS, les mesures restent signées (HMAC) et protégées contre le rejeu, mais ni leur
confidentialité ni les réponses du serveur ne sont protégées : démonstration seulement, le vrai
compteur (GSM) parle en TLS. En HTTP, la résolution DNS passe aussi par `getaddrinfo()` (jamais
`hostByName`, qui fait planter l'ESP32 sous ESP-IDF 5).

Dans **VS Code** (extension Wokwi Simulator) : `pio run -e wokwi`, puis « Wokwi: Start
Simulator » sur `wokwi/wokwi.toml`. La puce doit alors être compilée en WebAssembly
(`pzem-004t.chip.wasm`) avec l'en-tête officiel `wokwi-api.h` de Wokwi ; wokwi.com, lui, la
compile tout seul.

## Tests

```bash
pip install platformio ziglang      # ziglang : compilateur C++ si g++ est absent (Windows)
cd firmware
pio pkg install                     # bibliothèques (ArduinoJson pour les tests natifs)
python test/natif/lancer.py         # 187 vérifications sur PC (cœur, protocole, puce PZEM Wokwi)
pio run -e compteur -e wokwi        # compilation des deux cibles
```

Les vecteurs (`test/natif/vecteurs.h`) sont produits par le code Python du serveur
(`python firmware/test/natif/vecteurs.py`) : un écart d'un seul bit entre l'ESP32 et Django
sur les codes de recharge ou la signature HMAC fait échouer les tests. Les trames écrites dans
`test/natif/trames/` sont rejouées telles quelles contre Django par
`backend/energy/tests_firmware.py`. La CI exécute tout cela (job `firmware`).
