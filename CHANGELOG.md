# Historique des versions

Format : [Keep a Changelog](https://keepachangelog.com/fr/1.1.0/), versions
[SemVer](https://semver.org/lang/fr/) : MAJEUR (incompatible) · MINEUR (fonction ajoutée) ·
CORRECTIF. Chaque version publiée porte une étiquette Git `vX.Y.Z` ; la version courante est
dans `backend/energy/version.py` et `package.json` (un test vérifie qu'elles sont égales).

## [Non publié]

### Ajouté
- Accueil : section **« Le rôle de l'énergie au Virunga »** (produire à Matebe, transporter,
  protéger la forêt du charbon de bois, préserver la faune), photos claires texte dessous ;
  la grue couronnée rejoint la galerie.
- Espace revendeur : après une vente, **« Envoyer le reçu au client »** par WhatsApp, Gmail
  ou l'application e-mail. Le reçu (date, revendeur, compteur, montant, énergie, référence)
  contient le code à 20 chiffres à taper au clavier du compteur en cas de perturbation du
  réseau. Envoi depuis le téléphone du revendeur, sans passer par le serveur
  (`client/src/lib/saleReceipt.ts`).

### Sécurité
- Espace revendeur renforcé :
  - **chaque vente redemande le code secret** du revendeur (même blocage que le paiement
    abonné : 5 erreurs = 15 minutes) ; `POST /api/reseller/sales/` exige désormais `secret_code` ;
  - fermeture automatique après **15 minutes sans activité** (poste de boutique resté ouvert) ;
  - l'historique ne renvoie plus les tokens **déjà tapés** sur le compteur ;
  - limites de fréquence : vérification d'un compteur 30/min, vente 20/min ;
  - l'espace ne s'ouvre **jamais tout seul** : plus de « Se souvenir de moi » côté revendeur,
    chaque ouverture (y compris « Devenir revendeur ») affiche la connexion et ferme la
    session laissée sur le navigateur ; le nom du dernier revendeur n'est plus pré-affiché.
- Espace abonné : sans « Se souvenir de moi », le code secret est redemandé à chaque
  ouverture (la session gardée par le navigateur n'est plus reprise), comme chez le revendeur.
- Contrôles de déploiement : `energy.W007` (tous les hôtes acceptés) et `energy.W008`
  (retours PawaPay sans vérification d'intégrité).
- En HTTPS, l'origine CSRF est déduite de `DJANGO_ALLOWED_HOSTS` quand
  `DJANGO_CSRF_TRUSTED_ORIGINS` est vide (back-office joignable hors docker-compose).
- `.gitignore` : notes et captures personnelles jamais publiées.

### Corrigé
- Recharges en ligne abandonnées : `alert_sweep` les réinterroge chez PawaPay après 15 min
  et les classe échouées au bout de 24 h sans confirmation (elles restaient « en attente »
  pour toujours). Aucun crédit sans confirmation, aucun échec conclu sans réponse.
- `backend/.env.example` : toutes les variables lues par le code y sont décrites.
- `docs/ARCHITECTURE.md` aligné sur le code (modules, 28 migrations, modèles, Telegram,
  assistant, règles de suppression).
- Espace revendeur : sans « Se souvenir de moi », il ne se rouvre plus tout seul. Revenir de
  l'accueil ou recharger la page redemande nom, prénom et code ; la session précédente est
  fermée sur le serveur (jeton et cookie révoqués).
- Pages de connexion : la fausse vente (« REV-0042 », token) et le faux compteur affichés à
  côté du formulaire sont retirés : on pouvait les prendre pour les données d'un vrai client.
- Accueil : la photo de forêt sous « Recharger comme vous payez déjà » s'affichait en grand,
  décalée à gauche, au lieu d'un fond très atténué (depuis le passage au WebP, le `<picture>`
  cassait la règle CSS `.vse-photo-band > .vse-photo-bg`). Photo et règles CSS retirées.

### Modifié
- Interface plus nette :
  - accueil : moins de vide entre les sections, texte de l'accroche plus lisible, carte
    « Choisissez votre espace » avec ses deux entrées (abonné et revendeur), plus de photo
    en double (« Comptage intelligent », bandeau revendeurs sur fond uni) ;
  - tableau de bord : alertes lisibles dans la colonne de droite (message sur toute la
    largeur, bouton « Marquer lue » dessous), niveau de crédit sans retour à la ligne bancal,
    recherche « Rechercher… » qui tient dans son champ ;
  - accroche : premier visuel clair au ciel bleu (centrale de Matebe vue du ciel), photos qui
    défilent toutes les 5 s ; galerie : centrale de Rwanguba au lieu d'un doublon ;
  - connexion : le champ du code secret affiche « 8 caractères » au lieu de faux points
    qui faisaient croire à un champ déjà rempli ; texte du panneau revendeur plus lisible.
- Accueil : la photo du gorille (carte « Conservation active ») est remplacée par le pylône
  dans la forêt ; `gorille-trekking.jpg` / `.webp` retirés du dépôt.

### Dépendances
- Serveur : uvicorn 0.55, psycopg 3.3, channels 4.3, channels-redis 4.3, whitenoise 6.12,
  drf-spectacular 0.30 ; outils : ruff 0.17, daphne 4.2, coverage ≥ 7.18. Django reste en 5.2
  (version suivie jusqu'en avril 2028).
- Image Docker : Python 3.13 (la CI teste avec la même version) ; Node reste en 22 (suivi
  jusqu'en avril 2027) : avec Node 26, son `localStorage` intégré masque celui de jsdom et les
  tests de l'interface échouent. Actions GitHub à jour (checkout 7, setup-python 7,
  setup-node 7, cache 6, pnpm/action-setup 6).
- Interface : streamdown 2 (réponses de l'assistant) ; `framer-motion`,
  `react-resizable-panels` et le composant `ui/resizable.tsx`, inutilisés, retirés.

## [1.5.0] — 2026-12-10

### Modifié
- **Design propre** de toute l'interface (branche `design-propre`) : une palette (bleu
  principal, orange = avertissement, vert = succès, rouge = erreur et coupure ; plus de
  violet, de halo ni de dégradé voyant), 4 tailles de texte, 2 graisses, espacements sur une
  grille de 8 px, icônes Lucide uniquement (16 / 20 / 24 px, `aria-hidden`, boutons d'icône
  avec `aria-label`, infobulle et zone tactile de 44 px), contour de focus visible.
- Un seul bouton principal par écran ; « Couper / Rétablir le courant » confirmés avec
  « Annuler » ; suppression d'un objectif confirmée ; états = couleur + icône + texte ;
  squelettes de chargement ; erreurs avec « Réessayer » ; formats communs (`lib/format.ts`) :
  « 20,15 kWh », « 50 363 FC », « 20,15 US$ », « 09/12/2026 14:35 » (le revendeur affiche
  « FC » au lieu de « CDF »).
- L'espace revendeur quitte le menu principal pour le pied de page (« Espace
  professionnel ») ; « Devenir revendeur » ouvre directement l'inscription.
- Images : 6 fichiers inutilisés retirés (4,3 Mo), les plus lourds compressés, crédits complétés.

### Sécurité
- **Lot C (sécurité des accès)** :
  - plus aucun accès sans code : codes de démonstration retirés des migrations 0010 et 0014
    (`manage.py creer_demo` les donne, saisis ou lus dans une variable d'environnement),
    aperçu `?ui=dashboard` (abonné fictif sans connexion) et ancien client OAuth / tRPC du
    modèle de départ (connexion automatique) supprimés ;
  - jetons d'accès en mémoire de la page seulement (abonné, revendeur, personnel) ;
    « Se souvenir de moi » décoché par défaut (cookie HTTP-only de session, 30 jours si coché),
    cookies `Secure` dès que `DJANGO_HTTPS=true` ;
  - connexion refusée : « Identifiants incorrects. » sans nombre d'essais ; un nom inconnu se
    bloque comme un vrai compte après 5 échecs ; session neuve à chaque connexion ;
  - « Code oublié » par e-mail ou Telegram (lien à usage unique, 30 minutes) ; sinon agent ou
    revendeur ;
  - lien discret « Espace personnel » en pied de page → `/connexion?espace=personnel` ; le
    serveur décide de la redirection ; `/admin` devient une route protégée (retour à la page
    demandée), session du personnel rouverte par cookie HTTP-only ;
  - tests : chaque route `/api/` refusée à un anonyme hors liste publique, IDOR abonnés et
    revendeurs, durées « Se souvenir de moi », blocage, code oublié (`tests_securite_acces`).
- Accès administrateur discret : adresse du back-office réglable (`ADMIN_URL_PATH`, défaut
  `/gestion/`), message neutre « Identifiants incorrects. », `noindex, nofollow`,
  `robots.txt` et `sitemap.xml` limités aux pages publiques, déconnexion après 30 minutes
  d'inactivité (back-office et `/admin`).

### Consommation (démonstration Wokwi)
- Puce PZEM : curseur « Profil » (Réel, Lent 0,5 kWh/min, **Démo 1 kWh/min par défaut**,
  Rapide 2 kWh/min) au lieu de « Accélération ×600 », qui vidait 32 kWh en moins de 2 minutes
  avec le fer. Le débit ne dépend plus des appareils ni du curseur 0–20 A ; au plus 0,25 kWh
  par mesure ; seule l'énergie est accélérée (P ≤ U·I).
- Alertes de crédit : **une seule par mesure**, la plus grave ; les seuils franchis en même
  temps sont considérés comme traités. La coupure part toujours tout de suite.
- Tableau de bord : le solde glisse vers la nouvelle valeur (600 ms), jauge synchronisée.

### Interface (micro-interactions)
- Bouton « Espace revendeur » en haut de l'accueil (en-tête et menu mobile) ; dans la carte
  « Choisissez votre espace », il remplace le doublon « Se connecter à mon compteur ».
- Jetons de mouvement (`--duration-fast/base/slow`, `--ease-out`, `--ease-in-out`).
- Boutons : principal plus foncé avec ombre légère, reflet qui passe une fois au survol, onde
  au clic ; contour : bordure bleue et voile bleu qui glisse ; enfoncement au clic ; contour
  de focus de 2 px.
- Cartes d'étape, de fonction, d'information, d'actualité et indicateurs : soulèvement de
  2 px, bordure bleue et liseré coloré qui s'étend depuis le centre, icône qui se soulève.
- Liens du menu soulignés depuis le centre ; pastilles de paiement à contour bleu.
- Apparition au défilement (IntersectionObserver, une fois par élément, en cascade).
- Accroche : fondu enchaîné de 800 ms et zoom lent (≤ 1,05) ; photo du Virunga en fond très
  atténué derrière « Fonctionnement » (images déjà présentes dans le projet).
- Tout est coupé si le système demande moins d'animations ; aucune dépendance ajoutée.
- Lot B (suite) : photos en **WebP** avec le JPG en secours (`<picture>`, −20 % environ ;
  la forêt aux pylônes reste en JPG, plus léger) ; diaporama aussi en pause quand le
  clavier y entre ; arrivée des pages en fondu de 8 px (280 ms) ; squelettes avec reflet
  léger ; nouvelles alertes en glissé + fondu ; bouton de paiement « Paiement en cours… »
  (`aria-busy`) ; message bref « Recharge confirmée » qui se ferme seul (5 s).
- Plus aucune animation en boucle hors chargement : pulsation des pastilles « en ligne »
  et règles mortes (halos, reflet en boucle, flottement) retirées.
- Ton local : « Karibu sur Virunga Smart Energy », « Asante ! Votre recharge est
  confirmée », « compteur prépayé (cash power) » une fois dans l'accroche.

- Paiement mobile money : le chronomètre « Réf. … · 0:00 » pouvait afficher « -1:-14 » juste
  après l'envoi de la demande.

### Ajouté (assistant et IA de l'administration — lot D)
- **Assistant abonné réécrit** (`energy/assistant.py`) : 14 fiches courtes en français
  (recharge mobile money et carte, codes à 20 chiffres, alertes 15/10/5/3/1 %, coupure, tarifs
  en FC, hors ligne, pannes, code oublié…) et 8 outils en **lecture seule** limités au compteur
  connecté (solde, consommation 24 h / 7 j, alertes, paiements, jours restants, facture…).
  Garde-fous avant tout appel au modèle : injections, autre client, hors sujet ; une demande
  d'action renvoie un bouton, jamais l'action. Réponses courtes, vouvoiement, sans emoji.
  Mode secours sans clé ou sans Internet. `/api/assistant/` ajoute `sources`, `actions`,
  `refused` et `note` (champs en plus, `answer` et `engine` inchangés).
- **Évaluation** : `manage.py eval_assistant` (45 questions, pièges compris) — 28 / 45 avant,
  45 / 45 après (moteur local et vrai DeepSeek).
- **IA de l'administration** (`energy/admin_ai.py`, `/api/admin/ia/*`, panneau « Aide à la
  décision » dans `/admin`) : liste « à vérifier » triée par gravité avec la raison, résumé du
  jour, prévision 7 jours (régression linéaire ou moyenne, sans dépendance), questions
  chiffrées traduites en requêtes prévues (jamais de SQL libre), brouillons de message jamais
  envoyés.
- **Sécurité de l'IA** : clé seulement dans `.env`, limite par personne et par jour
  (`ASSISTANT_DAILY_LIMIT`), journal `AiUsage` sans donnée personnelle (migration 0028), coût
  estimé du mois affiché dans `/admin`.

### Corrigé (lot D)
- Les suggestions de l'assistant ne s'affichaient jamais (elles étaient dans un bloc masqué).
- Dictionnaires de traduction : 38 lignes aux accents abîmés (« dÃ©fini ») réparées, 5 doublons
  retirés.

### Ajouté
- **Alertes Telegram gratuites** : 4ᵉ canal (Bot API officielle, aucun coût par message). L'abonné
  relie sa discussion par le bouton « Relier Telegram » (lien signé) ; `manage.py telegram_bot`
  enregistre la liaison (`/start`) ou la retire (`/stop`). Alertes de crédit et confirmations de
  paiement y partent comme sur WhatsApp, consignées dans le journal des envois.
- **Firmware ESP32 du compteur** (`firmware/`) : même protocole que le simulateur, envoi par
  lots adapté au GSM, TLS 1.2 fait par l'ESP32 (le SIM800L s'arrête à TLS 1.0), codes de
  20 chiffres vérifiés hors réseau ; commande `manage.py firmware_config`.
- **Démonstration Wokwi pour le jury** (`firmware/wokwi/DEMO_JURY.md`) : puce PZEM-004T simulée
  (protocole Modbus réel) avec ampoule 100 W, télévision 150 W, fer 2 000 W et curseur 0–20 A,
  mesurés seulement quand le relais donne le courant ; temps réel, sans accélération ; projet
  wokwi.com assemblé par `preparer_web.py`. Matériel : LCD 16x2 I2C, PZEM en 3,3 V, relais sur
  High. Le compteur affiche et bipe aux seuils 15 / 10 / 5 / 3 / 1 %.
- Achat de 500 FC (0,2 kWh) en un clic, dans l'application et dans l'espace revendeur.
- **Intégration continue complète** (GitHub Actions). Elle tourne sur `main`, les branches
  `travail-…`, les pull requests et les étiquettes :
  - analyse statique ruff ;
  - migrations, contrôles Django, OpenAPI, `pip-audit` ;
  - suite complète sur SQLite puis sur **PostgreSQL 16** et Redis ;
  - interface : TypeScript, tests, construction ;
  - **construction et démarrage réel de l'image Docker** : `check --deploy` puis contrôle de
    santé.
- Dependabot : mises à jour hebdomadaires regroupées (pip, npm, Docker, actions).
- `SECURITY.md` (signalement privé des failles), `CONTRIBUTING.md` (branches, vérifications,
  publication d'une version), modèle de pull request, `.editorconfig`, `.gitattributes`
  (fins de ligne LF).

### Corrigé
- Téléphone (360 px) : le bouton de langue de l'en-tête n'est plus écrasé par le nom du site.
- Paiement mobile money refusé sans explication : le motif PawaPay est traduit pour l'abonné
  (« pas de compte mobile money », « solde insuffisant », « non confirmé sur le téléphone »…).
  En bac à sable, le message rappelle le numéro de test à utiliser : un vrai numéro y est
  toujours refusé (`PAYER_NOT_FOUND`).
- Wokwi « hors ligne » alors qu'il envoie : seuil réglable par `VIRUNGA_HEARTBEAT_TIMEOUT_SECONDS`
  (360 s pour la démo, 120 s par défaut) ; la liste des appareils juge la fraîcheur sur la
  dernière réception, comme le battement de cœur, et non sur l'heure du compteur.
- Wokwi plus stable et moins en retard : Wi-Fi sans mise en veille, reconnexion automatique ;
  une connexion keep-alive devenue muette est réessayée aussitôt sur une connexion neuve ;
  délai de réponse de 10 s simulées (au lieu de 30, soit ≈ 6 min réelles) ; chaque mesure est
  envoyée dès qu'elle est prise.

### Modifié
- **Tarif de Goma et Rutshuru : 40 kWh pour 10 US$ ou 25 000 FC** (625 FC, soit 0,25 US$, le
  kWh ; taux de change inchangé, 1 US$ = 2 500 FC). Une seule source : `energy/tariff.py`.
  Plafond d'une transaction : 2 000 kWh (capacité du code de secours à 20 chiffres), soit
  1 250 000 FC ou 500 US$. Montant rapide 25 000 FC (40 kWh) dans l'application.

### Ajouté (notifications)
- `manage.py send_test_notification --meter <compteur>` : alerte de crédit d'essai envoyée aux
  contacts de l'abonné par le chemin réel des alertes (préférences comprises), numéros masqués
  dans la console, cause expliquée pour chaque canal (non configuré, sans contact, erreur
  du prestataire).

### Ajouté (démo Wokwi)
- Curseur « Accélération de la consommation (x) » sur la puce PZEM (1 à 3 600, ×60 par défaut) :
  seul l'index d'énergie avance plus vite, pour montrer les alertes de crédit en quelques minutes.

### Corrigé (suite)
- Wokwi : plus de console muette après `[DEMARRAGE]`. Chaque étape est annoncée (chien de
  garde, création de la tâche réseau, `WiFi.begin`) ; l'attente du Wi-Fi affiche son état
  toutes les 10 s. `WiFi.begin` n'est appelé qu'une fois : une relance toutes les 30 s
  recommençait de zéro une connexion émulée lente (« inactif » en boucle) ; il n'est relancé
  (`disconnect` puis `begin`) qu'après 120 s sans connexion.
- Wokwi : chaque envoi affiche les octets réellement partis, la première ligne de la réponse
  et ses en-têtes (Server, CF-RAY…), ou la cause d'un « HTTP 0 » (délai, fermeture, erreur
  TLS) ; DNS et TCP sont distingués. Le client TLS Wokwi lit par un tampon interne au lieu
  d'une lecture mbedTLS de longueur nulle.
- Wokwi : plantage « assert failed … :1278 » juste après la connexion Wi-Fi. La résolution DNS
  passe par `getaddrinfo()` (verrou TCP/IP pris) au lieu de `WiFi.hostByName()`. Une coupure
  réseau pendant la négociation TLS (`-0x0050`) est réessayée tout de suite avec les mêmes
  suites RSA ; seule une alerte TLS du serveur fait changer de suites. Codes d'erreur en clair.
- Wokwi derrière ngrok : `-0x0050` à chaque négociation. ngrok gratuit coupe toute négociation
  TLS dont le client met plus de 2 s à répondre (mesuré), et l'ESP32 émulé en met plus. La
  démonstration Wokwi passe par le point d'entrée http:// du tunnel (`deploy/ngrok-demo.yml`
  ouvre http et https d'une seule commande) ; DNS par `getaddrinfo()` aussi sans TLS ;
  `firmware_config` avertit qu'une adresse http:// est réservée à la démonstration.
- Une erreur 502-504 / 520-530 sans JSON (proxy, tunnel Cloudflare injoignable) affiche
  « Serveur injoignable … » au lieu de « Le serveur Django a refusé la requête ».
- Wokwi : « SSL - The connection indicated an EOF » à chaque envoi. Les calculs sur courbes
  elliptiques sont trop lents dans l'émulation : Cloudflare fermait la négociation. Client TLS
  propre à la cible Wokwi (`vse_tls_wokwi.cpp`) : suites à échange de clés RSA d'abord,
  certificat vérifié, SNI, durée de négociation affichée. Essayé sur PC (mbedTLS 3.6) contre le
  tunnel. Vrai compteur inchangé.
- Wokwi : « esp_task_wdt_reset(707): task not found » toutes les ~5 ms (simulation à 2 %, aucun
  envoi). Sous ESP-IDF 5, disableCore0WDT() retire la tâche IDLE0 mais laisse son crochet, qui
  réarme un chien de garde dont elle n'est plus abonnée. Remplacé par esp_task_wdt_reconfigure
  (60 s, aucune tâche IDLE surveillée) dans la cible Wokwi seulement ; vrai compteur inchangé.
- Accueil : page publique pour tous (abonnés, revendeurs, visiteurs). Plus d'aperçu chiffré ni
  de nom d'abonné ; l'espace abonné ne s'ouvre plus tout seul au chargement, seulement par
  « Espace Abonné » (session gardée reprise, sinon connexion par nom, prénom et code secret).
- Wokwi : redémarrage en boucle par le chien de garde (`task_wdt` IDLE0) pendant la poignée
  de main TLS, très lente dans le simulateur. IDLE0 n'est plus surveillée dans la cible Wokwi
  seulement ; le vrai compteur garde la surveillance.
- Tableau de bord : « Rétablir le courant » restait bloqué (« Commande en cours… ») tant qu'une
  coupure attendait un compteur hors ligne. La demande inverse est maintenant possible : le
  serveur remplace la coupure en attente (SUPERSEDED).
- Firmware : la console dit enfin où l'envoi bloque (Wi-Fi connecté, heure connue, raison
  d'un échec TLS, motif d'un refus du serveur, mesures acceptées).
- Wokwi : `partitions.csv` (partition « spiffs » pour LittleFS) ajouté au projet wokwi.com ;
  secours sans système de fichiers : file des mesures et état en RAM, les mesures partent quand
  même. Message ESP-IDF sans conséquence `gpio_pullup_en … input-only pad` (pull-up demandé par
  le pilote UART sur GPIO 35) masqué pendant l'ouverture du port du PZEM.
- Alertes de crédit : chaque seuil franchi a son alerte (créée et envoyée), même quand une seule
  mesure en franchit plusieurs (forte charge) ; avant, seul le plus bas partait.
- « Solde épuisé » : une alerte par cycle de recharge (une coupure suivant une nouvelle recharge
  est signalée, même moins de 15 minutes après la précédente).
- Tests : indépendants de `DJANGO_ALLOWED_HOSTS` du `.env` du poste (WebSocket de test refusé).
- Une panne du temps réel (Redis injoignable) était avalée sans trace : elle est maintenant
  journalisée.
- Back-office : les champs modifiables d'un compteur sont une liste fermée. Le solde et l'état
  transmis par le compteur ne peuvent pas devenir modifiables par erreur.
- Un test de clé de compteur acceptait n'importe quelle exception : il vérifie maintenant
  l'erreur attendue.
- Imports inutilisés retirés ; brouillon de code oublié (`.panels_new.txt`) retiré du dépôt.

## [1.4.0] — 2026-12-05

Audit de mise en production : répétition complète sur PostgreSQL 18, DEBUG désactivé, HTTPS
derrière un mandataire, puis test de charge à 200 compteurs.

### Corrigé
- **Base de données saturée sous charge** : avec les connexions persistantes (`CONN_MAX_AGE=60`)
  sous ASGI, chaque fil gardait sa connexion ouverte. Résultat à 200 compteurs : « too many clients »,
  62 % des mesures refusées (503), connexions jamais rendues après la charge. Remplacé par le pool
  psycopg borné (`DATABASE_POOL_MAX_SIZE`, 10 par processus) : 0 erreur.
- **Débit insuffisant** : un seul processus Daphne traitait 23 mesures/s, alors que 200 compteurs
  à 5 s en demandent 40. Le serveur de production devient uvicorn avec `WEB_CONCURRENCY`
  processus (4 par défaut). Mesuré : 53 mesures/s en rafale ; en charge réelle (200 compteurs et
  20 tableaux de bord, 40 s), 1 601 mesures sans erreur.
- **WebSocket anonymes acceptés** : aucune donnée n'était transmise, mais chaque connexion
  occupait le serveur. Sans jeton d'accès valide, la poignée de main est désormais refusée.
- **Dépendances vulnérables** :
  - Python : `cryptography` 51.0.1, `PyJWT` 2.15.1, `djangorestframework` 3.18.3 ;
    `daphne` (twisted, autobahn, pyopenssl) n'est plus installé en production.
    `pip-audit` : aucune faille connue.
  - Navigateur : `@trpc` 11.8, `dompurify`, `mermaid`, `katex`, `lodash`, `mdast-util-to-hast`
    forcés en versions corrigées. `pnpm audit --prod` : plus aucune faille sur ce qui part dans
    le navigateur.

### Modifié
- Historique de consommation sur 7 ou 30 jours : relu au plus une fois par minute, au lieu
  d'une fois par mesure. Pour 30 jours de mesures, l'agrégation prend environ 0,9 s.
- Nouveaux contrôles de déploiement :
  - `energy.E007` : plusieurs processus sans Redis. Les verrouillages et le temps réel ne
    seraient pas partagés entre processus.
  - `energy.W006` : processus × pool au-delà de `max_connections`.

## [1.3.0] — 2026-12-05

### Modifié
- **Accueil : photos du bandeau nettes et claires.** Cinq photos en haute définition (≥ 2048 px,
  version 1280 px chargée sur téléphone) : prise d'eau de Matebe, Goma et le lac Kivu, pylône
  en forêt, paysage du Virunga, coucher de soleil sur le lac Kivu. Photo affichée à 100 % (au
  lieu de 60 % sous un voile sombre) ; voile foncé seulement sous le texte.
- Section « Impact » : les deux images floues (588 et 560 px) remplacées.
- Plus aucun emoji dans l'interface : salut de l'espace revendeur et page de retour du
  paiement par carte utilisent des icônes Lucide (comme tout le reste de l'interface).
- Crédits des photos sous licence libre (Wikimedia Commons) dans le pied de page et
  `client/public/img/CREDITS.md`.

- **Graphiques animés en direct** : anneaux, courbe 24 h, barres de la semaine et mini-courbes
  glissent de l'ancienne valeur à la nouvelle à chaque mesure du compteur (0,6 s ; aucune
  animation si le système demande moins de mouvement). Les textes gardent la valeur exacte.
- Carte « compteur » de la page publique marquée « Exemple » (illustration, pas une mesure).

### Corrigé
- Téléphone : le dernier point du carrousel dépassait de l'écran.
- **Les graphiques de la page Historique restaient figés** : la série n'était lue qu'au
  changement de période. Elle est relue à chaque nouvelle mesure, sans « Chargement… ».

Aucune migration ni variable d'environnement nouvelle : mise à jour depuis 1.2.x sans
opération sur la base.

## [1.2.1] — 2026-12-05

### Corrigé
- Tableau de bord : juste après une demande, `relay_desired` gardait l'ancien état jusqu'à la
  mesure suivante du compteur (contradictoire avec `relay_reason`) ; il est calculé à l'instant.
  Trouvé par un essai réel (serveur + simulateur, coupure puis rétablissement).

Aucune migration ni variable d'environnement nouvelle : mise à jour depuis 1.2.0 sans
opération sur la base.

## [1.2.0] — 2026-12-05

### Ajouté
- **Commandes de relais complètes** (`energy/relay_commands.py`, migration 0026) :
  - identifiant unique (UUID) transmis au compteur et rappelé dans ses accusés (l'ancien
    identifiant numérique reste accepté pour les firmwares installés) ;
  - idempotence : en-tête `Idempotency-Key` (même clé → même commande, 200 ; autre état → 422),
    double clic sans clé sans doublon ; l'interface envoie une clé par demande ;
  - statuts en attente, envoyée, reçue (nouvel accusé `command_received`), exécutée, échouée,
    expirée (24 h, alerte `COMMANDE_EXPIREE`, aussi par `alert_sweep`), remplacée ;
  - historique : chaque opération datée dans `RelayCommandEvent` (reconstitué pour les
    commandes existantes), `GET /api/relay/commands/`, panneau « Historique des commandes »,
    lecture seule dans `/gestion/` ;
  - tableau de bord : statut de la commande en cours, avertissement si la dernière a échoué
    ou expiré (`last_relay_command`).
- **Couper / rétablir le courant revu** :
  - le bandeau « Mon compteur » ouvre directement la confirmation (il menait seulement à une
    autre page) ; bouton bloqué pendant qu'une commande est en cours ;
  - l'état affiché est l'état **mesuré** par le compteur ; l'état voulu et sa raison sont
    fournis à part (`relay_desired`, `relay_reason` : `SOLDE_EPUISE` / `ISOLEMENT_ABONNE`),
    avec « Coupure en cours » / « Rétablissement en cours » tant que le compteur n'a pas agi ;
  - fenêtre de confirmation explicite (effet, solde préservé, compteur hors ligne → 24 h) et
    erreurs affichées dans la fenêtre ;
  - protection du relais : au plus 6 nouvelles commandes par heure et par compteur (429) ;
    un renvoi idempotent ne compte pas.

### Corrigé
- Une coupure demandée pendant que le compteur était injoignable n'est plus imposée à son
  retour des jours plus tard : elle expire, et la règle du relais l'ignore.
- Titres lisibles pour les alertes « Communication rétablie » et « Commande non exécutée ».
- Le tableau de bord affichait « Coupé » dès la demande, avant que le compteur n'ait coupé (il
  montrait l'état voulu, pas l'état réel).
