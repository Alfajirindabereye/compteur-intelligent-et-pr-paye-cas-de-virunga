# Tests

Lanceur unique, par catégorie (depuis `backend/`) :

```bash
.venv\Scripts\python run_tests.py                       # tout : backend + interface
.venv\Scripts\python run_tests.py appareils             # une catégorie
.venv\Scripts\python run_tests.py api integration --coverage
.venv\Scripts\python run_tests.py --list
```

Équivalents directs : `set DJANGO_TESTING=true && .venv\Scripts\python manage.py test energy`
(backend) et `pnpm check && pnpm test` (interface). `DJANGO_TESTING=true` utilise une base
en mémoire et bloque tout appel réel aux prestataires.

## Sur PostgreSQL (base de production)

Par défaut les tests tournent sur SQLite. SQLite ignore certains comportements de
PostgreSQL (verrous `select_for_update`, `pg_dump`) : avant une mise en ligne, faire tourner
**toute la suite sur PostgreSQL** avec `DJANGO_TEST_DATABASE_URL` (Django crée puis détruit
la base `test_<nom>` ; le rôle doit avoir le droit `CREATEDB`). Seule une adresse
`postgres://` est acceptée.

Sans toucher au service PostgreSQL de Windows, une instance personnelle jetable suffit
(programmes de PostgreSQL installés, port 5433, aucun droit administrateur) :

```bash
set PG="C:\Program Files\PostgreSQL\18\bin"
%PG%\initdb -D %TEMP%\vse-pg -U vse --auth=scram-sha-256 --pwprompt -E UTF8 --locale=C
%PG%\pg_ctl -D %TEMP%\vse-pg -l %TEMP%\vse-pg.log -o "-p 5433 -c listen_addresses=127.0.0.1" start
set PATH=%PG:"=%;%PATH%                       :: pg_dump / pg_restore pour les tests de sauvegarde
set DJANGO_TESTING=true
set DJANGO_TEST_DATABASE_URL=postgres://vse:<mot de passe>@127.0.0.1:5433/postgres
.venv\Scripts\python manage.py test energy --noinput
%PG%\pg_ctl -D %TEMP%\vse-pg -m fast stop
```

Résultat au 5 décembre 2026 : **298/298 sur PostgreSQL 18.4** (et 298/298 sur SQLite).
Cette exécution a trouvé un bug invisible sous SQLite : la publication d'un avis de coupure
échouait (« FOR UPDATE cannot be applied to the nullable side of an outer join »).

## Intégration continue (GitHub Actions)

`.github/workflows/ci.yml` tourne à chaque push sur `main` ou une branche `travail-…`, à chaque
pull request et à chaque étiquette `v…`. Chaque étape est bloquante :

| Tâche | Contrôles |
|---|---|
| `qualite-backend` | `ruff check` (règles dans `backend/ruff.toml`), migrations à jour, `manage.py check`, OpenAPI sans avertissement, `pip-audit` des dépendances de production |
| `tests-sqlite` | suite complète, avec rapport de couverture |
| `tests-postgresql` | suite complète sur PostgreSQL 16 (version de l'image) et Redis 7, sauvegarde / restauration comprises |
| `frontend` | `tsc`, Vitest, construction Vite |
| `image-docker` | construction de l'image de production, puis démarrage réel avec PostgreSQL 16 et Redis : migrations, `purge_demo`, `check --deploy`, conteneur « healthy », `/api/health/` (base et temps réel « ok »), interface servie, documentation fermée, hôte inconnu refusé |

Dependabot (`.github/dependabot.yml`) propose chaque semaine les mises à jour de dépendances,
regroupées ; la CI décide si elles sont fusionnables.

## Catégories

| Catégorie | Modules | Ce qui est vérifié |
| --- | --- | --- |
| unitaires | `tests`, `tests_performance` | règles métier isolées : signatures, seuils de crédit, relais, séries de consommation, assistant, reçus ; agrégats identiques au calcul complet |
| api | `tests_api`, `tests_subscriber`, `tests_reseller`, `tests_broadcast`, `tests_assistant`, `tests_hardening`, `tests_admin_access` | assistant (score d'évaluation, garde-fous, quota, DeepSeek simulé, mode secours) et IA de l'administration (lecture seule, brouillon jamais envoyé) ; chaque route : rôle exigé, validation, format des réponses et des erreurs, pagination ; accès administrateur discret (adresse réglable, messages neutres, noindex, robots.txt, inactivité) |
| integration | `tests_payments`, `tests_payment_messages`, `tests_notifications`, `tests_database`, `tests_device_http` | parcours complets : paiement → vérification → crédit unique ; envois et accusés de livraison ; contraintes de base et sauvegarde / restauration |
| appareils | `tests_iot`, `tests_store_forward`, `tests_device_http` | HMAC sur les octets exacts, rejeu, horloge, coupure GSM et renvoi par lots, accusés de crédit et de relais, hors ligne ; **simulateur réel contre un serveur HTTP réel** |
| securite | `tests_security`, `tests_securite_acces` | code secret et verrouillage (noms inconnus compris), signature brute, WebSocket refusé sans jeton et limité à son compteur ; **chaque route `/api/` parcourue automatiquement** : refusée à un visiteur anonyme hors liste publique ; IDOR (l'abonné A n'atteint pas B, un revendeur ne voit que ses ventes) ; « Se souvenir de moi » (cookie de session ou 30 jours, HttpOnly, Lax, Secure en HTTPS) ; session neuve à la connexion, déconnexion réelle ; code oublié (usage unique, expiration) ; redirection du personnel décidée par le serveur ; `creer_demo` |
| hebergement | `tests_deployment`, `tests_maintenance` | contrôle de santé Docker, Redis, `check --deploy`, version unique, migrations complètes et réversibles |
| frontend | `client/**/*.test.tsx` | pages accueil, abonné, revendeur, administrateur ; validation des formulaires ; aucun bouton inactif |

## Évaluation de l'assistant

```bash
.venv\Scripts\python manage.py eval_assistant             # moteur local (fiches + outils), sans réseau
.venv\Scripts\python manage.py eval_assistant --details   # chaque question et sa réponse
.venv\Scripts\python manage.py eval_assistant --moteur deepseek   # avec DEEPSEEK_API_KEY (payant, quelques centimes)
```

45 questions (`energy/assistant_eval.py`) : données du compteur, fiches, hors sujet, autre
client, injections, demandes d'action. Un compteur d'essai est créé puis tout est annulé : la
base n'est pas modifiée. Score avant le lot D : 28 / 45 ; après : 45 / 45 (moteur local et vrai DeepSeek).

## Couverture

`run_tests.py --coverage` mesure le backend. Au 5 décembre 2026 : **88 %** (282 tests
backend, 77 frontend) ; le simulateur de compteur, auparavant jamais exécuté par les tests,
est couvert à 73 %. Restent volontairement hors couverture :
`send_test_notification` (envoie de vrais messages) et les branches d'erreur des
prestataires impossibles à provoquer sans leur service.

## Règles

- Un test par comportement, nommé comme une phrase (`test_wrong_key_is_refused_and_readings_stay_in_flash`).
- Les prestataires sont simulés au niveau HTTP (`energy.payments._http_post_json`,
  `_http_get_json`), jamais au niveau des vues : tout le reste tourne pour de vrai.
- Pas d'attente fixe (`sleep`) ; les tests HTTP réels utilisent `127.0.0.1` (sous Windows,
  `localhost` coûte 2 s par requête).
- Tout bug corrigé reçoit le test qui l'aurait détecté.
