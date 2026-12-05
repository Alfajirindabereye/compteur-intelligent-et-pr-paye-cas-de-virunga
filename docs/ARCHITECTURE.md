# Documentation technique

## 1. Vue d'ensemble

```
Compteur ESP32 + GSM (ou simulateur)          Serveur Django (source unique de vérité)          Navigateurs
  mesure toutes les 5 s, mémoire flash          energy/                                            React 19
  POST /api/iot/telemetry (+ /batch)  ──HMAC──▶   ingestion → services → base de données           /  abonné
  ◀── crédits, ordre de relais, heure serveur     payments (PawaPay, Flutterwave)        ◀──JWT──  /revendeur
                                                  notifications (e-mail, SMS, WhatsApp)            /admin
                                                  /ws/telemetry/ ── « rafraîchir » ──────────────▶ (WebSocket)
```

- **Un seul backend** : Django 5.2 + Django REST Framework + Channels (ASGI : uvicorn en production, `WEB_CONCURRENCY` processus ; Daphne pour `runserver` en développement).
  Toutes les données affichées viennent de l'application `energy`.
- **Une seule interface** : React 19 + Vite + Tailwind 4, construite dans `dist/public` et
  servie par Django. Le dossier `server/` (Node/Express/tRPC/Drizzle) est un reste du gabarit
  initial : il ne sert plus qu'au serveur de développement (`pnpm dev`) et ne doit pas
  recevoir de fonctionnalité.
- **Aucun compteur physique requis** : `manage.py simulate_meter` suit exactement le
  protocole d'un firmware (octets signés, flash, accusés), testé contre un vrai serveur
  HTTP (`energy.tests_device_http`).

## 2. Organisation du code

```
backend/
  config/            réglages (settings.py), routes (urls.py), ASGI
  energy/
    models.py        modèle de données et contraintes de base (CHECK, UNIQUE partiels)
    serializers.py   validation de TOUTE entrée (corps et chaîne de requête)
    views.py         HTTP seulement : valider → appeler un service → répondre
    services.py      règles métier : signatures, recharges, relais, alertes, assistant
    ingestion.py     enregistrement d'une mesure, état courant, réponse au compteur
    relay_commands.py cycle de vie des commandes de relais : idempotence, statuts, historique
    consumption.py   séries de consommation agrégées par la base
    payments.py      PawaPay (mobile money), Flutterwave (carte), règlement
    notifications.py e-mail, SMS, WhatsApp ; journal NotificationLog ; envois en arrière-plan
    accounts.py      comptes abonnés (code compteur + code secret), sessions
    resellers.py     espace revendeur, ventes, vérification par l'administrateur
    broadcasts.py    avis de coupure / maintenance
    permissions.py   IsSubscriber, IsReseller, IsAdministrator
    security.py      verrouillage admin, en-têtes (CSP), clés
    exceptions.py    erreurs JSON uniformes, transaction annulée, 500 journalisé
    health.py        /api/health/ et journal des envois
    checks.py        contrôles « check --deploy »
    openapi.py       documentation de chaque route (/api/docs/)
    device_storage.py  mémoire flash / EEPROM et renvoi par lots (côté compteur)
    management/commands/  simulate_meter, alert_sweep, backup_db, restore_db, purge_demo…
    migrations/      26 migrations, toutes réversibles
    tests_*.py       tests par thème (docs/TESTS.md)
client/src/
  pages/             Home.tsx (accueil + tableau de bord abonné), Reseller.tsx, Admin.tsx
  components/vse/    composants de l'application ; components/ui : composants de base
  lib/               clients d'API typés (djangoEnergy.ts, resellerApi.ts), validations
  i18n/              traductions : la clé est le texte français, valeurs [anglais, swahili]
deploy/Caddyfile     reverse-proxy HTTPS
docs/                documentation (ce dossier)
```

## 3. Flux principaux

**Télémétrie.** Le compteur signe en HMAC-SHA256 les octets exacts du corps
(`X-Virunga-Signature`), avec sa clé propre ou la clé commune. Le serveur vérifie la
signature en temps constant, les bornes physiques, la cohérence P ≈ V·I, une fenêtre
d'horloge de ±10 min et l'unicité du `message_id` (rejeu → 409). La réponse contient
l'heure serveur, les crédits à appliquer et l'éventuel ordre de relais.

