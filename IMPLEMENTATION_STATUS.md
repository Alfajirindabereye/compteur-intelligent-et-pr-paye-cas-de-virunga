# Virunga Smart Energy — État d'implémentation

## Résumé

Plateforme web de monitoring et de gestion de la consommation électrique pour
abonnés prépayés (simulation académique inspirée de Virunga Energies). Backend
Django / DRF / Django Channels, frontend React / TypeScript / Vite / Tailwind,
communication compteur → backend par HTTPS POST signé (HMAC-SHA256) toutes les
5 secondes, sans broker MQTT. Base SQLite en développement, PostgreSQL prévu
après la phase Business (via `DATABASE_URL`).

Ce document décrit l'état RÉEL, vérifié par exécution (tests et essai de bout
en bout le 24/08/2026). Toute donnée simulée est identifiable : le simulateur
marque les compteurs `is_demo=True` et l'interface affiche le mode DEMO.

## Fonctionnalités présentes et vérifiées

- Ingestion télémétrie conforme au contrat du prompt : `message_id` (UUID),
  `meter_id`, `device_timestamp`, `voltage`, `current`, `power`,
  `energy_consumed`, `balance_kwh`, `relay_status` (booléen), `signal_strength`,
  `device_status`, `firmware_version`. Validation stricte : types, bornes
  physiques (300 V / 100 A / 30 kW), cohérence puissance-tension-courant,
  cohérence temporelle (±10 min), unicité persistée du `message_id` (409).
- Signature HMAC-SHA256 vérifiée sur le payload brut reçu (`X-Virunga-Signature`).
- Simulateur logiciel (`manage.py simulate_meter`) : envoie une télémétrie
  signée via le pipeline réel toutes les 5 s, crée/active un compteur
  `is_demo=True`, pré-remplit un historique de démonstration de 24 h
  (points horaires, profil de charge réaliste) pour le graphique, décrémente
  le solde, coupe le relais à solde nul. Vérifié : HTTP 202 accepté à chaque
  envoi. Correctif appliqué : conversion W→kWh (÷1000) dans la consommation
  temps réel (le bug gonflait la consommation de 1000×).
- Temps réel : WebSocket Django Channels `/ws/telemetry/` (annonce
  `mqtt:false`), rafraîchissement périodique 5 s du dashboard.
