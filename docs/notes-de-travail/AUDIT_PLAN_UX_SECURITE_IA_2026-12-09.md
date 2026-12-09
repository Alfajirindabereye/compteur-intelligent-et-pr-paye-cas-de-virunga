# Audit et plan : sécurité, consommation, interface, IA (9 décembre 2026)

Branche `ux-securite-ia`, créée depuis `main` (`904e0af`, CI verte : 6 jobs sur 6).
Rien n'est codé avant l'accord. Ordre prévu : C → A → B → D, un commit par lot.

## Chantier C — Sécurité

### Le « bouton qui connecte sans mot de passe »

Ce n'est pas une porte dérobée côté serveur, mais l'effet voulu de « Rester connecté » :

| Constat | Où | Gravité |
| --- | --- | --- |
| « Rester connecté » est **coché par défaut** : sans y penser, l'abonné garde 30 jours un cookie `vse_refresh` (HttpOnly). Ensuite, « Espace Abonné » / « Accéder à mon compteur » rouvrent le compte sans code, sur ce navigateur. | `SubscriberAuthDialog.tsx` (`remember` vrai par défaut), `Home.tsx` `openSubscriberSpace` | **Haute** sur un ordinateur partagé |
| Aperçu `?ui=dashboard` : tableau de bord rempli de fausses données (« Amani Kambale »), sans serveur. Présent **seulement en développement** (`import.meta.env.DEV`), absent du build de production, n'ouvre aucun vrai compte. | `Home.tsx` | Faible (à retirer quand même) |
| Nom et prénom mémorisés (jamais le code) dans `localStorage`. | `djangoEnergy.ts` | Faible (pratique, à garder) |
| Jeton d'accès (8 h) dans `sessionStorage`. | `djangoEnergy.ts` | Moyenne (lisible par un script injecté) |

Aucun bouton « démo », aucune route `demo-login` / `auto-login`, aucun champ pré-rempli avec
un code. Codes de démonstration en dur : `Vse@2026` et `Rev#2026` dans la **migration 0014**
(elle les crée à chaque `migrate`) et dans les tests.

### Ce qui existe déjà

- DRF : `IsAuthenticated` par défaut ; publics : santé, connexion / inscription / rafraîchissement
  / déconnexion (abonné, revendeur, admin), télémétrie signée HMAC, webhooks et retours de
  paiement, lecture des actualités. Conforme à la liste demandée.
- WebSocket : connexion refusée sans jeton valable (code 4401).
- Contrôle d'accès par objet : toutes les vues abonné passent par `require_subscriber_meter`
  (le compteur vient du jeton, jamais de l'adresse) ; reçus vérifiés par propriétaire ;
  revendeur limité à ses ventes. Pas de test IDOR systématique.
- Blocage après 5 échecs pendant 15 min : abonné, revendeur et administrateur.
- En-têtes : CSP stricte, X-Frame-Options, nosniff, Referrer-Policy, HSTS en production.
- Bundle : aucun secret (seulement `VITE_APP_ID` / `VITE_OAUTH_PORTAL_URL`, restes du modèle, non secrets).
- Pas de « mot de passe oublié » : l'écran dit « Code oublié ? Rendez-vous chez un agent ».

### Plan C

1. Case « Se souvenir de moi » **décochée par défaut** (cochée : 30 jours ; sinon fin avec le navigateur).
2. Retirer l'aperçu `?ui=` ; créer les comptes de démo par `manage.py creer_demo` (code demandé
   ou fourni en option), et **retirer les codes de la migration 0014** (elle ne fera plus rien
   pour les nouvelles bases ; les bases existantes gardent leurs comptes).
3. Jeton d'accès **en mémoire seulement** (plus de `sessionStorage`) ; le cookie HttpOnly
   `vse_refresh` reste le seul porteur de session (SameSite=Lax, Secure en production).
4. Vrai `<form>`, `autocomplete="username"` / `current-password` / `new-password`, bouton œil (déjà là).
5. Message neutre « Identifiants incorrects. » pour abonné et revendeur ; nouvelle session à
   chaque connexion (ancien jeton de rafraîchissement révoqué) ; déconnexion qui révoque.
6. « Code oublié » par e-mail : lien à usage unique, valable 30 min (seulement si l'abonné a un
   e-mail ; sinon l'agent, comme aujourd'hui).
7. Route protégée côté React : `/admin` sans session → connexion, puis retour à la page demandée.
8. Lien gris « Espace personnel » en pied de page → `/connexion?espace=personnel` : un compte
   staff va à `/admin`, un autre compte à son tableau de bord. `ADMIN_URL_PATH` jamais dans le HTML/JS.
9. `check --deploy` et corrections possibles.
10. Tests : accès anonyme route par route, IDOR (A demande les données de B → 403/404), absence
    d'accès sans code, durée de session, blocage, messages neutres.

## Chantier A — Consommation

