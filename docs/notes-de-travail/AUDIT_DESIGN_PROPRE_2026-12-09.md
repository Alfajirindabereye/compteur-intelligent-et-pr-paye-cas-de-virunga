# Audit « design propre » du frontend (9 décembre 2026)

Branche : `design-propre`, créée depuis `travail-tfc-decembre-2026` (a5c594a).
La copie de travail était propre (seul `correction.txt`, non suivi, était présent) :
le commit a5c594a sert donc de point de sauvegarde.
Consigne suivie : `correction.txt`, appliqué point par point. L'utilisateur, absent,
a demandé le 9/12 de poursuivre sans attendre son accord, en sautant aucun point.

Méthode : lecture des pages, puis mesures automatiques (grep) sur `client/src/pages`
et `client/src/components/vse`.

## Constat général (toutes pages)

| Thème | Constat mesuré |
|---|---|
| Bibliothèque d'icônes | `lucide-react` 0.453 est déjà présente (SVG). Aucune police d'icônes. Aucune dépendance à ajouter. |
| Emojis | Aucun emoji dans les composants. Un pictogramme Unicode « ● » dans une traduction (`words.home.ts`) et des flèches « → » dans des plages de dates (bandeau d'avis, admin). |
| Accessibilité des icônes | 169 icônes décoratives sans `aria-hidden`. Lucide 0.453 ne l'ajoute pas tout seul. |
| Tailles d'icônes | 7 tailles en usage (12, 14, 16, 20, 24, 28, 32 px) au lieu de 16 / 20 / 24. |
| Couleur des icônes | 19 icônes avec une couleur codée en dur (`text-sky-300`, `text-amber-500`…) au lieu d'hériter du texte. |
| Épaisseur du trait | Trait par défaut de Lucide (2), pas fixé globalement. |
| Tailles de texte | 18 tailles (`text-[9px]` à `text-7xl`, `text-[7rem]`) au lieu de 4. |
| Graisses | 5 graisses (normal, medium, semibold, bold, black) au lieu de 2. |
| Arrondis | 10 variantes (`rounded-md` à `rounded-[2rem]`). |
| Espacements | Nombreux pas de 4 / 12 / 20 / 28 px (`gap-3`, `p-5`, `p-7`, `mt-1.5`…) hors de la grille de 8 px. |
| Palette | Violet dans les indicateurs de l'espace revendeur. Dégradés (11), halos flous animés (`vse-auth-glow`), titre en dégradé arc-en-ciel (`vse-auth-title`), reflet animé (`vse-auth-shine`), ombres fortes (`shadow-lg/xl/2xl`, 23). |
| Rouge | `--destructive` est orange : les erreurs et la coupure ne sont pas en rouge, contrairement à la consigne. Le badge « danger » est orange plein. |
| Boutons principaux | Plusieurs boutons pleins sur un même écran (13 dans `Home.tsx`, 8 dans `RechargePanel`, 6 dans `EnergyPlanPanel`). |
| Formats | `format()` arrondit à « au plus 2 décimales » (20,1 kWh au lieu de 20,10 kWh). Dates tantôt « 09/12/2026 14:35:12 » (avec secondes), tantôt « mardi 9 décembre 14:35 », tantôt « 9 déc. 14:35 ». Montant revendeur en « CDF » au lieu de « FC ». |
| Focus clavier | Seul le contour par défaut des composants shadcn ; liens et boutons faits main sans contour visible homogène. |
| Zone tactile | Boutons d'icône shadcn en 36 × 36 px (`size="icon"`), sous les 44 px demandés sur téléphone. |

## Page par page

### Accueil (public, `/`)
- Menu principal : lien « Espace revendeur » (bureau et menu mobile), à déplacer en pied de page.
- Accroche : deux boutons forts côte à côte (« Accéder à mon compteur » blanc plein et « Devenir revendeur ») ; titre en dégradé arc-en-ciel ; halo flou animé ; tailles 5xl à 7xl.
- Étapes : grand numéro décoratif « 01 » en `text-[7rem]`, pastilles en dégradé.
- Bandeau revendeurs : bouton orange plein (l'orange est réservé aux avertissements), ombre `shadow-2xl`.
- Actualités sans image : vignette en dégradé.
- Pied de page : texte « source » en blanc à 45 % (contraste limite).
- Icônes sans `aria-hidden` (étapes, fonctions, paiements, impact).

### Connexion abonné (`SubscriberAuthDialog`, `AuthShowcase`, `AuthFields`)
- Vitrine : halos flous animés, carte qui flotte, reflet animé, bouton en dégradé avec ombre forte.
- Champs : étiquettes visibles, déjà au-dessus des champs. Le code compteur et les numéros ont un clavier numérique.
- Icônes de champ sans `aria-hidden`.

### Tableau de bord abonné (`Dashboard` dans `Home.tsx`, `AppHeader`, `AppSidebar`)
- Bloc solde : bonne hiérarchie (solde en premier). Le solde en `text-5xl font-black`, l'état du courant indiqué par un point vert ou rouge plus un texte (correct) ; décor en dégradé radial.
- Chargement : simple roue qui tourne, pas de squelette.
- Erreur de chargement : message + « Réessayer » (correct).
- Navigation : « Recharges » avec une icône de flèches circulaires (au lieu de l'éclair) ; « Alertes » avec un triangle (au lieu de la cloche).

### Temps réel (`panel-live`, `panel-compteur`)
- Bouton relais orange plein « Demander l'isolement » alors que le bloc solde a déjà « Couper le courant » : deux libellés pour la même action.
- Pastille relais orange pour « coupé » (la coupure doit être rouge).
- Icônes de 12 et 14 px, couleurs codées en dur.

### Consommation (`ConsumptionBreakdown`, `panel-charts`, prévision)
- Chargement de période : roue + texte, pas de squelette.
- Erreur de période : état vide sans bouton « Réessayer ».
- « Total » non traduit ; « ~3,2 j » abrégé.

### Recharges et paiement (`RechargePanel`)
- 8 boutons pleins : choix du moyen de paiement et validation au même niveau visuel.
- Vocabulaire : « Achat de crédit », « Acheter un token chez un revendeur », à remplacer par « Recharger ».

### Factures (`TransactionsPanel`)
- Dates sans heure ; montants arrondis « au plus » 2 décimales.

### Alertes (`panel-alertes`, cloche de l'en-tête)
- Alertes critiques en bordure rouge (correct), mais l'icône d'alerte est la même pour les avertissements et les erreurs.
- Heure seule (sans date) dans la liste ; date complète avec secondes dans la cloche.

### Appareils (`DevicesPanel`)
- Badge « ERREUR » en orange plein.

### Paramètres (`NotificationsPanel`, budget, programme d'énergie)
- 6 boutons pleins dans `EnergyPlanPanel`.

### Espace revendeur (`/revendeur`)
- Indicateurs en violet ; ombres fortes ; dégradés ; 4 boutons pleins.
- Montants au format « CDF ».

### Administration React (`/admin`) et back-office Django (`/gestion/`)
Voir la section suivante.

## Mentions de l'administration visibles

| Endroit | Constat |
|---|---|
| Menu, pied de page, connexion abonné et revendeur | Aucun lien vers `/admin` ni `/gestion/`. |
| Messages d'erreur | `/api/auth/admin/login/` répond « Identifiants administrateur invalides. » : le mot « administrateur » est inutile. Le blocage répond « Trop d'essais : compte bloqué 15 minutes. », ce qui laisse croire qu'un compte existe (le blocage s'applique pourtant à n'importe quel nom). |
| Code JavaScript envoyé au navigateur | La page `/admin` (textes « Accès administrateur », « Supervision administrateur », appels `/api/admin/*`) fait partie du paquet principal téléchargé par tous les visiteurs. |
| Back-office Django | Adresse fixe `/gestion/`, codée en dur dans `config/urls.py` et la route de repli. Titre « Virunga Smart Energy — gestion ». |
| robots.txt / sitemap | Aucun des deux : `/robots.txt` renvoie la page d'accueil (repli SPA). Aucune balise `noindex` sur `/admin` ni sur `/gestion/`. |
| Inactivité | `/gestion/` : session de 8 h fixe, sans déconnexion à l'inactivité. `/admin` : jeton de 8 h, sans déconnexion à l'inactivité. |
| Comptes | Administrateurs = utilisateurs Django `is_staff`. Abonnés et revendeurs ont leurs propres tables et un jeton limité à leur rôle (`domain_role`). Déjà séparés. |
| Essais de connexion | 5 échecs → blocage de 15 min, partagé entre `/api/auth/admin/login/` et `/gestion/` (déjà en place). |
| Double authentification | Absente. |