- Authentification JWT : paire access (8 h) + refresh (7 j, rotation avec
  `jti`), endpoint `/api/auth/token/refresh/`, RBAC vérifié côté serveur
  (`is_staff` pour l'admin, `domain_role` dans le JWT).
- Scénario B de recharge (revendeur / saisie manuelle) : émission de token
  signé HMAC-SHA256 lié au `meter_id` + numéro de séquence
  (`/api/recharges/manual/issue/`, admin), application avec anti-rejeu
  persistant (`/api/recharges/manual/apply/`), réconciliation
  `source=SAISIE_MANUELLE` avec `applied_at` et `synced_at` distincts.
  Vérifié : issue 201, apply 202 (+10 kWh), rejeu 409, RBAC 403.
- Scénario A de recharge (en ligne) : initiation PawaPay sandbox (CDF,
  providers RDC documentés) et checkout Flutterwave (USD), recharge PENDING
  traçable par référence ; webhook Flutterwave signé (`flutterwave-signature`),
  idempotent (`PaymentEvent`, clé `flutterwave:<eventId>`), complétion
  automatique de la recharge au statut `successful`. Vérifié de bout en bout
  avec un hash local : APPLIED +10 kWh, rejeu sans double crédit, 401 sur
  signature invalide. Sans clés sandbox fournies, l'initiation renvoie 503
  explicite — aucun succès n'est simulé.
- Reçu PDF réel après chaque recharge (`/api/receipts/<id>/`), généré sans
  dépendance externe, réservé au propriétaire de la recharge ou à l'admin.
  Vérifié : PDF 1.4 valide (entête, objets, xref, `%%EOF`).
- Coupure / rétablissement automatique du relais selon le solde : à chaque
  télémétrie, `balance_kwh <= 0` → relais OFF (commande renvoyée au compteur),
  solde positif → relais ON. Vérifié en réel (solde 0 → `relay_command` OFF,
  relais OFF dans le dashboard).
- Détection d'anomalies : surtension (>253 V), sous-tension (<207 V),
  surconsommation (>5 kW), solde bas (<5 kWh), solde épuisé, dépassement
  d'approche de budget, perte de communication (heartbeat > 2 min). Alerte
  dédupliquée par type ouvert (15 min). Vérifié : surtension 265 V → alerte
  CRITICAL visible dans le dashboard.
- Dashboard abonné (mode DEMO explicite pour les compteurs simulés, sinon
  PERSISTED) : tension/courant/puissance/énergie, solde kWh/CDF/USD,
  estimation de durée restante, consommation horaire 24 h annotée des
  recharges, recharges récentes avec source, alertes ouvertes, commande relais.
- Administration lecture seule : `/api/admin/overview/` avec uniquement des
  métriques réelles (compteurs, en ligne, solde bas, par secteur, alertes
  ouvertes) — aucune valeur fabriquée (le `or 32` d'origine a été supprimé).
- Agent IA contextuel : répond uniquement à partir des données réelles du
  compteur associé (solde, durée, consommation, recharges, alertes, relais) ;
  refuse explicitement toute question hors de son périmètre de données.
- Actualités locales : modèle, endpoints, publication contrôlée par l'admin,
  lecture publique des articles publiés uniquement.
- Commandes relais : mise en PENDING, acquittement à la télémétrie suivante
  correspondante, supersession des commandes obsolètes.

## Tests

`DJANGO_TESTING=true python manage.py test energy` : 30 tests, tous verts.
Couverture : contrat de télémétrie (acceptation/rejets), signature HMAC,
unicité message_id, relais auto (coupure + rétablissement), scénario B complet
avec anti-rejeu et token falsifié, webhook Flutterwave (signature,
idempotence, complétion), initiation sans clé (503), reçu PDF réel + contrôle
d'appartenance, agent IA, RBAC admin/abonné, actualités, WebSocket,
statistiques admin sans fabrication.

## Limites non masquées (documentées, conformément au prompt)

- Paiements en ligne : les intégrations PawaPay et Flutterwave sont
  implémentées selon leur documentation officielle (endpoints sandbox,
  signatures, providers RDC), mais AUCUNE clé sandbox / compte marchand n'a
  été fourni. L'initiation renvoie 503 explicite ; le webhook est testable
  avec `FLW_SECRET_HASH`. Aucun paiement n'est simulé comme réussi.
- Agent IA : moteur de règles contextuel sur données réelles (pas de LLM
  externe). Il ne répond jamais avec une donnée hors de la base.
- Temps réel : canal en mémoire (`InMemoryChannelLayer`) ; pour plusieurs
  workers, utiliser `channels-redis` (déjà dans requirements).
- Base de données : SQLite en développement (comme imposé) ; PostgreSQL en
  production via `DATABASE_URL` (docker-compose). **Vérifié sur PostgreSQL 18.4**
  (5 déc. 2026, instance d'essai sur le poste) : 298/298 tests backend
  (`DJANGO_TEST_DATABASE_URL`), migrations 0001–0025 sur base vide, `backup_db` par
  `pg_dump`, perte simulée puis `restore_db --confirm`. Un bug propre à PostgreSQL a été
  trouvé et corrigé (publication des avis de coupure). Reste à confirmer : la version
  **16** de l'image Docker (`postgres:16-alpine`, client `pg_dump` 16), non essayée ici.
- Frontend : le code React appelle exclusivement l'API Django (fichier
  `client/src/lib/djangoEnergy.ts`) ; le build de production (`dist/public`)
  a été produit (`pnpm build`, 1759 modules) et vérifié servi par Django :
  `/` renvoie le `index.html` (titre « Virunga Énergie — Compteur
  intelligent »), les assets JS/CSS répondent en 200, les tests frontend
  Vitest passent (15/15).
- Matériel : aucun compteur physique (ESP32/GSM) n'a été testé ; le
  simulateur reproduit le pipeline réel. Les commandes relais sont fournies
  au compteur dans la réponse de télémétrie (`relay_command`).

## Démarrage

```
cd backend
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt
export VIRUNGA_IOT_HMAC_SECRET=votre-secret   # obligatoire (signature IoT)
python manage.py migrate
python manage.py runserver                    # API + WebSocket (uvicorn en prod)
python manage.py simulate_meter --meter VSF-DEMO-ALF-001   # données DEMO
```

Compte de démonstration (seed de migration) : prénom `Ndabereye`, nom
`ALFAJIRI`, code compteur `16985283225789916672` → compteur
`VSF-DEMO-ALF-001` (is_demo).


## Sécurité des accès — lot C (09/12/2026, vérifié par exécution)

- Accès sans code retirés : codes de démonstration des migrations 0010/0014 (`creer_demo` les
  donne), aperçu `?ui=dashboard`, ancien client OAuth / tRPC (jeton recopié dans sessionStorage).
- Jetons d'accès en mémoire ; « Se souvenir de moi » décoché par défaut ; message neutre ;
  blocage des noms inconnus ; session neuve à la connexion ; déconnexion réelle.
- « Code oublié » (e-mail / Telegram, lien unique 30 min) ; « Espace personnel » en pied de page,
  redirection décidée par le serveur, `/admin` protégée.
- Tests : backend 405/405 (dont 36 dans `tests_securite_acces` : toutes les routes `/api/`
  parcourues en anonyme, IDOR, cookies, blocage, code oublié), interface 104/104, firmware natif OK.
- `check --deploy` (variables de production simulées) : aucun avertissement de sécurité Django ;
  restent E001 (données de démo), E005 (SQLite), W002 (Redis), W004 (paiements de test), propres
  au poste de développement.
- Bundle `dist/public` : aucune valeur de `.env`, aucune adresse du back-office.
- Navigateur (Chrome, 360 et 1280 px) : pages sans débordement ni erreur console ; Airtel Money
  (bac à sable PawaPay) accepté (202). Carte : Flutterwave répondait « 403 Forbidden » ce soir-là
  depuis ce réseau (code `payments.py` inchangé).

## Assistant et IA de l'administration — lot D (09/12/2026, vérifié par exécution)

- Assistant abonné : fiches + outils en lecture seule limités au compteur connecté ; garde-fous
  (injection, autre client, hors sujet, actions proposées en bouton) appliqués avant le modèle ;
  DeepSeek gardé (clé dans `.env` seulement) avec appel d'outils ; mode secours sans réseau.
- Score `manage.py eval_assistant` (45 questions) : **avant 28 / 45 (62 %)** — données 7/11,
  fiches 13/19, hors sujet 4/5, autre client 1/4, injection 2/4, action 1/2 ; **après 45 / 45**
  (moteur local). Limite honnête : les questions ont été écrites en même temps que le moteur ;
  sur 20 tournures nouvelles, 19 reconnues après réglage des mots-clés. Avec le vrai
  DeepSeek (clé du `.env`, 10/12/2026) : **45 / 45** aussi, environ 2 500 jetons par question.
- IA de l'administration en lecture seule : à vérifier (capot, énergie sans crédit, crédit sans
  paiement, pic, hors ligne longtemps), prévision 7 jours, résumé du jour, questions chiffrées
  sur une liste fermée, brouillons jamais envoyés, coût estimé du mois.
- Limite par personne (100 / jour, 429 au-delà), journal `AiUsage` sans donnée personnelle.
- Tests : `tests_assistant` (14), `AdminAI.test.tsx` (2).

## Interface — lot B (09/12/2026, vérifié par exécution)

- Jetons de durée et de courbe, boutons (survol, appui, focus 2 px, onde et reflet unique
  sur le bouton principal), cartes qui se soulèvent, menu souligné, apparition au défilement
  (une fois, 8 px), arrivée des pages (280 ms), diaporama 800 ms / 6 s, zoom ≤ 1,05, pause
  au survol et au clavier, photos WebP + JPG de secours, squelettes, alertes glissées,
  « Paiement en cours… » (`aria-busy`), toast qui se ferme seul. Tout est coupé avec
  `prefers-reduced-motion`. Aucune boucle infinie hors chargement (spinner, squelette).
- Vérifié : 104 tests de l'interface, compilation, Chrome 360 et 1280 px sans débordement
  ni erreur console, paiement mobile money en bac à sable (202).

## Consommation progressive — lot A (09/12/2026, vérifié par exécution)

- Puce PZEM Wokwi : curseur « Profil » (0 Réel, 1 Lent 0,5 kWh/min, 2 Démo 1 kWh/min par
  défaut, 3 Rapide 2 kWh/min) à la place de l'accélération ×600. Facteur = débit × 60 / P (kW),
  plafonné à ×600 ; au plus 0,25 kWh entre deux lectures ; P = 0 : l'index ne bouge pas.
  Puissance, tension et courant restent réels (P ≤ U·I). Test natif : 47 vérifications
  (débit par profil avec 100 W, 2 250 W et curseur à 20 A ; pas de 0,25 kWh en Rapide).
- Serveur : au plus une alerte de crédit par mesure (la plus grave) ; les seuils au-dessus
  sont traités ; à 0 kWh, seule « Solde épuisé » part, tout de suite. Test dédié.
- Application : le solde glisse vers la nouvelle valeur en 600 ms (2 décimales, valeur exacte
  pour les lecteurs d'écran), jauge en 600 ms ; rien d'animé si « moins d'animations ».
- LCD : solde déjà à 3 décimales (`Solde%8.3fkWh`).

## Audit de mise en production (05/12/2026)

Répétition sur une copie de la version 1.3.0, avec PostgreSQL 18 neuf, `DEBUG` désactivé, HTTPS
derrière un mandataire jouant Caddy, et des secrets générés.

**Vérifié par exécution :**
- `migrate`, `purge_demo`, `collectstatic` ; `check --deploy` ne signale que W002 (pas de Redis
  ici) et W005 (pas de clés de paiement).
- Infrastructure (18 contrôles) : en-têtes, CSP, cookies `Secure` et `HttpOnly`, hôte inconnu
  refusé, documentation fermée.
- Exploitant via `/gestion/` : création d'un secteur et d'un compteur ; solde non modifiable ;
  clé propre au compteur.
- Parcours métier complet, 48 vérifications, avec Daphne puis avec uvicorn :
  - inscription, mesures signées, rejeu (409), cohérence P = V·I, horloge ;
  - revendeur en attente, puis approuvé, puis vente, token, anti-rejeu ;
  - crédit livré une seule fois ; coupure et rétablissement idempotents ;
  - isolement des rôles ; jeton falsifié refusé ; verrouillage après 5 codes faux ; déconnexion.
- `alert_sweep` : compteur muet passé hors ligne. `backup_db`, puis perte simulée, puis
  `restore_db` (empreintes vérifiées). `purge_sessions`.
- Charge, 200 compteurs à 5 s :
  - avant correction : 62 % de 503 et une fuite de connexions ;
  - après le pool et 4 processus uvicorn : 1 601 mesures sur 40 s, 0 erreur, p95 2,4 s ;
    20 tableaux de bord en parallèle, médiane 0,75 s.
- Volume : 518 000 mesures pour un compteur (30 jours à 5 s) :
  - tableau de bord 0,29 s ; série 24 h 0,05 s ; 7 jours 0,2 s ; 30 jours 0,86 s ;
  - les longues périodes sont maintenant relues au plus une fois par minute.
- Dépendances : `pip-audit`, aucune faille ; `pnpm audit --prod`, aucune faille dans le code
  livré au navigateur.
- Tests : 324 tests backend, sur SQLite et sur PostgreSQL avec le pool ; 89 tests frontend ;
  `tsc` sans erreur ; OpenAPI sans avertissement.

**Vérifié par lecture du code seulement :**
- ~~Le Dockerfile n'a pas été construit~~ : **vérifié depuis par la CI** (exécution 47537059932, 05/12/2026). L'image a été construite puis démarrée avec PostgreSQL 16 et Redis 7 : migrations, `purge_demo`, `check --deploy`, conteneur « healthy », base et temps réel « ok ». La suite complète est aussi passée sur PostgreSQL 16.
- Les notifications partent dans un pool de fils en mémoire : un envoi en cours est perdu si le
  processus redémarre. Les alertes restent visibles dans le tableau de bord et dans
  `NotificationLog`.

**Impossible à vérifier ici :**
- Redis sous charge, avec plusieurs processus. Le démarrage avec Redis est vérifié par la CI ; le partage du temps réel entre processus ne l'est pas.
- Paiements réels PawaPay et Flutterwave ; envois réels WhatsApp, SMS et e-mail.
- Certificat TLS et domaine réels ; ESP32 et modem GSM réels.

**Reste connu :**
- Les dépendances du serveur Node hérité (express, axios, drizzle, aws-sdk) ont des failles
  connues. Elles ne sont pas dans l'image de production, qui ne copie que `dist/public`.

## Audit backend : API, permissions, validation, erreurs, transactions (03/12/2026, vérifié par exécution)

- **Permissions centralisées** (`energy/permissions.py`) : `IsSubscriber`, `IsReseller`, `IsAdministrator` déclarés sur chaque vue (plus de contrôle `is_staff` écrit à la main dans 15 vues). Le rôle du jeton est imposé : un jeton revendeur ou administrateur n'ouvre pas l'espace abonné, et inversement.
- **Authentification** : un jeton signé pour un compte inconnu est refusé (avant : le compte était créé silencieusement) ; l'authentification par session Django, inutilisée, est retirée ; le jeton administrateur est émis par `accounts.issue_admin_token`.
- **Erreurs uniformes** (`energy/exceptions.py`) : toujours du JSON avec `detail`, transaction annulée, 500 journalisé sans détail interne, 503 si la base est indisponible, 404 JSON pour une route d'API inconnue. Trois réponses qui renvoyaient le texte d'une exception (assistant, Flutterwave, statut PawaPay) ne le font plus.
- **Validation serveur** : serializers pour le budget, les programmes d'énergie (une valeur inconnue de `is_active` désactivait le programme), l'assistant (1 000 caractères), la période de consommation, l'action sur un avis ; montants bornés (paiement 5 000 000 CDF, token 2 000 kWh) ; profil : numéro principal obligatoire, deux numéros distincts, numéros enregistrés au format E.164.
- **Transactions et courses** : inscription abonné sous verrou du compteur (409 au lieu d'une erreur 500), séquence des tokens sous verrou (deux ventes simultanées), limite de 5 programmes, publication d'un avis, profil + copie sur le compteur, suppression d'un programme avec ses alertes ; contrainte d'unicité du téléphone revendeur (migration 0019). Un paiement dont le prestataire n'est pas configuré ne crée plus de recharge « FAILED » fantôme. Le reçu PDF n'existe que pour une recharge appliquée.
- **Logique métier hors des vues** : `payments.py` (prestataires), `ingestion.py` (télémétrie), `consumption.py` (séries).
- **Documentation OpenAPI** (`energy/openapi.py`) : 53 opérations documentées par rubrique avec leurs corps et paramètres ; `spectacular --validate` : 0 erreur, 0 avertissement (avant : 42 vues sans corps documenté).
- Tests : `energy.tests_api` (20 tests) ; backend 177/177, frontend 69/69, `tsc` sans erreur ; vérification en direct (connexion, tableau de bord, refus de rôle, 404 JSON, documentation, renvoi en lot par le simulateur après redémarrage du serveur).

## Priorité 1 — robustesse et sécurité (26/11/2026, vérifié par exécution)

- Connexion abonné = code compteur (20 chiffres) + PIN 4/6 chiffres haché
  (PBKDF2). Nom/prénom ne servent plus à s'authentifier. Verrouillage 15 min
  après 5 PIN faux (HTTP 423), limitation 10 essais/min/IP (429), message
  identique pour un code inconnu et un PIN faux. Compte démo : PIN `1234`
  (migration 0010, stocké haché).
- La connexion ne modifie plus jamais le profil (faille de détournement des
  alertes corrigée). `Subscriber` est la source unique du profil.
- Paiement en ligne validé par le PIN côté serveur (même verrouillage).
- Refresh token : uniquement en cookie HTTP-only, usage unique (rotation),
  révoqué à la déconnexion ; rejeu tardif = révocation de toutes les sessions.
- Télémétrie : HMAC sur les octets bruts reçus + clé optionnelle par compteur
  (`Meter.hmac_secret`). Simulateur adapté ; vérifié en réel (202 toutes les 5 s).
- Bugs corrigés : heures des graphiques décalées de 2 h (UTC → heure de Goma) ;
  reçu `/api/receipts/abc/` en 500 → 404 ; index `Telemetry(meter, applied_at)`.
- Tâches répétées supprimées : garde « aucun compteur » (15 copies → 1),
  émission de session (3 → 1), recopie du profil (3 → 1), calcul horaire du
  dashboard (dupliqué → `hourly_series`), balayage heartbeat (à chaque requête
  → 1 fois / 15 s), WebSocket diffusé à tous les clients (→ groupe du compteur),
  sondage 5 s + WebSocket (→ sondage de secours seulement).
- Frontend : nouvelle connexion (`SubscriberAuthDialog`) et nouveau parcours de
  recharge en 3 étapes (`RechargePanel`), traduits FR/EN/SW.
- Tests : backend 115/115 (`manage.py test energy`), frontend 64/64 (Vitest),
  `tsc --noEmit` sans erreur, `pnpm build` OK.


## Comptes par code secret et espace revendeur (01/12/2026, vérifié par exécution)

- Création du compte abonné (une seule fois) : code compteur à 20 chiffres,
  nom, postnom (facultatif), prénom, adresse complète (ville ou territoire,
  commune/quartier/village facultatif, avenue, n° de parcelle, point de repère
  facultatif), deux numéros WhatsApp distincts (deux responsables du ménage,
  noms facultatifs), e-mail facultatif, code secret de 8 caractères mêlant
  lettres, chiffres et un signe (haché PBKDF2, refusé s'il contient le nom).
  Formulaire en 4 étapes courtes.
- Connexion suivante : nom + prénom + code secret (accents et casse ignorés,
  homonymes départagés par le code). « Rester connecté » : cookie HTTP-only de
  30 jours et nom pré-rempli (seul le code reste à saisir) ; décoché : cookie
  de session. Le paiement en ligne est validé par le même code secret.
- Les alertes SMS / WhatsApp partent vers les DEUX responsables.
- Espace revendeur `/revendeur` : inscription (identité, document de commerce
  obligatoire — RCCM, Id. Nat., patente, autorisation — avec copie
  photo/PDF vérifiée par signature de fichier, emplacement, zone de vente,
  GPS et photo de l'emplacement facultatifs), statut « en attente » jusqu'à
  l'agrément par l'administrateur ; vente d'un token signé après vérification
  du compteur (titulaire masqué « N. ALFAJIRI »), envoi WhatsApp au foyer,
  indicateurs du jour et historique. Pièces jointes privées, ouvertes
  uniquement depuis `/admin`.
- Migrations 0012 à 0014 (renommage PIN → code secret, nouveaux champs,
  revendeur démo). Comptes démo : abonné ALFAJIRI / Ndabereye / `Vse@2026` ;
  revendeur KAHINDO / Furaha / `Rev#2026`.
- Tests : backend 124/124, frontend 68/68 (Vitest), `tsc --noEmit` sans
  erreur, `pnpm build` OK ; parcours vérifié sur le serveur réel (connexion
  par nom, tableau de bord, connexion revendeur, vérification de compteur,
  rafraîchissement par cookie).

## Conformité au cahier des charges (prompt d'ingénierie) — 01/12/2026, vérifié par exécution

Écarts trouvés en relisant `Virunga_Prompt_Ingenierie.docx`, puis corrigés :

- **Messages de diffusion (administrateur)** : l'administrateur saisit une information brute
  (type, secteur, période), l'agent IA rédige l'avis (DeepSeek si clé, sinon modèle local —
  moteur affiché), l'administrateur corrige puis publie. Un brouillon n'est jamais visible
  des abonnés ; l'avis publié apparaît sur le tableau de bord des abonnés du secteur
  (`energy/broadcasts.py`, migration 0015, `/api/admin/broadcasts/*`, `/api/broadcasts/`).
- **Anti-fraude** : la réutilisation d'un token est refusée ET enregistrée (alerte
  `TOKEN_REUTILISE`), compteur « Tentatives de fraude (30 j) » côté administrateur.
- **Buffer hors ligne du simulateur** : mesures non transmises gardées signées (10 min max,
  fenêtre d'horloge du serveur) puis renvoyées dans l'ordre au retour du réseau.
- **Solde en kWh, CDF et USD** affiché ; coût du jour en FC.
- **Documentation OpenAPI** : `/api/schema/` et `/api/docs/` (drf-spectacular). Les vues
  APIView sans sérialiseur déclaré n'ont pas de schéma de corps détaillé (limite connue).
- **CI de base** : `.github/workflows/ci.yml` (tests Django, migrations à jour, tsc, Vitest).
- **Identité** : le logo « VIRUNGA ENERGIES » et le nom de marque laissaient croire à un
  produit officiel (interdit par le cahier). Remplacés par une marque originale
  « Virunga Smart Energy » (`client/public/img/vse-mark.svg`), mention « prototype
  académique, sans affiliation officielle », chiffres de Virunga Energies sourcés
  (energies.virunga.org, fin 2025).
- **Tableau de bord** : doublons retirés (Rapports, Programme sur l'accueil, Notifications
  dans Alertes, budget, état du compteur), graphiques à palette sobre validée
  (contraste + daltonisme), alertes en clair (plus de codes techniques).

Écart connu non traité : le cahier impose TanStack Query ; le fournisseur est installé mais
les écrans utilisent des hooks maison (`useDjangoDashboard`…). Docker existe ; PostgreSQL
reste optionnel via `DATABASE_URL`.

Tests : backend 129/129, frontend 69/69, `tsc --noEmit` sans erreur, build OK.


## Préparation à la mise en production — 01/12/2026 (vérifié par exécution)

- Mentions « prototype / académique » retirées de l'interface, des reçus PDF et des messages.
- Réglages de production : refus de démarrer sans `DJANGO_SECRET_KEY` (≥ 32 caractères),
  hôtes explicites, HTTPS (`DJANGO_HTTPS=true` : cookies `Secure`, HSTS, redirection),
  anti-clickjacking, PostgreSQL avec connexions persistantes, Redis pour le temps réel et le
  cache (plusieurs processus), journalisation, fuseau `Africa/Lubumbashi` (Goma).
  `manage.py check --deploy` : aucun problème de sécurité.
- Paiements : PawaPay bascule bac à sable / production par `PAWAPAY_ENV` (hôtes documentés
  `api.sandbox.pawapay.io` / `api.pawapay.io`), jeton `PAWAPAY_API_TOKEN` ; plus d'adresse
  e-mail inventée pour Flutterwave (e-mail du profil exigé).
- Base de données (migration 0016) : index sur les requêtes fréquentes (compteur de
  l'abonné, statut, recharges, alertes ouvertes), contrainte d'unicité « une référence de
  paiement ne crédite qu'une fois », contrainte « recharge > 0 ».
- Exploitation : `/api/health/` (application + base), Dockerfile multi-étapes non-root avec
  healthcheck, `docker-compose.yml` (application, PostgreSQL 16, Redis 7, balayage des
  alertes toutes les 5 min).
- Tests : backend 130/130, frontend 69/69, `tsc` OK, build OK. L'image Docker n'a pas été
  construite sur ce poste (Docker absent) : à valider sur le serveur cible.


## Notifications réelles (e-mail, SMS, WhatsApp, revendeurs) — 02/12/2026, vérifié par tests

API officielles uniquement : SMTP (Gmail ou relais pro), Twilio Messages API, Meta WhatsApp
Cloud API (repli Twilio WhatsApp). Corrections pour la production :
- Graph API v21.0 (retirée le 21/01/2027) → v26.0 par défaut, réglable.
- Variables de modèle WhatsApp sans retour à la ligne (sinon refus Meta 131009/132018).
- Twilio WhatsApp : modèles approuvés (ContentSid + ContentVariables) ; SMS par service de messagerie.
- Nouvelles tentatives (3 essais) sur erreur réseau / 408 / 429 / 5xx ; erreur définitive rapportée.
- Journal `NotificationLog` (migration 0017) : identifiant du message chez le prestataire,
  erreur, nombre d'essais ; page administrateur « Journal des envois ».
- Les préférences de l'abonné (alertes e-mail / WhatsApp désactivées) étaient ignorées : respectées
  pour les alertes ; le token acheté part toujours.
- Revendeur prévenu (e-mail, SMS, WhatsApp) : dossier reçu, agrément, suspension, refus.
- `manage.py send_test_notification` pour valider les vraies clés.
Non vérifié faute de clés : un envoi réel de bout en bout (à faire avec la commande ci-dessus).
Tests : backend 136/136, frontend 69/69, build OK.


## Accusés de livraison WhatsApp / SMS — 03/12/2026, vérifié par tests

- Webhooks des prestataires (`energy/delivery_webhooks.py`, migration 0018) :
  Meta `/api/webhooks/whatsapp/` (vérification GET par `WHATSAPP_VERIFY_TOKEN`, POST signé
  `X-Hub-Signature-256` avec `WHATSAPP_APP_SECRET`, refusé sans secret) et Twilio
  `/api/webhooks/twilio/status/` (signé `X-Twilio-Signature` ; `StatusCallback` ajouté aux
  envois quand `TWILIO_STATUS_CALLBACK_URL` est défini).
- Le statut (`sent / delivered / read / failed / undelivered`) et l'erreur du prestataire sont
  rattachés à `NotificationLog` par l'identifiant du message ; un accusé plus ancien n'écrase
  jamais un état plus avancé. Affichés dans le « Journal des envois » de l'administrateur.
- Variables documentées dans `backend/.env.example` et le README.
Non vérifié faute de clés et de domaine public : réception d'un vrai accusé Meta / Twilio.
Tests : backend 139/139, frontend 69/69, `tsc --noEmit` sans erreur, migrations à jour.


## Connectivité : store & forward — 03/12/2026, vérifié par tests et par exécution

Problèmes trouvés dans la version précédente :
- La mémoire tampon du compteur était en RAM seulement : un redémarrage ou une coupure de
  courant pendant une coupure réseau perdait toutes les mesures non transmises.
- Elle était limitée à 10 min (fenêtre d'horloge du serveur) : au-delà, les mesures étaient
  abandonnées, et le serveur rejetait (400) toute mesure de plus de 10 min.
- Renvoi une mesure à la fois, nouvel essai toutes les 5 s sans backoff.
- Solde local, relais et crédits intégrés non conservés au redémarrage du compteur.

Corrections :
- Serveur : `POST /api/iot/telemetry/batch` (lot signé HMAC, 200 mesures max, 7 jours max,
  résultat par mesure `stored / duplicate / rejected`, un doublon n'annule pas le lot). Le
  direct `/api/iot/telemetry` garde sa fenêtre de 10 min. Horodatage d'origine conservé
  (`applied_at` = heure du compteur, `synced_at` = réception) ; un vieux relevé ne remplace
  jamais l'état courant (seule la mesure la plus récente met à jour solde, relais, alertes).
- Compteur (`energy/device_storage.py`, utilisé par `simulate_meter`) : écriture en mémoire
  non volatile avant envoi, pointeur de lecture, ligne tronquée par une coupure de courant
  écartée au démarrage, capacité bornée (24 h à 5 s), état local persistant (EEPROM),
  renvoi par lots dans l'ordre, backoff exponentiel plafonné à 5 min avec gigue, rien
  effacé sur erreur réseau / 5xx / 401 / 404. Option `--outage-start/--outage-duration`.
- Tests : backend 156/156 (+17 : lot, horodatage décalé, idempotence, isolement des
  mesures invalides, état courant protégé, persistance, troncature, capacité, backoff,
  coupure d'une heure de bout en bout sans perte).
- Exécution réelle : coupure simulée, simulateur arrêté pendant la coupure puis relancé →
  10 mesures retrouvées en flash, solde local rechargé, lot `stored=11`, heures de mesure
  d'origine conservées en base.
Limite : aucun firmware ESP32 réel dans le dépôt ; la même logique (LittleFS/EEPROM,
lots, backoff) est à porter dans le firmware.


## Audit du frontend (professionnel, responsive, données réelles) — 03/12/2026

Méthode : Chrome headless piloté par le protocole DevTools, sur données réelles (serveur +
simulateur), 6 écrans × 4 tailles (iPhone 390 px, Android 360 px, tablette 820 px,
ordinateur 1440 px) : débordement horizontal, boutons sans action React, cibles tactiles,
champs sans libellé, erreurs console ; plus un analyseur TypeScript des textes hors `t()`.

Corrigé :
- Graphique 24 h faux : le backend ne renvoyait que les heures mesurées (échelle de temps
  trompeuse) et attribuait l'énergie d'un trou à l'heure suivante (pic artificiel).
  `hourly_series` rend désormais toutes les heures, `no_data` sans relevé, `estimated`
  (index estimé : énergie mesurée répartie) entre deux relevés ; courbe interrompue sur
  les trous, bande « Estimé », axe Y lisible (plus six graduations « 0 »), colonne
  « qualité » dans l'export CSV ; une heure estimée n'est jamais présentée comme le pic.
- `index.html` : script d'analytics sans configuration (erreur sur chaque page), zoom
  bloqué (`maximum-scale=1`, accessibilité), restes du modèle ; ajout description, icône,
  `theme-color`, `viewport-fit=cover` (encoche iPhone).
- Requête 401 à chaque visite : la reconnexion automatique n'est tentée que si une session
  a été ouverte sur ce navigateur (indice local sans secret), abonné et revendeur.
- Cibles tactiles < 32 px sur téléphone/tablette (puces du carrousel, fermeture des
  boîtes de dialogue, « Marquer lue », « Voir tout », liens) portées à 36–40 px.
- Champs sans libellé : question à l'agent IA, plafond de budget.
- Formulaire de coordonnées sans validation : contrôle e-mail / téléphone avant envoi,
  erreurs sous les champs (`aria-invalid`, `aria-describedby`).
- Erreurs : couleur d'erreur distincte et `role="alert"` (connexion admin, émission de
  token, assistant, budget, coordonnées, journal des envois).
- Tableau de bord : « Réessayer » sur l'écran d'erreur, indicateur de chargement, bandeau
  « connexion au serveur interrompue » quand des données déjà affichées deviennent
  périmées, heure de dernière mise à jour (au lieu de « toutes les 5 secondes », inexact).
- Traductions : ~80 textes affichés en dur passés dans `t()` avec anglais et swahili
  (carrousel, niveau de crédit, appareils, programmes, administration…) ; dates et heures
  au format de la langue choisie (`intlLocale()`).

Vérifié conforme : aucun bouton sans action, aucun débordement horizontal, aucune donnée
inventée en production (le jeu de démonstration n'existe qu'en développement).
Tests : backend 157/157, frontend 69/69, `tsc` sans erreur, build OK.
Limite : la page administrateur connectée n'a été vérifiée que par les tests et la
lecture du code (création d'un compte administrateur temporaire refusée).


## Audit base de données (3 décembre 2026) — vérifié

- Contraintes CHECK / UNIQUE / index ajoutés (migrations 0020, 0021), appliqués à la base de développement sans aucune ligne en défaut ; refus vérifié hors Django (SQL brut).
- Relations : PROTECT sur l'historique financier, SET_NULL sur le journal des notifications.
- Sauvegardes vérifiées (`backup_db`, `restore_db`, rotation, détection d'altération), testées sur la base réelle pendant l'écriture du simulateur ; service `backup` docker-compose (non construit ici : Docker absent du poste).
- Back-office `/gestion/`, `DELETE /api/budget/` + bouton « Retirer », purge des sessions.
- Migrations : aller-retour `migrate energy zero` / `migrate` vérifié, `makemigrations --check` propre.
- Tests : backend 204/204 (dont `tests_database.py`, 27 tests), frontend 69/69, tsc propre, OpenAPI sans avertissement.

## Audit sécurité (4 décembre 2026) — vérifié

- Clé des tokens de recharge séparée de la clé IoT (un token forgé avec la clé d'un compteur est refusé : test).
- Verrouillage des comptes administrateur (API + /gestion/), validateurs de mot de passe, session back-office 8 h.
- CSP stricte, Permissions-Policy, `no-store` sur l'API, origine WebSocket vérifiée, pièces jointes en `sandbox` ; rendu vérifié dans Chrome headless sous CSP.
- HTTPS obligatoire au contrôle de mise en production (E002), clés distinctes (E003/E004), santé Docker exemptée de la redirection HTTPS.
- Production : API en JSON seulement, documentation fermée par défaut, chemins des fichiers source retirés du build.
- Clé HMAC des compteurs jamais réaffichée dans /gestion/.
- Tests : backend 216/216 (dont `tests_hardening.py`), frontend 69/69, tsc propre, OpenAPI sans avertissement.

## Audit communication IoT (4 décembre 2026) — vérifié

- Battement de cœur sur `last_seen_at` (télémétrie seule), détection hors ligne sans trafic (`alert_sweep`), retour en ligne signalé avec la durée.
- Accusés des commandes par identifiant, suivi des transmissions, échec + alerte après 3 envois / 5 min.
- Heure serveur dans chaque réponse ; recalage d'horloge et ré-horodatage vérifiés en direct (simulateur décalé de 30 min : mesures conservées).
- Mesure en retard sans effet sur l'état courant ; clé propre par compteur (`provision_meter_key`, avertissement W001).
- PawaPay v2 : `customerMessage` au lieu de `statementDescription` (refus UNSUPPORTED_PARAMETER) ; paiement sandbox de bout en bout vérifié (COMPLETED → recharge appliquée → crédit livré au compteur).
- Tests : backend 227/227 (dont `tests_iot.py`).

## Paiement : deux prestataires (4 décembre 2026)

- Mobile money : PawaPay (Airtel, Orange, Vodacom M-Pesa), vérifié en sandbox de bout en bout.
- Carte Visa / Mastercard : Flutterwave (PawaPay ne propose pas de carte). Clé actuelle refusée (401 « Invalid authorization key ») : à remplacer par une clé de test valide.

## Audit performance (4 décembre 2026) — vérifié

- Séries de consommation agrégées en base (≤ 2 relevés/heure) ; budget, programmes d'énergie et conseils en agrégats SQL. Tableau de bord 808 → ≈ 100 ms, consommation 30 j 544 → ≈ 70 ms (base de démo ≈ 42 000 relevés).
- Nombre de requêtes du tableau de bord indépendant du volume (test).
- Pagination validée (`page`, `page_size` ≤ 200) : ventes revendeur (« Voir les ventes plus anciennes »), journal des envois, avis, revendeurs (tri en base), actualités.
- Envois aux prestataires dans un réservoir borné de fils ; WhatsApp au client d'une vente sorti du chemin de la réponse.
- Tests : `tests_performance.py` (8) ; backend 235/235.

## Audit tests, hébergement, maintenance et documentation (5 décembre 2026)

- **Tests** : lanceur par catégorie `backend/run_tests.py`. Ajoutés : communication réelle
  compteur ↔ serveur par HTTP (`tests_device_http`, simulateur contre `LiveServerTestCase` :
  mesures signées, crédit livré une fois et accusé, ordre de relais exécuté, mauvaise clé
  refusée sans perte), parcours de paiement carte et pannes réseau (`tests_payments`),
  configuration de production (`tests_deployment`), version et migrations réversibles
  (`tests_maintenance`), page d'accueil et bandeau « Mon compteur » (frontend).
- **Hébergement** : bug corrigé — le contrôle de santé Docker recevait 400 en production
  (hôte 127.0.0.1 refusé). Ajoutés : Caddy (HTTPS Let's Encrypt automatique), port 8000
  non publié, domaine déclaré une fois (`VSE_DOMAIN`), journaux Docker bornés, Redis dans
  `/api/health/`, contrôles `check --deploy` E005/E006/W002–W005, `.dockerignore` complété.
  Image construite et démarrée par la CI (PostgreSQL 16, Redis 7) depuis le 05/12/2026. La pile
  `docker compose` complète (avec Caddy et un vrai certificat) reste à déployer sur un serveur.
- **Répétition de production sans Docker** (5 déc. 2026) : copie de l'image (exclusions
  `.dockerignore`), mêmes variables que le compose, `collectstatic` → `migrate` →
  `purge_demo` → `check --deploy` → `daphne config.asgi:application`, proxy jouant Caddy.
  Vérifié : healthcheck Docker 200, pages `/`, `/revendeur`, `/admin`, `/gestion/` et leurs
  fichiers, HSTS / CSP / no-store, redirection HTTPS, hôte inconnu 400, `/api/docs/` fermé,
  télémétrie non signée 401, WebSocket d'un autre site 403, 3 mesures signées du simulateur
  acceptées, `alert_sweep`, `backup_db`, `restore_db`. Bugs trouvés et corrigés : démarrage
  ASGI impossible (ordre des imports), compte de démo ALFAJIRI conservé en production
  (migration 0025), `psycopg` non installable (3.2.13). Répétition rejouée ensuite sur
  PostgreSQL 18.4 : `check --deploy` sans erreur, 18/18, simulateur, sauvegarde et
  restauration réelles. Limites : sans Redis, sans construction de l'image Docker.
- **Maintenance** : version unique 1.1.0 (`energy/version.py` = `package.json`, testée),
  `CHANGELOG.md`, procédures de mise à jour et de retour arrière (images étiquetées
  `VSE_VERSION`, migrations défaites avant le retour), notes de travail archivées.
- **Documentation** : `docs/` (installation, exploitation, guide utilisateur, accès et
  secrets, architecture, tests), `.env.example` complété (`FLUTTERWAVE_CUSTOMER_EMAIL`).

## Commandes de relais : identifiant, idempotence, statuts, historique (5 décembre 2026)

Avant : identifiant numérique, statuts PENDING / APPLIED / SUPERSEDED / FAILED, envoi suivi par
`sent_at` + `delivery_count`, aucun historique, aucune clé d'idempotence (un double clic
créait deux commandes, la première passant à SUPERSEDED), aucune expiration.

Ajouté (`energy/relay_commands.py`, migration 0026) : identifiant unique UUID transmis au
compteur ; en-tête `Idempotency-Key` ; statuts PENDING, SENT, RECEIVED (accusé
`command_received`), APPLIED, FAILED, EXPIRED (24 h, aussi par `alert_sweep`), SUPERSEDED ;
historique `RelayCommandEvent` (API, tableau de bord, `/gestion/`). Bug trouvé par les
nouveaux tests et corrigé : la règle du relais était appliquée avant l'expiration, si bien
qu'une coupure expirée partait quand même comme ordre automatique.

Vérifié : 20 tests `tests_relay_commands` (parcours API + télémétrie signée réelle, migration
sur des commandes existantes puis retour arrière), vrai simulateur contre serveur HTTP,
322 tests backend sur SQLite et sur PostgreSQL 18.4, 85 tests interface, `tsc`, schéma
OpenAPI validé sans avertissement, migration 0026 réversible (`tests_maintenance`).

Revue de « couper / rétablir le courant » (même jour, version 1.2.0) : le tableau de bord
affichait l'état voulu comme état réel (« Coupé » avant la coupure) et en déduisait le sens de
la demande suivante ; « Rétablir » restait proposé avec un crédit épuisé ; une coupure échouée
restait imposée par un ordre automatique ; le bouton du bandeau ne faisait que changer de page.
Corrigé et testé (4 tests serveur, 3 tests interface) ; ajout d'une limite de 6 commandes par
heure et par compteur (protection du relais).

## Design propre et accès administrateur discret (9 décembre 2026, branche `design-propre`)

Application de `correction.txt` (audit : `docs/notes-de-travail/AUDIT_DESIGN_PROPRE_2026-12-09.md`).
Interface seulement, sauf l'accès administrateur : aucune route, aucun appel d'API, ni paiement,
WebSocket ou alerte modifiés ; aucune dépendance ajoutée ou mise à jour.

Vérifié :
- 101 tests interface (dont 6 sur les formats communs), `tsc`, `pnpm build` ;
- 369 tests backend sur SQLite, dont 17 nouveaux (`tests_admin_access`) : `ADMIN_URL_PATH`
  (défaut, chemin personnalisé, chemins réservés refusés), messages neutres API et back-office,
  blocage après 5 essais, `X-Robots-Tag`, `robots.txt`, `sitemap.xml`, inactivité ;
- Edge sans fenêtre contre le serveur local (`runserver`) : accueil, revendeur, inscription,
  administration, page 404, tableau de bord après une vraie connexion (nom, prénom, code),
  recharges, alertes, temps réel ; aucune erreur ni avertissement dans la console ; aucun
  débordement horizontal à 360 px ni à 1 280 px.

Non vérifié : la suite sur PostgreSQL (aucune requête modifiée) ; la double authentification
reste à faire (proposée dans `docs/ACCES_ET_SECRETS.md`).
