# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

Academic final-year project (TFC): a prepaid smart-meter platform modeled on Virunga Energies. No physical meter is needed. A software simulator sends telemetry through the same signed HTTP pipeline that an ESP32 + GSM meter would use. Code, comments, UI strings and docs are in **French**, so keep new code consistent with that. `IMPLEMENTATION_STATUS.md` records what has actually been verified. `todo.md` and `docs/notes-de-travail/` are working notes. User and operations documentation lives in `docs/` (installation, exploitation, user guide, secrets handover, architecture, tests); update it when behaviour changes. Release history: `CHANGELOG.md`; the version lives in `backend/energy/version.py` and must equal `package.json` (tested).

## Commands

Backend (Django, run from `backend/`, venv at `backend/.venv`, Windows paths):

```bash
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py runserver                          # ASGI via daphne: HTTP + WebSocket on :8000
.venv\Scripts\python manage.py simulate_meter --meter VSF-DEMO-ALF-001   # demo meter, telemetry every 5 s
.venv\Scripts\python manage.py alert_sweep                        # periodic credit-threshold sweep (cron / Task Scheduler)
.venv\Scripts\python manage.py purge_demo [--confirm]              # delete is_demo data (public demo secrets) before going live
.venv\Scripts\python manage.py backup_db [--list]                 # verified backup (DB + media, SHA-256 manifest, rotation 14)
.venv\Scripts\python manage.py restore_db --from <dir> [--confirm] # checks hashes, backs up current state, restores
.venv\Scripts\python manage.py purge_sessions [--dry-run]          # delete expired AuthSession rows
.venv\Scripts\python run_tests.py [categorie…] [--coverage]                                  # tests by category (unitaires, api, integration, appareils, securite, hebergement, frontend)
set DJANGO_TESTING=true && .venv\Scripts\python manage.py test energy                          # all backend tests
set DJANGO_TESTING=true && .venv\Scripts\python manage.py test energy.tests_subscriber         # one module
set DJANGO_TESTING=true && .venv\Scripts\python manage.py test energy.tests.SomeTestCase.test_x  # one test
```

`DJANGO_TESTING=true` is required for tests. It switches to an in-memory SQLite DB and disables real notification sends and DeepSeek calls. Add `DJANGO_TEST_DATABASE_URL=postgres://…` to run the same suite on real PostgreSQL (SQLite ignores `select_for_update`; a throwaway instance via `initdb` + `pg_ctl` on port 5433 is described in `docs/TESTS.md`). With `select_related` on a nullable FK, lock with `select_for_update(of=("self",))`.

Frontend (pnpm, repo root):

```bash
pnpm install
pnpm build            # vite build -> dist/public (Django serves it on /) + esbuild of the legacy Node server
pnpm check            # tsc --noEmit
pnpm test             # vitest run (server/** in node env, client/** in jsdom)
pnpm vitest run client/src/lib/meterValidation.test.ts   # single test file
pnpm vitest run -t "test name"                           # single test by name
pnpm format           # prettier
```

For frontend development, run `pnpm dev` alongside Django. Both Vite and the Node dev server proxy `/api` and `/ws` to `VIRUNGA_API_TARGET` (default `http://127.0.0.1:8000`).

## Architecture

**Django is the single source of truth.** Every piece of data the UI shows comes from the `energy` app in `backend/`. The Node/Express/tRPC/Drizzle code in `server/`, `drizzle/` and `client/src/lib/trpc.ts` is legacy from the original project template. It now only runs the dev server and the proxy, and `/api/trpc` is not forwarded to Django. Don't add features there.