- Le sens de la demande suivante était déduit de l'état affiché : pendant une coupure en
  cours, l'abonné se voyait proposer une seconde coupure au lieu du rétablissement.
- « Rétablir le courant » restait proposé avec un crédit épuisé (refusé ensuite par le serveur).
- Une coupure **échouée** restait imposée au compteur par un ordre automatique, alors que
  l'abonné venait d'être prévenu de l'échec.

### Compatibilité
- `command_id` envoyé au compteur devient un UUID (36 caractères, accusés ≤ 40 acceptés) ;
  l'API rend `id` = UUID et `number` = ancien identifiant numérique.
- Une seule commande « en cours » (en attente, envoyée ou reçue) par compteur : contrainte
  `uniq_relay_active_per_meter` (remplace `uniq_relay_pending_per_meter`).

## [1.1.1] — 2026-12-05

### Vérifié
- **PostgreSQL** (18.4, instance d'essai) : les 298 tests backend, puis la répétition de
  production complète — migrations 0001–0025 sur base vide, `purge_demo`, `check --deploy`
  sans erreur, 18/18 contrôles HTTP, simulateur, `alert_sweep`, `backup_db` par `pg_dump`,
  perte simulée puis `restore_db --confirm` (données retrouvées), redémarrage sain.

### Ajouté
- `DJANGO_TEST_DATABASE_URL` : toute la suite de tests sur une vraie base PostgreSQL
  (procédure dans `docs/TESTS.md`).

### Corrigé
- **Publication d'un avis de coupure impossible sur PostgreSQL** (503) : verrou
  `select_for_update` sur la jointure externe du secteur facultatif ; verrou limité à l'avis.
- Inscription d'un abonné : le verrou ne bloque plus la ligne du secteur.
- Deux tests supposaient SQLite (nom du fichier de sauvegarde, contrôle E005).
- Procédure de retour arrière (`docs/EXPLOITATION.md`) : la commande qui trouve la dernière
  migration d'une version ne fonctionnait pas sur une étiquette annotée, et l'exemple
  indiquait 0022 au lieu de 0025 pour `v1.1.0` (trois migrations de trop auraient été défaites).

Aucune migration ni variable d'environnement nouvelle : mise à jour depuis 1.1.0 sans
opération sur la base.

## [1.1.0] — 2026-12-04

### Ajouté
- **Communication IoT fiable** : battement de cœur (`last_seen_at`), détection hors ligne sans
  trafic, suivi des commandes de relais (accusés par identifiant, échec après 3 envois),
  recalage d'horloge du compteur, clé HMAC propre à chaque compteur (`provision_meter_key`).
- **Paiements** : PawaPay v2 pour le mobile money (Airtel, Orange, M-Pesa), Flutterwave
  pour la carte bancaire, vérification serveur à serveur avant tout crédit.
- **Interface** : page d'accueil refaite (fonctionnement, paiements, aperçu du tableau de
  bord, revendeurs), connexion abonné et espace revendeur redessinés, bandeau « Mon compteur »
  (solde, autonomie, état du courant, recharge en un geste).
