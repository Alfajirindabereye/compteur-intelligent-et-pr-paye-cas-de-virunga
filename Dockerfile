# --- Étape 1 : construction de l'interface (Vite) ---------------------------
FROM node:22-slim AS frontend
WORKDIR /app
RUN npm install -g corepack@latest && corepack enable
COPY package.json pnpm-lock.yaml ./
COPY patches ./patches
RUN pnpm install --frozen-lockfile
COPY . .
RUN pnpm exec vite build

# --- Étape 2 : image d'exécution (Django + Daphne, sans Node) ---------------
FROM python:3.12-slim AS runtime
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DJANGO_SETTINGS_MODULE=config.settings \
    VIRUNGA_MEDIA_ROOT=/data/media \
    WEB_CONCURRENCY=4
WORKDIR /app/backend

# Client PostgreSQL 16 (même version que le serveur) : pg_dump / pg_restore pour
# les sauvegardes vérifiées (manage.py backup_db / restore_db).
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && install -d /usr/share/postgresql-common/pgdg \
    && curl -fsSL -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc https://www.postgresql.org/media/keys/ACCC4CF8.asc \
    && . /etc/os-release \
    && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt ${VERSION_CODENAME}-pgdg main" > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client-16 \
    && apt-get purge -y curl && apt-get autoremove -y \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ ./
COPY --from=frontend /app/dist/public /app/dist/public
# Styles du back-office /gestion/ (servis par WhiteNoise). Clé factice : construction seulement.
RUN DJANGO_SECRET_KEY=construction-seulement-cle-factice-0123456789abcdef python manage.py collectstatic --noinput

# Utilisateur sans privilèges ; pièces jointes et sauvegardes sur des volumes persistants.
RUN useradd --create-home --uid 10001 vse \
    && mkdir -p /data/media /data/backups \
    && chown -R vse:vse /data /app
USER vse

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health/', timeout=4).status == 200 else 1)"

# uvicorn : WEB_CONCURRENCY processus. Django exécute le code synchrone d'un processus ASGI dans
# un seul fil (un processus = une requête à la fois) : mesuré sur 4 cœurs, 23 mesures/s avec un
# processus Daphne, 53/s avec 4 processus. Dès 2 processus, REDIS_URL est exigé (energy.E007).
# --forwarded-allow-ips '*' : seul Caddy atteint ce conteneur (port 8000 non publié).
CMD ["sh", "-c", "python manage.py migrate --noinput && exec uvicorn config.asgi:application --host 0.0.0.0 --port 8000 --workers ${WEB_CONCURRENCY} --proxy-headers --forwarded-allow-ips '*' --no-access-log"]