Backend layout (`backend/energy/`):
- `views.py`: DRF endpoints (HTTP only: validate with a serializer, call a service, answer). `config/urls.py` lists the routes, and its catch-all `frontend_file` serves `dist/public` for any non-`/api/` and non-`/ws/` path (SPA fallback).
- `permissions.py`: `IsSubscriber`, `IsReseller`, `IsAdministrator`. Declare them in `permission_classes` (never hand-written `is_staff` checks). A token only opens its own role's space (`domain_role` claim, exposed as `request.auth`); the meter / reseller found is cached on the request, so `require_subscriber_meter` / `require_reseller` cost no extra query.
- `serializers.py`: every request body or query string is validated by a serializer (bounds, formats, cross-field rules). `exceptions.py` (DRF `EXCEPTION_HANDLER` + `handler404/500`): every error is JSON with a `detail` (first field message added when missing), the transaction is rolled back, unexpected errors are logged and answered 500 without internal detail, DB errors 503. Never put `{exc}` in a response.
- Domain modules besides `services.py`: `payments.py` (PawaPay mobile money and Flutterwave card calls and settlement; tests patch `energy.payments._http_get_json` / `_http_post_json`), `ingestion.py` (store a reading, apply live state, device reply), `consumption.py` (hourly / daily series and breakdowns). `openapi.py` documents every route for `/api/docs/` from the same serializers; a new view must be added there (drf-spectacular warnings are not silenced).
- Multi-write operations run in `transaction.atomic()`; races are closed with `select_for_update()` on the meter (registration, token sequence, plan limit, broadcast publish) and DB constraints (`uniq_reseller_phone`, meter + token sequence).
- `services.py`: the domain logic, which views should call rather than duplicate. It covers HMAC signing and verification (`sign_body`, `verify_signature`, `meter_secret`), manual or reseller tokens, the relay rule, recharge application and pending credits, credit thresholds and anomaly detection, energy plans, receipt PDFs, the rule-based assistant plus the DeepSeek fallback, and `notify_telemetry_refresh`, which pushes to the WebSocket.
- `notifications.py`: email (SMTP, Gmail by default), SMS (Twilio, number or Messaging Service) and WhatsApp (Meta Cloud API v26.0 first, then Twilio). Business-initiated WhatsApp needs an approved template (`WHATSAPP_TEMPLATE_NAME` / `TWILIO_WHATSAPP_CONTENT_SID`, one `{{1}}` variable, newlines stripped by `template_parameter`). Transient errors (network, 408/429/5xx) are retried; every send is written to `NotificationLog` (admin: `/api/admin/notifications/`). Alerts respect the subscriber's email/WhatsApp opt-outs; tokens and test messages always go out. Resellers are notified on sign-up and on admin decisions (`notify_reseller`). `_post` refuses real calls under tests. `manage.py send_test_notification --phone … --email …` checks real keys and explains provider error codes (`explain_error`). Delivery receipts: `delivery_webhooks.py` (`/api/webhooks/whatsapp/` signed X-Hub-Signature-256 with `WHATSAPP_APP_SECRET`, `/api/webhooks/twilio/status/` signed X-Twilio-Signature) update `NotificationLog.delivery_status`.
- Performance: build consumption series from `consumption.hourly_readings(queryset)` (DB-aggregated, ≤ 2 rows per hour, same result as all rows), never `list(meter.telemetry...)`; use SQL aggregates for spans. Lists that grow without bound go through `pagination.paginate(request, queryset)` (keeps the usual key, adds `pagination`; `?page`, `?page_size` ≤ 200). Provider calls go through `notifications.run_in_background` (bounded pool, `VIRUNGA_BACKGROUND_WORKERS`).
- `consumers.py` / `routing.py`: `/ws/telemetry/?token=<access JWT>`. A subscriber joins only its meter's group (`services.meter_group`), an admin the `telemetry` group, anonymous nobody. The socket only signals "refresh"; clients re-read over HTTP (polling is a fallback only). The channel layer is Redis when `REDIS_URL` is set (production), else `InMemoryChannelLayer` (single process only).
- `authentication.py`: custom JWT. The access token lasts 8 h and the refresh token 30 days (12 h without "Rester connecté"). Each token carries a `domain_role` claim. JWT is the only authentication class (no Django session auth); a token for an unknown username is refused (401), never auto-creates a user. Admin tokens come from `accounts.issue_admin_token`.
- `accounts.py`: subscriber and reseller auth. An account is **created once** with the meter code (20 digits) plus identity (nom, postnom optional, prénom), full address (ville/territoire, quartier, avenue, n° parcelle) and **two WhatsApp numbers** (two household contacts). Later logins use **nom + prénom + 8-character secret code** (letters + digits + a symbol, hashed with Django hashers; `secret_code_problems` is the rule). Homonyms are told apart by their code (`authenticate_by_name`; registration refuses a homonym reusing the same code). 5 wrong codes lock the account for 15 min (also enforced on `/api/payments/initiate/`, which requires `secret_code`). Refresh tokens are stored in `AuthSession` (single use, revoked on logout, refresh token only in the HTTP-only cookie). "Rester connecté" (`remember`, default true) gives a 30-day cookie; unticked gives a session cookie. `Subscriber` is the source of truth for the profile; `sync_meter_identity` is the only writer of `Meter.subscriber_*`. Use `require_subscriber_meter(request)` in subscriber views and `require_reseller(request)` in reseller views. Demo account: nom `ALFAJIRI`, prénom `Ndabereye`, code `Vse@2026` (meter code `16985283225789916672`).
- `resellers.py`: reseller space (`/api/auth/reseller/*`, `/api/reseller/*`, `/api/admin/resellers/*`). Sign-up is multipart (business document required; location photo and GPS optional) and starts `PENDING`. Only `APPROVED` resellers can sell: a sale issues a signed manual token (`services.issue_manual_token`) recorded as `ResellerSale`. Uploads live in the private `MEDIA_ROOT` (`backend/media/`) and are served only to admins. The refresh cookie is `vse_reseller_refresh`. Demo reseller: `KAHINDO` / `Furaha` / `Rev#2026` (approved, `is_demo`).
- `broadcasts.py`: admin outage/maintenance notices (raw input → AI or template draft → admin edits → publish to a sector or the whole network; `/api/admin/broadcasts/*`, subscribers see them in the dashboard snapshot).
- Database: integrity is enforced by the DB itself (CHECK on enums/ranges/cross-field rules, partial UNIQUE, composite indexes in migrations 0020/0021). Financial history (`Recharge`, `ManualToken`, `ResellerSale`) uses PROTECT; `NotificationLog` uses SET_NULL; telemetry CASCADEs. Keep constraints portable (no `__regex` in CheckConstraint: SQLite has no REGEXP). Avoid `__date` filters on indexed datetimes (use `consumption.local_day_start` ranges). SQLite dev runs WAL + `transaction_mode=IMMEDIATE`. Never edit an applied migration.
- `backups.py` + `backup_db` / `restore_db`: consistent SQLite online backup or `pg_dump --snapshot`, row counts taken from the same snapshot, `manifest.json` with SHA-256; docker-compose `backup` service runs daily.
- `admin.py`: Django back-office at `/gestion/` (staff only; `/admin` is the React admin). Reference data editable, history read-only, meter balance never editable. Static files via WhiteNoise.
- `security.py`: `LockoutModelBackend` (5 wrong admin passwords → 15 min lock, shared by `/api/auth/admin/login/` (429) and `/gestion/`), `SecurityHeadersMiddleware` (strict CSP `script-src 'self'`: never add inline scripts to `client/index.html`, use a file in `client/public/`; Permissions-Policy; `no-store` on `/api/`). Recharge tokens are signed with `VIRUNGA_TOKEN_SECRET` or a key derived from `SECRET_KEY`, never the IoT key that ships in meters. Deploy checks `energy.E002` (HTTPS required), `E003` (IoT key reused), `E004` (IoT key < 32 chars). Production renders JSON only; `/api/docs/` needs `DJANGO_API_DOCS=true` in production.
- `health.py`: `/api/health/` (app + DB, used by the Docker healthcheck). `checks.py`: deploy check `energy.E001` fails while `is_demo` data exists.
- `management/commands/`: `simulate_meter` (store & forward via `device_storage.py`: persistent queue + local state under `backend/var/meters/`, batch resend, exponential backoff; `--outage-start/--outage-duration` simulate a network cut), `alert_sweep`, `purge_demo`.

