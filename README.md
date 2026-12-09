# Application Web - Compteur Intelligent et Prépayé (Cas de Virunga Energies)

Application web développée dans le cadre de mon Travail de Fin de Cycle (TFC) pour la gestion des compteurs intelligents et prépayés inspirée par Virunga Energies.

Simulation académique indépendante : aucun compteur physique n'est requis, un simulateur logiciel emprunte le même pipeline qu'un compteur ESP32 + GSM.

## 📚 Documentation

Installation, exploitation (hébergement, HTTPS, journaux, supervision, sauvegarde,
mise à jour, retour à une version stable), guide utilisateur, remise des accès,
documentation technique et tests : **[docs/](docs/README.md)**. Historique des versions :
[CHANGELOG.md](CHANGELOG.md).

## 🚀 Technologies utilisées
* **Backend :** Django 5.2 / Django REST Framework / Django Channels (Python 3.11 à 3.14)
* **Frontend :** TypeScript / React 19 / Vite / Tailwind
* **Base de données :** PostgreSQL en production (`DATABASE_URL`), SQLite en développement local

## Fonctionnement

```
Compteur (ou simulateur)                 Backend Django                    Navigateur
  télémétrie signée HMAC  ── POST ──▶  /api/iot/telemetry
  toutes les 5 s          ◀── réponse   crédit des recharges (credit_kwh)
                                        ordre de relais (relay_command)
                                        /api/dashboard/  ◀── JWT ──────  tableau de bord abonné
                                        /ws/telemetry/   ── WebSocket ─▶ rafraîchissement temps réel
```

