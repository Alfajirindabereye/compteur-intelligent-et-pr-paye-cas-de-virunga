r"""Lance les tests par catégorie, avec un résumé clair (et la couverture en option).

    .venv\Scripts\python run_tests.py                 # tout : backend + frontend
    .venv\Scripts\python run_tests.py appareils       # une catégorie
    .venv\Scripts\python run_tests.py api integration --coverage
    .venv\Scripts\python run_tests.py --list          # catégories et modules

Catégories (une même suite peut servir à deux catégories) :
  unitaires    règles métier isolées : signature, seuils de crédit, séries, sauvegardes…
  api          routes REST : permissions, validation, format des réponses et des erreurs
  integration  parcours complets : paiement → crédit, notifications, base de données
  appareils    communication compteur ↔ serveur : HMAC, rejeu, coupure GSM, accusés, HTTP réel
  securite     verrouillages, signatures, en-têtes, WebSocket par abonné
  hebergement  configuration de production, santé, version, migrations réversibles
  frontend     interface React (vitest + vérification TypeScript)
"""
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent
ROOT = BACKEND.parent

CATEGORIES = {
    "unitaires": ["energy.tests", "energy.tests_performance"],
    "api": ["energy.tests_api", "energy.tests_subscriber", "energy.tests_reseller", "energy.tests_broadcast",
            "energy.tests_assistant",
            "energy.tests_hardening", "energy.tests_admin_access"],
    "integration": ["energy.tests_payments", "energy.tests_payment_messages", "energy.tests_keypad_token", "energy.tests_notifications", "energy.tests_database",
                    "energy.tests_device_http"],
    "appareils": ["energy.tests_iot", "energy.tests_store_forward", "energy.tests_device_http", "energy.tests_relay_commands"],
    "securite": ["energy.tests_security", "energy.tests_securite_acces"],
    "hebergement": ["energy.tests_deployment", "energy.tests_maintenance"],
    "frontend": [],
}


def run(command, cwd, env=None) -> bool:
    print(f"\n$ {' '.join(command)}", flush=True)
    return subprocess.run(command, cwd=cwd, env=env, shell=os.name == "nt" and command[0] == "pnpm").returncode == 0


def backend(modules, coverage: bool) -> bool:
    env = {**os.environ, "DJANGO_TESTING": "true"}
    python = sys.executable
    if coverage:
        ok = run([python, "-m", "coverage", "run", "--source=energy", "--omit=energy/tests*,energy/migrations/*",
                  "manage.py", "test", *modules], BACKEND, env)
        run([python, "-m", "coverage", "report", "--skip-covered", "--sort=cover"], BACKEND, env)
        return ok
    return run([python, "manage.py", "test", *modules], BACKEND, env)


def frontend() -> bool:
    if not shutil.which("pnpm"):
        print("pnpm introuvable : tests frontend ignorés.")
        return False
    return run(["pnpm", "check"], ROOT) and run(["pnpm", "test"], ROOT)


def main() -> int:
    parser = argparse.ArgumentParser(description="Tests de Virunga Smart Energy par catégorie.")
    parser.add_argument("categories", nargs="*", choices=list(CATEGORIES), metavar="categorie",
                        help=f"parmi : {', '.join(CATEGORIES)} (défaut : tout)")
    parser.add_argument("--coverage", action="store_true", help="mesure la couverture du code backend")
    parser.add_argument("--list", action="store_true", help="affiche les catégories et leurs modules")
    args = parser.parse_args()
    if args.list:
        for name, modules in CATEGORIES.items():
            print(f"{name:12} {', '.join(modules) or 'pnpm check + pnpm test'}")
        return 0
    chosen = args.categories or list(CATEGORIES)
    modules = sorted({module for name in chosen for module in CATEGORIES[name]})
    results = {}
    if modules:
        # Sans catégorie : toute l'application « energy » (aucun module oublié).
        results["backend"] = backend(["energy"] if not args.categories else modules, args.coverage)
    if "frontend" in chosen:
        results["frontend"] = frontend()
    print("\n=== Résumé ===")
    for name, ok in results.items():
        print(f"{name:10} {'OK' if ok else 'ÉCHEC'}")
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