Key domain invariants (see README "Fonctionnement"):
- **Telemetry** goes to `POST /api/iot/telemetry`, signed with HMAC-SHA256 over the **exact raw request bytes** in `X-Virunga-Signature` (`Meter.hmac_secret` if set, else `VIRUNGA_IOT_HMAC_SECRET`; without a key every request gets 401). Sign with `services.sign_body(body)`. Validation is strict: physical bounds, P≈V·I consistency, a ±10 min clock window, and a unique `message_id`, so a replay returns 409. Readings buffered during an outage go to `POST /api/iot/telemetry/batch` (≤200 records, ≤7 days old, per-record `stored/duplicate/rejected`). Rows keep the device time in `applied_at` (`synced_at` = reception), so "latest" queries must order by `applied_at`. Only the newest record updates live meter state.
- **Credit delivery is at-least-once with idempotency.** Server-side recharges are offered as `credits` (with IDs) in every telemetry response until the meter acknowledges them via `credit_acks`. The meter is the authority for its local balance.
- **Heartbeat / offline**: `Meter.last_seen_at` (set ONLY by accepted telemetry, never by `updated_at`) drives `check_heartbeats`; `alert_sweep` forces it so silent meters go OFFLINE even with no traffic; the next accepted telemetry closes the `PERTE_COMMUNICATION` alert and adds `COMMUNICATION_RETABLIE` (`services.record_contact`). A late live reading is stored but never rewinds live state (`ingestion.is_newest`).
- **Relay commands** (`relay_commands.py`, never write `RelayCommand.status` elsewhere): unique `uuid` sent as `command_id` (numeric id still accepted in acks); `Idempotency-Key` header on `POST /api/relay/commands/` (same key → same command, 200; other state → 422; no key + same state in progress → same command); statuses PENDING → SENT → RECEIVED (`command_received`) → APPLIED (`command_acks` or reported relay state), FAILED (3 deliveries + 5 min, `COMMANDE_NON_EXECUTEE`), EXPIRED (`expires_at`, 24 h, `COMMANDE_EXPIREE`, also via `alert_sweep`), SUPERSEDED; at most one active command per meter (DB constraint). Every transition appends a `RelayCommandEvent` (history, `GET /api/relay/commands/`). `apply_live_state` settles the command BEFORE `apply_relay_rule` (an expired cut must not be enforced).
- **Clock sync**: every telemetry reply (including 400) carries `server_time`; the device (`device_storage.Forwarder`) corrects its offset and re-stamps queued readings on a clock rejection instead of dropping them. Simulator demo: `--clock-skew -1800`.
- **Identity**: `manage.py provision_meter_key --meter <id>` gives a meter its own HMAC key (shared key then refused for it); deploy warning `energy.W001` lists real meters still on the shared key.
- **Relay**: it opens at 0 kWh. Otherwise it follows the subscriber's last command (superseded and expired commands do not count), and an isolation request persists until the subscriber restores it.
- **Payments** (PawaPay mobile money: Airtel, Orange, Vodacom M-Pesa, v2 deposits use `customerMessage`; Flutterwave card, since PawaPay has no cards): a recharge stays pending until server-to-server confirmation matches status, reference, amount and currency (`payment_covers_recharge`).
- **Credit alerts** `CREDIT_SEUIL_<n>` fire at 15/10/5/3/1 % of the last peak balance, once per threshold per recharge cycle. They are triggered on telemetry and by the `alert_sweep` safety net.
- Demo data is flagged `is_demo=True`, and the dashboard snapshot shows `mode: "DEMO"`.

