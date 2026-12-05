# Politique de sécurité

## Signaler une faille

Ne publiez pas de faille dans une issue publique. Utilisez le signalement privé de GitHub
(onglet **Security**, puis **Report a vulnerability**) en décrivant :

- la partie concernée (API, ingestion des compteurs, paiements, interface…) ;
- les étapes pour reproduire, et l'impact constaté ;
- la version (`/api/health/` indique la version en service).

Accusé de réception sous 72 heures, correctif ou mesure d'atténuation sous 30 jours pour une
faille confirmée, puis mention dans `CHANGELOG.md` une fois la version corrigée publiée.

## Versions suivies

Seule la dernière version publiée (étiquette `vX.Y.Z` la plus récente) reçoit des correctifs.

## Ce qui est déjà en place

Signature HMAC des mesures avec anti-rejeu, jetons à rôle unique, verrouillage après 5 codes
faux, en-têtes de sécurité stricts (CSP), contrôles de déploiement bloquants (`check --deploy`),
audit automatique des dépendances (CI et Dependabot). Détails : `docs/ARCHITECTURE.md` et
`IMPLEMENTATION_STATUS.md`.
