# Documentation de Virunga Smart Energy

| Document | Pour qui | Contenu |
| --- | --- | --- |
| [INSTALLATION.md](INSTALLATION.md) | développeur, exploitant | poste de développement, serveur de production pas à pas, vérifications |
| [EXPLOITATION.md](EXPLOITATION.md) | exploitant | hébergement, domaine et HTTPS, variables d'environnement, journaux, supervision, sauvegarde et restauration, mise à jour, retour à une version stable |
| [ACCES_ET_SECRETS.md](ACCES_ET_SECRETS.md) | responsable, exploitant | inventaire des secrets, remise des identifiants en sécurité, rotation |
| [GUIDE_UTILISATEUR.md](GUIDE_UTILISATEUR.md) | abonné, revendeur, administrateur | utilisation de chaque espace, questions fréquentes |
| [ARCHITECTURE.md](ARCHITECTURE.md) | développeur | documentation technique : composants, flux, modèle de données, sécurité, conventions de code |
| [TESTS.md](TESTS.md) | développeur | catégories de tests, commandes, couverture |
| [../CHANGELOG.md](../CHANGELOG.md) | tous | historique des versions |

Documentation de l'API (OpenAPI, générée depuis le code) : `/api/docs/` (en production :
`DJANGO_API_DOCS=true`).

Les notes de travail datées (sessions, débogage) sont archivées dans
[notes-de-travail/](notes-de-travail/) : elles décrivent l'état du projet à une date donnée,
pas son état actuel.