**Crédit « au moins une fois ».** Une recharge appliquée côté serveur est proposée au
compteur (`credits`, avec identifiant) à chaque réponse jusqu'à son accusé (`credit_acks`).
Le compteur ne l'applique qu'une fois grâce à l'identifiant ; il reste l'autorité de son
solde local.

**Coupure réseau.** Chaque mesure est écrite en flash avant l'envoi. Au retour du réseau,
les mesures partent par lots de 200 (`/batch`) avec leur heure d'origine ; une mesure
ancienne est stockée sans réécrire l'état courant.

**Paiement.** L'abonné confirme avec son code secret ; une recharge `PENDING` est créée ;
le prestataire est appelé. Le crédit n'est appliqué qu'après une vérification serveur à
serveur du statut, de la référence, du montant et de la devise (`payment_covers_recharge`),
une seule fois (idempotence par référence et par événement).

**Temps réel.** Après chaque changement, le serveur envoie « rafraîchir » sur le groupe
WebSocket du compteur ; le navigateur relit l'état par HTTP (la socket ne transporte aucune
donnée). Redis relie les processus en production.

## 4. Modèle de données (essentiel)

| Modèle | Rôle | Règle de suppression |
| --- | --- | --- |
| `Meter` | compteur : solde, relais, état, dernière communication, clé propre | — |
| `Subscriber` | compte abonné (source de vérité du profil) | — |
| `Telemetry` | mesures (heure du compteur `applied_at`, réception `synced_at`) | CASCADE |
| `Recharge` | toute entrée d'énergie (paiement, revendeur, token) | PROTECT |
| `ManualToken`, `ResellerSale` | tokens signés, ventes des revendeurs | PROTECT |
| `RelayCommand` | ordres de relais : identifiant unique, clé d'idempotence, statut, délai de validité | CASCADE |
| `RelayCommandEvent` | historique de chaque commande (une ligne par opération, jamais modifiée) | CASCADE |
| `Alert` | alertes (crédit, communication, anomalies) | CASCADE |
| `PaymentEvent` | événements prestataires déjà traités (idempotence) | — |
| `NotificationLog` | chaque envoi et son statut de livraison | SET_NULL |
| `AuthSession` | jetons de reconnexion (usage unique, révocables) | CASCADE |

L'intégrité est garantie par la base elle-même (contraintes CHECK, UNIQUE partiels, index
composites), pas seulement par le code.

## 5. Sécurité

Résumé (détail dans le README, section Sécurité) : JWT par rôle (un jeton n'ouvre que son
espace), codes secrets hachés PBKDF2 et verrouillage après 5 erreurs, CSP stricte
`script-src 'self'`, HTTPS obligatoire en production, clés distinctes par usage, signature
HMAC des compteurs et des webhooks, aucune requête SQL construite à la main.

## 6. Conventions de code

- Code, commentaires, messages et documentation **en français**.
- Une vue ne contient pas de règle métier : elle valide (serializer), appelle `services`,
  répond. Toute nouvelle route est ajoutée à `openapi.py`.
- Toute opération à plusieurs écritures est dans `transaction.atomic()` ; les courses sont
  fermées par `select_for_update()` et des contraintes de base.
- Listes sans limite : `pagination.paginate`. Séries de consommation :
  `consumption.hourly_readings` (jamais toutes les mesures en mémoire).
- Ne jamais modifier une migration appliquée ; toute migration de données a une opération
  inverse (test `energy.tests_maintenance`).
- Interface : tout texte visible passe par `t("texte français")` avec sa traduction
  anglaise et swahilie.
- Une modification = des tests. Lancer `backend/run_tests.py` avant chaque commit.
- Messages de commit en français, à l'impératif ou descriptifs, une ligne de résumé.

## 7. Versions et historique

- Version courante : `backend/energy/version.py` = `package.json` (test d'égalité),
  affichée par `/api/health/`, `/api/docs/` et le pied de page de l'interface.
- Historique lisible : [CHANGELOG.md](../CHANGELOG.md) ; historique détaillé :
  `git log --oneline`.
- Branches : `main` (stable) ; une branche par chantier, fusionnée après tests. Chaque
  version publiée reçoit une étiquette annotée `vX.Y.Z` (procédure de mise à jour et de
  retour arrière : [EXPLOITATION.md](EXPLOITATION.md#7-mise-à-jour)).
