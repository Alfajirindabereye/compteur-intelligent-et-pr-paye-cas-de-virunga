# Installation

Deux cas : un **poste de développement** (Windows, SQLite, sans Docker) et un **serveur de
production** (Linux, Docker, PostgreSQL, HTTPS). Commandes Windows sous la forme
`.venv\Scripts\python` ; sous Linux/macOS, remplacer par `.venv/bin/python`.

## 1. Poste de développement

### Prérequis

| Outil | Version | Vérifier |
| --- | --- | --- |
| Python | 3.11 à 3.14 | `python --version` |
| Node.js | 22 | `node --version` |
| pnpm | 10 | `pnpm --version` (sinon `npm install -g pnpm`) |
| Git | récent | `git --version` |

### Étapes

```bash
git clone https://github.com/Alfajirindabereye/compteur-intelligent-et-pr-paye-cas-de-virunga.git
cd compteur-intelligent-et-pr-paye-cas-de-virunga

# Backend
cd backend
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
copy .env.example .env          # puis renseigner au moins VIRUNGA_IOT_HMAC_SECRET (voir ci-dessous)
.venv\Scripts\python manage.py migrate
cd ..

# Interface
pnpm install
pnpm build                      # produit dist/public, servi par Django sur /
```

Clé IoT de développement (48 caractères aléatoires) à copier dans `backend/.env` :

```bash
python -c "import secrets;print(secrets.token_urlsafe(36))"
```

### Lancer

```bash
cd backend
.venv\Scripts\python manage.py runserver                                  # http://127.0.0.1:8000
.venv\Scripts\python manage.py simulate_meter --meter VSF-DEMO-ALF-001    # 2e terminal : compteur de démo
```

Pour modifier l'interface avec rechargement instantané : `pnpm dev` (3e terminal), qui
relaie `/api` et `/ws` vers Django.

Comptes de démonstration (créés par les migrations **sans code secret**, à supprimer avant
toute mise en ligne avec `purge_demo`) : abonné `ALFAJIRI` / `Ndabereye`, revendeur `KAHINDO` /
`Furaha`. Leur donner un code : `.venv\Scripts\python manage.py creer_demo` (code demandé deux
fois au clavier, sans s'afficher, ou lu dans `VSE_DEMO_CODE_ABONNE` / `VSE_DEMO_CODE_REVENDEUR` ;
jamais écrit dans le code). Une base déjà installée garde ses codes actuels.
Administrateur : `.venv\Scripts\python manage.py createsuperuser`.

### Vérifier l'installation

```bash
cd backend
.venv\Scripts\python run_tests.py            # tous les tests, backend + interface
```

## 2. Serveur de production

### Prérequis

- Un serveur Linux (Ubuntu 24.04 LTS conseillé) : 2 vCPU, 4 Go de RAM, 40 Go de disque.
- Docker Engine et le plugin Compose : <https://docs.docker.com/engine/install/ubuntu/>.
- Un **nom de domaine** (ex. `compteur.exemple.cd`) dont l'enregistrement DNS **A** pointe
  vers l'adresse IP publique du serveur (et **AAAA** si le serveur a une IPv6).
- Pare-feu : ports **22** (SSH), **80** et **443** ouverts ; tout le reste fermé.

  ```bash
  sudo ufw allow OpenSSH && sudo ufw allow 80,443/tcp && sudo ufw allow 443/udp && sudo ufw enable
  ```

- Les comptes prestataires en mode réel : PawaPay (production), Flutterwave (clé `FLWSECK-`
  sans `_TEST`), Twilio / Meta WhatsApp, une boîte d'envoi e-mail.

### Étapes

1. **Récupérer une version stable** (étiquette Git) :

   ```bash
   git clone https://github.com/Alfajirindabereye/compteur-intelligent-et-pr-paye-cas-de-virunga.git vse
   cd vse
   git checkout v1.4.0
   ```

2. **Fichier `.env` à la racine** (lu par docker-compose) :

   ```bash
   cp .env.production.example .env
   nano .env        # POSTGRES_PASSWORD, VSE_DOMAIN, VSE_ACME_EMAIL, VSE_VERSION=v1.4.0
   chmod 600 .env
   ```

3. **Fichier `backend/.env`** (lu par Django) : copier `backend/.env.example` et remplir la
   section PRODUCTION. Le tableau complet des variables est dans
   [EXPLOITATION.md](EXPLOITATION.md#3-variables-denvironnement). Générer chaque clé
   séparément (jamais deux fois la même valeur) :

   ```bash
   cp backend/.env.example backend/.env && chmod 600 backend/.env
   python3 -c "import secrets;print(secrets.token_urlsafe(48))"   # à répéter pour chaque clé
   ```

   Inutile d'y mettre `DJANGO_ALLOWED_HOSTS`, `DJANGO_CSRF_TRUSTED_ORIGINS`, `DJANGO_HTTPS`,
   `DATABASE_URL` ni `REDIS_URL` : docker-compose les déduit de `VSE_DOMAIN`.

> **PostgreSQL** : vérifié sur PostgreSQL 18.4 (tests complets, migrations, sauvegarde et
> restauration). L'image utilise PostgreSQL **16**, pas encore essayé : à la première mise en
> ligne, lancer `docker compose exec backup python manage.py backup_db` et vérifier qu'il
> réussit avant d'ouvrir le service.

4. **Démarrer** :

   ```bash
   docker compose up -d --build
   docker compose ps                # tous les services « running », app « healthy »
   ```

   Au premier démarrage, Caddy obtient le certificat SSL (quelques secondes à une minute).

5. **Supprimer les comptes de démonstration** (leurs codes secrets sont publics) puis créer
   l'administrateur :

   ```bash
   docker compose exec app python manage.py purge_demo --confirm
   docker compose exec app python manage.py createsuperuser
   ```

6. **Contrôles de mise en ligne** — aucune erreur ne doit rester :

   ```bash
   docker compose exec app python manage.py check --deploy
   curl -s https://compteur.exemple.cd/api/health/
   # {"status":"ok","database":"ok","realtime":"ok","version":"1.4.0",...}
   curl -sI http://compteur.exemple.cd | head -3      # 308 vers https://
   ```

7. **Programmer la clé de chaque compteur réel** :
   `docker compose exec app python manage.py provision_meter_key --meter <id>` (voir
   [ACCES_ET_SECRETS.md](ACCES_ET_SECRETS.md)).

8. **Mettre en place la supervision externe et la copie des sauvegardes hors du serveur**
   ([EXPLOITATION.md](EXPLOITATION.md), sections 5 et 6).

### En cas de problème

| Symptôme | Cause probable | Vérifier |
| --- | --- | --- |
| Caddy n'obtient pas de certificat | DNS pas encore propagé, port 80 fermé | `docker compose logs caddy`, `dig +short compteur.exemple.cd` |
| `app` reste « unhealthy » | base indisponible, `DJANGO_SECRET_KEY` absente | `docker compose logs app --tail 50` |
| Page « Bad Request (400) » | domaine différent de `VSE_DOMAIN` | `.env` à la racine |
| Connexion `/gestion/` refusée (CSRF) | origine HTTPS manquante | `check --deploy` (W003) |
| Paiement « ne répond pas » | serveur sans accès Internet / DNS | `docker compose exec app python -c "import socket;print(socket.gethostbyname('api.pawapay.io'))"` |
