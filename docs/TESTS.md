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

## Catégories

| Catégorie | Modules | Ce qui est vérifié |
| --- | --- | --- |
| unitaires | `tests`, `tests_performance` | règles métier isolées : signatures, seuils de crédit, relais, séries de consommation, assistant, reçus ; agrégats identiques au calcul complet |
| api | `tests_api`, `tests_subscriber`, `tests_reseller`, `tests_broadcast`, `tests_hardening` | chaque route : rôle exigé, validation, format des réponses et des erreurs, pagination |
| integration | `tests_payments`, `tests_payment_messages`, `tests_notifications`, `tests_database`, `tests_device_http` | parcours complets : paiement → vérification → crédit unique ; envois et accusés de livraison ; contraintes de base et sauvegarde / restauration |
| appareils | `tests_iot`, `tests_store_forward`, `tests_device_http` | HMAC sur les octets exacts, rejeu, horloge, coupure GSM et renvoi par lots, accusés de crédit et de relais, hors ligne ; **simulateur réel contre un serveur HTTP réel** |
| securite | `tests_security` | code secret et verrouillage, signature brute, WebSocket limité à son compteur |
| hebergement | `tests_deployment`, `tests_maintenance` | contrôle de santé Docker, Redis, `check --deploy`, version unique, migrations complètes et réversibles |
| frontend | `client/**/*.test.tsx` | pages accueil, abonné, revendeur, administrateur ; validation des formulaires ; aucun bouton inactif |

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