Frontend (`client/src/`, React 19 + wouter + Tailwind 4 + shadcn/radix in `components/ui`):
- There are three routes: `/`, which is `pages/Home.tsx` (a very large subscriber dashboard); `/revendeur`, which is `pages/Reseller.tsx` (reseller landing, 4-step sign-up, sales dashboard); and `/admin`, which is `pages/Admin.tsx` (includes reseller verification, `components/vse/AdminResellers.tsx`).
- `lib/djangoEnergy.ts` is the typed client for the Django API (`DjangoSnapshot` mirrors `/api/dashboard/`) plus the WebSocket hook. The subscriber access JWT lives in sessionStorage under `virunga-subscriber-token`; the refresh token is only in the HTTP-only `vse_refresh` cookie. Login UI: `components/vse/SubscriberAuthDialog.tsx` (shared fields in `AuthFields.tsx`); top-up UI: `components/vse/RechargePanel.tsx`. The remembered nom/prénom (never the code) is in localStorage (`vse-remembered-subscriber` / `vse-remembered-reseller`). Reseller API client: `lib/resellerApi.ts`.
- `components/vse/` holds the dashboard shell and panels.
- Icons: **only `lucide-react`** (already used everywhere; `<Icon aria-hidden className="h-4 w-4" />`). Never emojis or Unicode pictograms in the UI. Server-rendered HTML pages inline the Lucide SVG (ISC licence). Inline `<svg>` in `Home.tsx` are charts, not icons.
- `i18n/`: French is both the **source language** and the dictionary key. Wrap UI text as `t("Texte français")` and add `[english, swahili]` entries in `words.common.ts`, `words.home.ts`, `words.auth.ts` or `words.reseller.ts`. A missing entry falls back to the French text.
- Path aliases: `@/` → `client/src`, `@shared/` → `shared/`.

Production: `docker-compose.yml` (Caddy HTTPS via `deploy/Caddyfile` + app + PostgreSQL + Redis + alert sweep + backup; domain declared once as `VSE_DOMAIN` in the root `.env`, port 8000 not published, log rotation), settings refuse to start without `DJANGO_SECRET_KEY` when not DEBUG; `DJANGO_HTTPS=true` behind TLS; PawaPay host switches with `PAWAPAY_ENV`. OpenAPI at `/api/docs/`. Do not claim affiliation with Virunga Energies (brand is "Virunga Smart Energy") without their written agreement.

Environment variables go in `backend/.env` (see the README table). Without provider keys, the features degrade on purpose: payments return 503, notifications are skipped, and the assistant falls back to the rule engine.