Cause trouvée : `firmware/wokwi/diagram.json` règle la puce PZEM sur **acceleration = 600**.
Avec fer + télévision + ampoule (2,25 kW), cela fait ≈ 22 kWh par minute : 32 kWh disparaissent
en moins de 2 minutes. Le multiplicateur ne tient pas compte de la puissance réelle.

Plan :
1. Puce PZEM : attribut `profil` (Réel, Lent 0,5 kWh/min, **Démo 1 kWh/min par défaut**,
   Rapide 2 kWh/min) ; facteur = débit cible × 60 / P(kW), plafonné à ×600 ; P = 0 → rien.
   Puissance, tension et courant restent réels (P ≤ U·I) ; seule l'énergie est accélérée.
2. Au plus 0,25 kWh par mesure de 15 s ; le curseur 0–20 A ne change plus le débit en Démo.
3. Serveur : **au plus une alerte de seuil par mesure** (la suivante à la mesure d'après).
4. Application : solde interpolé sur 600 ms, 2 décimales, jauge animée.
5. LCD : solde avec 3 décimales (déjà le cas : `Solde%8.3fkWh`), à vérifier à l'écran.

Durées prévues en mode Démo (1 kWh/min) :

| Recharge | Durée jusqu'à 0 | 15 % → 10 % → 5 % → 3 % → 1 % (écart entre deux alertes) |
| --- | --- | --- |
| 5 kWh | ≈ 5 min | 15 s, 15 s, 6 s, 6 s (une alerte par mesure, au pire décalée d'une mesure) |
| 10 kWh | ≈ 10 min | 30 s, 30 s, 12 s, 12 s |
| 20 kWh | ≈ 20 min | 60 s, 60 s, 24 s, 24 s |

Fichiers Wokwi à recopier (liste exacte donnée à la livraison) : `pzem-004t.chip.c`,
`pzem-004t.chip.json`, `diagram.json` (attribut `profil`), et les fichiers du compteur
modifiés ; jamais `config_compteur.h`.

## Chantier B — Interface

Déjà en place depuis le design propre : palette, focus visible, squelettes, apparition au
défilement (CSS), confirmation des actions, 4 tailles de texte. À faire : jetons de durée,
appui et survol des boutons, ripple discret et reflet unique sur le bouton principal seul,
élévation des cartes, soulignement animé du menu, diaporama en fondu 800 ms + Ken Burns ≤ 1,05
+ pause au survol, conversion des photos en **WebP** (Pillow du système, aucune dépendance du
projet), toasts qui se ferment seuls, ton local (« Karibu », « Asante ! »), SVG originaux si
besoin. Aucun téléchargement d'image.

Images d'origine externe à faire autoriser (liste complète à la livraison) : celles de
`image/` venant de sites tiers (Virunga Energies, WWF, Shutterstock, etc.) et les deux photos
Wikimedia (licences CC, déjà créditées).

## Chantier D — IA

Existant : `services.assistant_answer` (moteur de règles, sans réseau) puis DeepSeek
(`deepseek_chat`, API compatible OpenAI appelée par `urllib`, clé `DEEPSEEK_API_KEY` dans
`.env`, limite 20 requêtes/min). Le contexte du compteur est injecté dans le prompt ; pas
d'outils, pas de fiches séparées, pas d'évaluation chiffrée. Côté admin : rédaction d'avis de
coupure par IA (relus avant publication).

Plan :
1. Fiches de connaissances (recharge, codes 20 chiffres, alertes, coupure, tarifs, hors ligne, contacts).
2. Outils en lecture seule, limités au compteur du jeton : solde_actuel, consommation_recente,
   alertes_recentes, historique_paiements, estimer_jours_restants, expliquer_ma_facture.
3. Garde-fous : vouvoiement, hors sujet refusé, injections ignorées, jamais les données d'autrui.
4. `manage.py eval_assistant` : 45 questions (dont pièges), score avant / après.
5. Mode secours par mots-clés sur les fiches.
6. Admin (lecture seule) : liste « à vérifier » par gravité, prévision 7 jours (moyenne
   mobile), résumé du jour, questions sur des statistiques prédéfinies, brouillons de messages.
7. Journal sans données personnelles, coût mensuel estimé dans l'admin. Aucune nouvelle dépendance.

## Questions à trancher avant de coder

1. Code secret de 8 caractères : on le garde (au lieu d'un mot de passe Django) ?
2. Jeton d'accès en mémoire seulement : après un rechargement de page, la session revient par le
   cookie si « Se souvenir de moi » était coché ; sinon il faut se reconnecter. D'accord ?
3. « Code oublié » par e-mail seulement pour les abonnés qui ont donné un e-mail ?
4. Nouvelle page `/connexion?espace=personnel` (nouvelle adresse) : d'accord ?
5. Alerte de seuil : une par mesure, au lieu de toutes à la fois quand plusieurs seuils sont
   franchis d'un coup ?
