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
    VIRUNGA_MEDIA_ROOT=/data/media
WORKDIR /app/backend

COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ ./
COPY --from=frontend /app/dist/public /app/dist/public

# Utilisateur sans privilèges ; pièces jointes des revendeurs sur un volume persistant.
RUN useradd --create-home --uid 10001 vse \
    && mkdir -p /data/media \
    && chown -R vse:vse /data /app
USER vse

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health/', timeout=4).status == 200 else 1)"

CMD ["sh", "-c", "python manage.py migrate --noinput && exec daphne -b 0.0.0.0 -p 8000 --proxy-headers config.asgi:application"]
