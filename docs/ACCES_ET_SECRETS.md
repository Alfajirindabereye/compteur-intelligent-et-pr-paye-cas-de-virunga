# Identifiants, accès et secrets

Règle générale : **un secret ne voyage jamais en clair** (ni e-mail, ni WhatsApp, ni SMS,
ni capture d'écran, ni fichier texte, ni Git). Il vit dans un gestionnaire de mots de passe
et sur le serveur, dans un fichier `.env` lisible par son seul propriétaire (`chmod 600`).

## 1. Inventaire

| Secret | Où il vit | Qui le détient | Effet d'une fuite | Rotation |
| --- | --- | --- | --- | --- |
| Compte(s) administrateur (`createsuperuser`) | base (haché) | administrateurs nommés | contrôle complet de la plateforme | à la remise, puis chaque année |
| Accès SSH au serveur | clé privée de l'exploitant | exploitant | contrôle du serveur | au départ d'une personne |
| `POSTGRES_PASSWORD` | `.env` (racine) | exploitant | accès direct à la base | à la remise |
| `DJANGO_SECRET_KEY` | `backend/.env` | exploitant | falsification de sessions | à la remise (déconnecte tout le monde) |
| `VIRUNGA_TOKEN_SECRET` | `backend/.env` | exploitant | fabrication de tokens de recharge | à la remise |
| `VIRUNGA_IOT_HMAC_SECRET` | `backend/.env` + firmware | exploitant, atelier compteurs | télémétrie usurpée | remplacée par des clés propres (`provision_meter_key`) |
| Clé propre d'un compteur | base + firmware de CE compteur | atelier compteurs | usurpation de ce seul compteur | au remplacement du boîtier |
| `PAWAPAY_API_TOKEN` | `backend/.env` | exploitant | ouverture de paiements | à la remise, tableau de bord PawaPay |
| `FLUTTERWAVE_SECRET_KEY`, `FLW_SECRET_HASH` | `backend/.env` | exploitant | paiements, faux webhooks | à la remise, tableau de bord Flutterwave |
| Twilio, Meta WhatsApp, mot de passe d'application Gmail | `backend/.env` | exploitant | envois au nom de la plateforme, frais | à la remise |
| `DEEPSEEK_API_KEY` | `backend/.env` | exploitant | consommation facturée (coût estimé du mois visible dans `/admin`, limite `ASSISTANT_DAILY_LIMIT` par personne) | à la remise |
| Code secret d'un abonné ou d'un revendeur | base (haché PBKDF2) | la personne seule | accès à son espace | par la personne, en agence |

Aucun de ces secrets ne figure dans le code ni dans l'historique Git : `.env` est ignoré,
et `check --deploy` refuse une clé IoT réutilisée ailleurs.

## 2. Remise des accès (passation)

À faire en présence des deux parties ou par un canal chiffré de bout en bout.

1. **Préparer** un coffre partagé dans un gestionnaire de mots de passe (Bitwarden,
   1Password, KeePassXC) au nom de l'organisation, et non d'une personne.
2. **Régénérer** au moment de la remise les secrets générés localement (Django, tokens,
   PostgreSQL), plutôt que de transmettre ceux qui ont servi au développement :

   ```bash
   python3 -c "import secrets;print(secrets.token_urlsafe(48))"
   ```

3. **Transmettre** par le coffre partagé uniquement. Si un secret doit être dicté (rare), le
   couper en deux moitiés envoyées par deux canaux différents (ex. la moitié par
   téléphone, l'autre par le coffre).
4. **Comptes administrateur** : créer un compte nominatif par personne (jamais de compte
   partagé « admin »), avec un mot de passe provisoire que la personne change à sa première
   connexion (back-office `ADMIN_URL_PATH` → Changer le mot de passe).
5. **Clés des prestataires** (PawaPay, Flutterwave, Twilio, Meta, Gmail) : transférer la
   **propriété du compte** à l'organisation (invitation d'un membre puis retrait de
   l'ancien), puis régénérer les clés dans chaque tableau de bord.
6. **Fermer les anciens accès** : retirer la clé SSH et les comptes de la personne qui part,
   supprimer toute copie locale (fichiers texte, captures, brouillons).
7. **Consigner** la remise (date, qui a reçu quoi, secrets régénérés) dans un registre
   tenu par le responsable, sans y écrire les secrets eux-mêmes.

## 3. En cas de fuite ou de doute

1. Régénérer le secret concerné (tableau ci-dessus) et mettre à jour `backend/.env`, puis
   `docker compose up -d`.
2. `DJANGO_SECRET_KEY` régénérée : toutes les sessions sont fermées, ce qui est voulu.
3. Clé de paiement : vérifier les transactions récentes dans le tableau de bord du
   prestataire.
4. Compte administrateur : changer le mot de passe, contrôler dans le back-office les
   journaux d'envoi, les tokens manuels et les dernières recharges.

## 4. Accès administrateur discret

Un seul lien discret mène à la connexion du personnel : « Espace personnel », en petit et en
gris dans le pied de page de l'accueil, après la mention « Projet académique… ». Il ouvre
`/connexion?espace=personnel`. Après connexion, le **serveur** répond où aller (personnel :
`/admin` ; autre compte : `/`). L'adresse du back-office Django n'apparaît ni dans le HTML, ni
dans le JavaScript, ni dans les réponses de l'API : elle se tape toujours à la main.
`/admin` est une route protégée : sans session, retour à `/connexion?espace=personnel&suivant=/admin`.

| Espace | Adresse | Qui |
| --- | --- | --- |
| Abonné | `/` | abonnés (nom, prénom, code secret) |
| Revendeur | `/revendeur` (lien en pied de page, « Espace professionnel ») | revendeurs agréés |
| Administration | `/admin` | comptes `is_staff` |
| Back-office Django | `ADMIN_URL_PATH` (défaut `/gestion/`) | comptes `is_staff` |

**Choisir l'adresse du back-office** : dans `backend/.env`, ajouter une ligne
`ADMIN_URL_PATH=/<chemin>/`, par exemple générée par
`python -c "import secrets; print('/exploitation-' + secrets.token_hex(4) + '/')"`, puis
redémarrer. Lettres, chiffres, `-`, `_` et `/` seulement ; `/api/`, `/ws/`, `/static/`,
`/admin/` et `/revendeur/` sont refusés au démarrage. Sans la ligne, l'adresse reste
`/gestion/`. Communiquer la valeur par le coffre, comme un secret.

Protections en place :

- 5 mots de passe faux → compte bloqué 15 minutes (API et back-office, même compteur,
  partagé entre processus par Redis) ; limite de débit par adresse IP en plus ;
- un seul message d'échec, « Identifiants incorrects. », quelle que soit la cause (compte
  inconnu, mot de passe faux) ; un bon mot de passe d'un compte non administrateur ne donne
  aucun jeton et renvoie vers l'accueil ;
- jeton d'accès gardé en mémoire de la page (jamais localStorage ni sessionStorage) ; une
  page rechargée en redemande un par le cookie HTTP-only de session `vse_admin_refresh`
  (Secure en HTTPS, SameSite=Lax, fermé avec le navigateur, 12 h au plus) ; la déconnexion
  révoque la session en base ;
- `X-Robots-Tag: noindex, nofollow` sur `/admin`, le back-office et l'API ; `robots.txt` et
  `sitemap.xml` ne citent que `/` et `/revendeur` (y écrire l'adresse secrète la révélerait) ;
- déconnexion après 30 minutes d'inactivité (back-office : `ADMIN_IDLE_SECONDS`, session
  prolongée à chaque page ; `/admin` : minuteur dans le navigateur) ;
- comptes administrateur nominatifs, distincts des comptes abonné et revendeur (jeton
  `domain_role` propre à chaque espace).

**À prévoir** : double authentification (code TOTP d'une application comme Google
Authenticator) pour les comptes administrateur. Elle demande une nouvelle dépendance
(`django-otp`) et une migration : elle n'a pas été ajoutée sans validation.

## 5. Comptes abonnés et revendeurs

- Code secret de 8 caractères, haché (hacheur de Django), jamais stocké ni renvoyé en clair.
- Connexion refusée : toujours « Identifiants incorrects. », sans nombre d'essais restants ;
  5 échecs bloquent 15 minutes, **y compris pour un nom inconnu** (compteur dans le cache),
  pour que la réponse ne révèle pas si un compte existe.
- « Se souvenir de moi » décoché par défaut : cookie HTTP-only de session (`vse_refresh`,
  `vse_reseller_refresh`) ; coché : 30 jours. Le jeton d'accès reste en mémoire de la page.
- Chaque connexion révoque la session déjà présente dans le navigateur ; la déconnexion
  révoque la session en base.
- « Code oublié » : `POST /api/auth/subscriber/code-oublie/` (réponse identique dans tous les
  cas), lien signé avec `SECRET_KEY`, valable 30 minutes, inutilisable dès que le code change ;
  envoyé seulement à l'e-mail et au Telegram déjà enregistrés. Adresse du lien :
  `VSE_PUBLIC_URL` (sinon `https://VSE_DOMAIN`, sinon l'adresse de la requête).
- Comptes de démonstration : `manage.py creer_demo` (code saisi ou variable d'environnement),
  jamais de code écrit dans le dépôt ; `purge_demo` avant la mise en ligne.

## 6. Postes de développement

- Ne jamais copier les valeurs de production sur un poste de développement : utiliser des
  clés de test (bac à sable PawaPay, `FLWSECK_TEST-…`).
- Les fichiers d'identifiants personnels (ex. un `identifiant.txt` de travail) n'ont rien à
  faire dans le dossier du projet : les ranger dans le gestionnaire de mots de passe puis
  les supprimer.
- Ne jamais coller une clé ou un jeton dans une conversation, un ticket ou une capture.
