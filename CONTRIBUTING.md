# Contribuer

Le code, les commentaires, l'interface et la documentation sont **en français**. Le guide
technique détaillé (architecture, invariants du domaine, commandes) est `CLAUDE.md` ;
l'installation est dans `docs/INSTALLATION.md`.

## Branches

- `main` : toujours livrable. On n'y pousse jamais directement : tout passe par une pull
  request dont la CI est verte.
- Une branche par travail : `travail-<sujet>` (ex. `travail-paiement-carte`), créée depuis
  `main`, fusionnée par pull request puis supprimée.

## Avant d'ouvrir une pull request

```bash
cd backend
.venv\Scripts\ruff check .                                  # analyse statique
set DJANGO_TESTING=true && .venv\Scripts\python manage.py test energy
cd ..
pnpm check && pnpm test
```

La CI (`.github/workflows/ci.yml`) refait tout cela, puis lance la suite sur PostgreSQL 16 et
Redis, construit l'image Docker de production et la démarre réellement (migrations,
`check --deploy`, contrôle de santé). Une étape rouge bloque la fusion.

## Règles du projet

- Une vue valide avec un serializer, appelle un service, répond : pas de logique métier
  dans `views.py`. Toute nouvelle route est documentée dans `energy/openapi.py`.
- Jamais de migration déjà appliquée modifiée : on en ajoute une nouvelle.
- Icônes : `lucide-react` uniquement, jamais d'emoji. Textes d'interface : `t("…")` avec les
  traductions anglais / swahili.
- Aucun secret dans le dépôt (le dépôt est public) : variables d'environnement seulement,
  voir `docs/ACCES_ET_SECRETS.md` et le tableau de `docs/EXPLOITATION.md`.
- Aucune image sans droits : sources et licences dans `client/public/img/CREDITS.md`.

## Messages de commit

Une première ligne courte qui dit ce qui change pour l'utilisateur ou l'exploitant
(« Relais : la coupure expirée n'est plus appliquée »), puis le pourquoi si ce n'est pas évident.

## Publier une version

1. `backend/energy/version.py` et `package.json` : même numéro (un test le vérifie), selon
   SemVer : correctif `x.y.Z`, fonction ajoutée `x.Y.0`, changement incompatible `X.0.0`.
2. `CHANGELOG.md` : la section « Non publié » devient `[x.y.z] — date`.
3. Commit, étiquette annotée `vX.Y.Z`, push de la branche et de l'étiquette ; la CI tourne
   aussi sur l'étiquette.
4. Mise en production et retour arrière : `docs/INSTALLATION.md`.