* Le compteur rapporte son solde local. Les recharges appliquées côté serveur lui sont proposées dans chaque réponse de télémétrie (`credits`, avec leur identifiant) jusqu'à ce qu'il les accuse dans une télémétrie suivante (`credit_acks`) : une réponse perdue ne fait perdre aucun crédit, et l'identifiant empêche de l'appliquer deux fois.
* **Coupure réseau (store & forward)** : le compteur écrit chaque mesure en mémoire non volatile *avant* de l'envoyer (file sur fichier, équivalent de la flash ; état local — solde, relais, crédits intégrés — équivalent de l'EEPROM). Hors réseau, il continue de mesurer et de couper le relais à 0 kWh. Au retour du réseau, les mesures partent par lots de 200 sur `POST /api/iot/telemetry/batch` (signé comme la télémétrie, mesures jusqu'à 7 jours), dans l'ordre et avec leur **horodatage d'origine** (`applied_at` = heure du compteur ; `synced_at` = heure de réception). Une mesure déjà reçue est signalée `duplicate` sans doublon ; seul le relevé le plus récent met à jour l'état courant. En cas d'échec (réseau, 5xx, 401/404), rien n'est effacé et l'essai suivant attend de plus en plus longtemps (backoff exponentiel plafonné à 5 min). Capacité par défaut : 24 h de mesures à 5 s.
* Le relais suit le solde (coupure à 0 kWh) puis la dernière commande de l'abonné : un isolement demandé reste en vigueur jusqu'à ce que l'abonné demande le rétablissement.
* Un paiement en ligne n'est crédité qu'après confirmation serveur à serveur du prestataire (statut, référence, montant et devise).
* Alertes dégressives : quand le crédit descend à 15 %, puis 10 %, 5 %, 3 % et 1 % du dernier plein (solde le plus haut depuis la dernière recharge), une alerte `CREDIT_SEUIL_<n>` est créée — une seule par seuil et par cycle de recharge — et envoyée à l'abonné par e-mail, SMS et WhatsApp sur les canaux configurés.

## Démarrage

### Backend

```bash
cd backend
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt  # Linux/macOS : .venv/bin/pip ; daphne pour runserver
copy .env.example .env                              # puis renseigner les secrets
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py runserver            # API + WebSocket sur http://127.0.0.1:8000
```

Dans un second terminal, le compteur de démonstration :

```bash
.venv\Scripts\python manage.py simulate_meter --meter VSF-DEMO-ALF-001
```

Démonstration d'une coupure réseau : `--outage-start 30 --outage-duration 120` (le réseau tombe 30 s après le démarrage pendant 2 min ; les mesures sont gardées dans `backend/var/meters/` puis renvoyées en lot). Arrêter le simulateur pendant la coupure puis le relancer montre que les mesures et le solde local survivent au redémarrage.

Compte de démonstration (créé par les migrations) : prénom `Ndabereye`, nom `ALFAJIRI`, code compteur `16985283225789916672`.

Compte administrateur (supervision et émission de tokens revendeur, page `/admin`) :

```bash
.venv\Scripts\python manage.py createsuperuser
```

### Frontend

```bash
pnpm install
pnpm build        # produit dist/public, servi ensuite par Django sur /
```

### Variables d'environnement (`backend/.env`)

| Variable | Rôle |
| --- | --- |
| `DJANGO_SECRET_KEY` | Signe les JWT. **Obligatoire en production** : sans elle une clé aléatoire est tirée à chaque démarrage (sessions perdues). |
| `VIRUNGA_IOT_HMAC_SECRET` | Secret partagé compteur ↔ backend. Sans lui, toute télémétrie est rejetée (401). |
| `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS` | `true` en développement ; liste d'hôtes séparés par des virgules. |
| `PAWAPAY_API_TOKEN` | Mobile money (ancien nom `PAWAPAY_SANDBOX_TOKEN` accepté). Sans jeton : initiation refusée (503), aucun crédit possible. |
| `PAWAPAY_ENV` | `sandbox` (tests, par défaut) ou `production` (vrais paiements, `api.pawapay.io`). |
| `FLUTTERWAVE_SECRET_KEY`, `FLW_SECRET_HASH` | Carte bancaire : initiation + vérification, et signature du webhook. |
| `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` | Alertes par e-mail (Gmail SMTP, mot de passe d'application). |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_SMS_FROM` | Alertes par SMS (Twilio). |
| `TWILIO_WHATSAPP_FROM` ou `WHATSAPP_CLOUD_TOKEN` + `WHATSAPP_PHONE_NUMBER_ID` | Alertes WhatsApp (Twilio, ou Meta Cloud API prioritaire). |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_BOT_USERNAME` | Alertes Telegram **gratuites** (bot créé avec @BotFather) ; l'abonné relie sa discussion par « Relier Telegram », `manage.py telegram_bot` enregistre la liaison. |
| `WHATSAPP_TEMPLATE_NAME` / `TWILIO_WHATSAPP_CONTENT_SID` | Modèle WhatsApp approuvé (une variable `{{1}}`), obligatoire pour une alerte à l'initiative de l'entreprise. |
| `WHATSAPP_VERIFY_TOKEN`, `WHATSAPP_APP_SECRET` | Accusés « livré / lu » Meta sur `/api/webhooks/whatsapp/` (signature `X-Hub-Signature-256` ; sans secret, tout POST est refusé). |
| `TWILIO_STATUS_CALLBACK_URL` | URL publique `https://…/api/webhooks/twilio/status/` : accusés Twilio (SMS + WhatsApp), signés `X-Twilio-Signature`. |
| `DEEPSEEK_API_KEY` | Assistant IA en ligne (DeepSeek). Sans clé, ou sans Internet : l'assistant répond quand même depuis ses fiches et les données du compteur, avec un message « Mode secours » si l'appel échoue. |
| `DEEPSEEK_BASE_URL`, `DEEPSEEK_MODEL`, `DEEPSEEK_TIMEOUT` | Facultatifs : adresse de l'API (défaut `https://api.deepseek.com`), modèle, délai en secondes. |
| `DEEPSEEK_PRICE_INPUT_USD_PER_M`, `DEEPSEEK_PRICE_OUTPUT_USD_PER_M` | Prix par million de jetons (défaut 0,28 / 0,42 US$) : coût estimé du mois affiché dans `/admin`. |
| `ASSISTANT_DAILY_LIMIT` | Questions par personne et par jour (défaut 100 ; au-delà : 429). |
| `VSE_SUPPORT_CONTACT` | Contact du support cité par l'assistant quand il ne sait pas (sinon « l'agence Virunga Smart Energy »). |
| `DATABASE_URL` | `postgres://…` pour PostgreSQL (ajouter `psycopg2-binary`). |

## Tests

```bash
cd backend
.venv\Scripts\python run_tests.py                # tout : backend + interface
.venv\Scripts\python run_tests.py appareils      # unitaires, api, integration, appareils, securite, hebergement, frontend
.venv\Scripts\python run_tests.py --coverage     # avec la couverture du backend
```

Détail des catégories : [docs/TESTS.md](docs/TESTS.md).

## Limites connues

* Paiements : mobile money PawaPay (Airtel, Orange, Vodacom M-Pesa) vérifié de bout en bout en sandbox le 4 décembre 2026 ; carte bancaire par Flutterwave (PawaPay ne gère pas les cartes), à vérifier avec une clé de test valide.
* Notifications : les envois Gmail, Twilio et Meta sont écrits d'après leur documentation et testés avec des réponses simulées ; aucun message réel n'a été envoyé faute d'identifiants. Le bouton « Envoyer un message d'essai » du tableau de bord rapporte le résultat réel de chaque canal.
* Le journal des envois est en base (`NotificationLog`, consultable dans `/api/admin/notifications/` et `/gestion/`).
* Un firmware de compteur réel doit mémoriser les identifiants de crédit déjà appliqués et les accuser (`credit_acks`), comme le fait le simulateur ; aucun compteur physique n'a été testé.
* La session administrateur dure 8 h, sans renouvellement automatique.
* Temps réel : Redis (`REDIS_URL`) en production ; sans Redis, un seul processus serveur.

L'état détaillé des fonctionnalités est décrit dans `IMPLEMENTATION_STATUS.md`.


## Performance

* **Séries de consommation agrégées par la base** (`consumption.hourly_readings`) : au plus 2 relevés
  par heure (premier et dernier, l'énergie étant cumulée) au lieu de toutes les mesures. 30 jours
  de mesures toutes les 5 s (≈ 500 000 lignes) deviennent ≈ 1 440 lignes, avec un résultat
  identique (test `tests_performance`). Les budgets, programmes d'énergie et conseils utilisent
  des agrégats SQL (`MIN`/`MAX`/`COUNT`) plutôt que des listes en mémoire.
* **Nombre de requêtes constant** : le tableau de bord fait le même nombre de requêtes SQL quel
  que soit le volume de télémétrie (test dédié) ; index composites (compteur, date) en place.
* **Pagination** des listes qui grandissent sans limite : `?page=` et `?page_size=` (200 au plus)
  sur les ventes du revendeur, le journal des envois, les avis et les revendeurs (bloc
  `pagination` dans la réponse) ; actualités au format DRF `{count, next, previous, results}`.
* **Tâches longues hors de la réponse** : envois e-mail / SMS / WhatsApp dans un réservoir borné
  de fils (`VIRUNGA_BACKGROUND_WORKERS`, 4 par défaut) ; balayage des alertes, sauvegardes et purge
  des sessions en commandes planifiées (`alert_sweep`, `backup_db`, `purge_sessions`).
* Mesures sur la base de démonstration (≈ 42 000 relevés, SQLite) : tableau de bord 808 → ≈ 100 ms,
  consommation 30 jours 544 → ≈ 70 ms, autres routes < 10 ms.

## Communication des compteurs (IoT)

* **Fiable** : HTTPS + signature HMAC-SHA256 des octets exacts, `message_id` unique (un
  rejeu est refusé, 409), une mesure arrivée en retard est gardée sans écraser l'état courant.
* **Identification** : `manage.py provision_meter_key --meter <id>` donne à un compteur sa
  propre clé (à programmer dans son firmware) ; la clé commune est alors refusée pour lui.
* **Coupure GSM** : mesures écrites en mémoire non volatile avant l'envoi, renvoyées par lots
  (≤ 200) au retour du réseau, reprise à intervalles croissants ; crédits renvoyés tant que
  le compteur ne les a pas accusés (`credit_acks`).
* **Commandes de relais** (`energy/relay_commands.py`) :
  - **identifiant unique** (UUID) transmis au compteur (`command_id`) et rappelé dans ses accusés ;
  - **idempotence** : l'en-tête `Idempotency-Key` d'une demande de l'abonné rend la commande déjà
    créée (réessai, double clic : 200 au lieu de 202) ; l'ordre envoyé au compteur est un état
    absolu (ON / OFF), donc l'exécuter deux fois ne change rien ;
  - **statuts** : en attente (`PENDING`) → envoyée (`SENT`) → reçue (`RECEIVED`, accusé
    `command_received`) → exécutée (`APPLIED`, accusé `command_acks` ou relais constaté) ;
    échouée (`FAILED` : 3 envois et 5 min sans effet) ; expirée (`EXPIRED` : non exécutée en
    24 h, n'est plus envoyée) ; remplacée (`SUPERSEDED`) ; alertes `COMMANDE_NON_EXECUTEE` /
    `COMMANDE_EXPIREE` ;
  - **historique** : chaque opération est datée dans `RelayCommandEvent` (jamais modifiée),
    lisible par l'abonné (`GET /api/relay/commands/`, tableau de bord) et dans `/gestion/`.
* **Synchronisation** : chaque réponse donne l'heure du serveur (`server_time`) ; une horloge
  dérivée est recalée et les mesures en attente ré-horodatées au lieu d'être perdues.
* **Hors ligne** : sans télémétrie depuis 2 min (`VIRUNGA_HEARTBEAT_TIMEOUT_SECONDS`), le
  compteur passe HORS LIGNE avec une alerte, même sans aucun trafic (`alert_sweep`) ; son
  retour ferme l'alerte et indique la durée de la coupure.

## Base de données

* **Moteurs** : SQLite en développement (mode WAL, clés étrangères actives, transactions
  `IMMEDIATE` pour sérialiser les écritures), PostgreSQL 16 en production.
* **Intégrité garantie par la base elle-même** (même depuis DB Browser ou un script SQL) :
  contraintes `CHECK` sur les états (relais, statuts, sévérités…), les bornes (solde ≥ 0,
  signal 0–100, pourcentages, plages horaires) et les règles croisées (recharge appliquée ⇒
  date, avis publié ⇒ date, deux numéros WhatsApp distincts) ; `UNIQUE` contre les doublons
  (message de télémétrie rejoué, référence de paiement, téléphone revendeur, propriétaire de
  compteur, une seule commande de relais en cours par compteur, identifiant de commande, clé
  d'idempotence par compteur).
* **Relations** : l'historique financier (recharges, tokens, ventes) est protégé (`PROTECT`) :
  un compteur ou un secteur qui en possède ne peut pas être supprimé ; les mesures suivent
  leur compteur (`CASCADE`) ; le journal des notifications reste après suppression (`SET_NULL`).
* **Index** sur les recherches fréquentes : dernière mesure d'un compteur, alertes par type,
  commande de relais en attente, ventes d'un revendeur, sessions expirées, compteurs muets.
* **Migrations contrôlées** : `makemigrations --check` en CI, aller-retour `migrate energy zero`
  vérifié ; ne jamais modifier une migration déjà appliquée, en créer une nouvelle.
* **Back-office** : `ADMIN_URL_PATH` (défaut `/gestion/`, adresse tapée à la main, jamais
  liée ; comptes `is_staff`, `createsuperuser`) : référentiels
  modifiables (secteurs, compteurs, abonnés, plafonds, programmes, actualités) ; historiques
  en lecture seule ; le solde d'un compteur ne se modifie jamais à la main. `/admin` reste
  l'espace administrateur de l'application React.

### Sauvegardes

```bash
.venv\Scripts\python manage.py backup_db            # base + pièces jointes, vérifiée, 14 conservées
.venv\Scripts\python manage.py backup_db --list     # sauvegardes et contrôle d'intégrité
.venv\Scripts\python manage.py restore_db --from var\backups\vse-AAAAMMJJ-HHMMSS            # contrôle seulement
.venv\Scripts\python manage.py restore_db --from var\backups\vse-AAAAMMJJ-HHMMSS --confirm  # restaure
.venv\Scripts\python manage.py purge_sessions [--dry-run]   # sessions de connexion expirées
```

Chaque sauvegarde (`backend/var/backups/vse-…`, ou `BACKUP_DIR`) contient la base (copie
SQLite cohérente prise à chaud, ou `pg_dump` en production), les pièces jointes et un
`manifest.json` (empreintes SHA-256, nombre de lignes par table, dernière migration). Une
sauvegarde altérée est refusée. `restore_db --confirm` sauvegarde d'abord l'état actuel ;
arrêter le serveur et le simulateur pendant la restauration.

* **Développement (Windows)** : Planificateur de tâches, tâche quotidienne :
  `schtasks /Create /SC DAILY /ST 02:00 /TN "VSE sauvegarde" /TR "C:\chemin\backend\.venv\Scripts\python.exe C:\chemin\backend\manage.py backup_db"`
* **Production** : le service `backup` de docker-compose sauvegarde chaque jour (volume
  `backups`) et purge les sessions expirées. Copier ce volume hors du serveur.

## Sécurité

* **Authentification** : JWT signé (HS256, 8 h) dont le rôle (`domain_role`) n'ouvre que
  son espace ; refresh token à usage unique, révocable, stocké seulement dans un cookie
  `HttpOnly` + `SameSite=Lax` (+ `Secure` en HTTPS). Codes secrets hachés (PBKDF2),
  verrouillage 15 min après 5 erreurs (abonnés, revendeurs ET administrateurs, y compris
  la connexion du back-office `/gestion/`), limites de débit par IP sur chaque connexion.
  Mots de passe administrateur : 12 caractères minimum, non courants.
* **Autorisations** : `IsSubscriber`, `IsReseller`, `IsAdministrator` sur chaque route ;
  par défaut toute route exige une authentification. Routes publiques : connexion,
  inscription, santé, actualités publiées, et les webhooks / la télémétrie, qui exigent
  une signature HMAC vérifiée en temps constant.
* **Injection SQL** : uniquement l'ORM Django (requêtes paramétrées) ; aucune requête
  construite avec une donnée saisie.
* **XSS** : React échappe tout texte ; politique CSP stricte (`script-src 'self'`, aucun
  script en ligne ni étranger), URL d'actualités limitées à http(s), pièces jointes
  contrôlées par leur signature binaire et servies avec `nosniff` + CSP `sandbox`.
* **CSRF** : l'API n'accepte que des jetons `Authorization: Bearer` (jamais envoyés
  automatiquement par le navigateur) ; les cookies de reconnexion sont `SameSite=Lax` ;
  le back-office `/gestion/` utilise le jeton CSRF de Django. WebSocket : origine vérifiée.
* **HTTPS obligatoire en production** : `DJANGO_HTTPS=true` (redirection, HSTS 1 an,
  cookies `Secure`) ; `manage.py check --deploy` échoue sans lui.
* **Secrets** : aucun dans le code ni dans Git (`backend/.env` est ignoré) ; le serveur
  refuse de démarrer en production sans `DJANGO_SECRET_KEY`. La clé des tokens de recharge
  n'est jamais la clé IoT copiée dans les compteurs.

## Mise en production

Procédure complète : [docs/INSTALLATION.md](docs/INSTALLATION.md) ; exploitation
courante : [docs/EXPLOITATION.md](docs/EXPLOITATION.md).

1. `.env` à la racine (modèle `.env.production.example`) : `POSTGRES_PASSWORD`,
   `VSE_DOMAIN` (domaine dont le DNS pointe vers le serveur), `VSE_ACME_EMAIL`,
   `VSE_VERSION`. Copier `backend/.env.example` en `backend/.env` et remplir la section
   PRODUCTION (`DJANGO_SECRET_KEY`, clés PawaPay / Flutterwave / Twilio / WhatsApp / Gmail).
2. `docker compose up -d --build` : HTTPS par Caddy (certificat Let's Encrypt obtenu et
   renouvelé automatiquement), application, PostgreSQL 16, Redis 7, balayage des alertes
   toutes les 5 minutes, sauvegarde quotidienne vérifiée. Le port applicatif n'est pas
   publié ; les journaux Docker sont bornés.
3. **Supprimer les comptes de démonstration** (leurs codes secrets sont publics) :
   `docker compose exec app python manage.py purge_demo --confirm`.
4. Créer l'administrateur : `docker compose exec app python manage.py createsuperuser`.
5. Vérifier : `docker compose exec app python manage.py check --deploy` (aucune erreur) et
   `GET /api/health/` → `{"status": "ok", "database": "ok", "realtime": "ok", …}`.