- **Performance** : séries de consommation agrégées par la base, pagination bornée des
  listes, envois aux prestataires en arrière-plan.
- **Hébergement** : reverse-proxy HTTPS Caddy (certificat Let's Encrypt automatique), port
  applicatif fermé, journaux Docker bornés, Redis contrôlé par `/api/health/`, contrôles
  `check --deploy` E005/E006/W002–W005, images versionnées (`VSE_VERSION`).
- **Tests** : communication réelle compteur ↔ serveur par HTTP, parcours de paiement
  complets, configuration de production, migrations réversibles ; lanceur par catégorie
  `backend/run_tests.py`.
- **Documentation** : dossier `docs/` (installation, exploitation, guide utilisateur,
  secrets, architecture, tests) et ce fichier.

- **Paiement en FC ou en US$**, au choix de l'abonné (mobile money dans la devise choisie ;
  carte toujours débitée en US$). Limites de chaque réseau par devise vérifiées avant
  l'appel à l'opérateur. Chaque recharge garde le montant **choisi** et le montant
  **confirmé** par le prestataire (migration 0023), affichés dans l'historique et le reçu.
- **Message « paiement reçu »** (e-mail, SMS, WhatsApp) après chaque paiement confirmé, avec
  un **code de secours** lié à la recharge (migration 0024) : à saisir au clavier en cas de
  coupure réseau ; un seul des deux chemins (automatique ou clavier) crédite le compteur.
- Tests « montant choisi = montant demandé au prestataire = énergie créditée » (serveur et
  interface), après le signalement d'une recharge de 5 000 FC créditée 8 kWh : PawaPay
  confirme qu'un dépôt de 20 000 CDF avait été demandé ; aucun chemin du code ne modifie
  le montant.

### Corrigé
- Le contrôle de santé Docker recevait 400 en production (hôte `127.0.0.1` refusé).
- Une alerte « Compteur injoignable » périmée restait affichée à côté d'un compteur en ligne.
- Paiement PawaPay refusé faute de `customerMessage` (API v2).
- **Le conteneur de production ne démarrait pas** : `config/asgi.py` importait les modèles
  avant d'initialiser Django (masqué en développement par `manage.py runserver`).
- **Compte de démonstration ALFAJIRI conservé en production** : créé par les migrations
  avant l'existence de `is_demo`, il n'était ni supprimé par `purge_demo` ni signalé par
  `energy.E001` (migration 0025).
- `psycopg[binary]` 3.2.3 ne s'installait pas avec Python 3.13+ : passé en 3.2.13.
- `check --deploy` annonçait des « paiements en mode test » sans aucune clé configurée :
  nouvel avertissement `energy.W005` (aucun moyen de paiement), `W004` réservé aux
  prestataires configurés en mode test.
- docker-compose : balayage des alertes et sauvegardes démarrés seulement après les
  migrations (service `app` sain).

### Non vérifié
- **PostgreSQL** (base de production) : migrations, contraintes et sauvegardes `pg_dump`
  jamais exécutées sur un vrai serveur ; tests et répétition de production sur SQLite.
- Construction réelle de l'image Docker (Docker absent du poste de développement).

## [1.0.0] — 2026-12-03

Première version complète (commits `84ea3dc`, `346a11e`, `94f19ff`).

### Ajouté
- Espaces abonné, revendeur et administrateur ; comptes abonnés par code compteur + code
  secret ; revendeurs vérifiés par l'administrateur.
- Télémétrie signée HMAC, store & forward, crédits livrés « au moins une fois » avec accusés.
- Alertes de crédit dégressives (15/10/5/3/1 %), notifications e-mail, SMS et WhatsApp.
- Base de données contrainte (CHECK, UNIQUE partiels), sauvegardes vérifiées
  (`backup_db` / `restore_db`).
- Sécurité : clé des tokens séparée de la clé IoT, verrouillage après 5 erreurs, CSP stricte,
  HTTPS obligatoire en production.
