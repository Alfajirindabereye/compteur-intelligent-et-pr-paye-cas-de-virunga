"""Assemble le projet à importer sur wokwi.com (démonstration du compteur dans le navigateur).

    python firmware/wokwi/preparer_web.py

Écrit firmware/wokwi/web/ : sketch.ino, tous les modules du firmware, la configuration du
compteur, le schéma (diagram.json), la puce PZEM-004T simulée et libraries.txt. Ce dossier
contient les CLÉS du compteur (config_compteur.h) : il est exclu du dépôt (.gitignore).

Préparer d'abord la configuration, côté serveur :
    cd backend
    .venv\\Scripts\\python manage.py firmware_config --meter <compteur> --server https://<adresse publique>
"""
import shutil
import sys
from pathlib import Path

ICI = Path(__file__).resolve().parent
SOURCES = ICI.parent / "compteur_vse"
SORTIE = ICI / "web"


def main() -> int:
    configuration = SOURCES / "config_compteur.h"
    if not configuration.exists():
        print("config_compteur.h absent : lancez d'abord `manage.py firmware_config` (voir l'en-tête).")
        return 1
    if SORTIE.exists():
        shutil.rmtree(SORTIE)
    SORTIE.mkdir()
    # Croquis principal : wokwi.com attend « sketch.ino ».
    shutil.copy(SOURCES / "compteur_vse.ino", SORTIE / "sketch.ino")
    for fichier in sorted(SOURCES.iterdir()):
        if fichier.suffix in (".h", ".cpp") and fichier.name not in ("config.h", "config_compteur.exemple.h"):
            shutil.copy(fichier, SORTIE / fichier.name)
    # Sur wokwi.com, pas d'option de compilation : la cible Wokwi est choisie dans config.h.
    config = (SOURCES / "config.h").read_text(encoding="utf-8")
    entete = "// Projet wokwi.com : cible Wokwi (Wi-Fi Wokwi-GUEST, puce PZEM-004T simulée).\n#define VSE_WOKWI 1\n"
    (SORTIE / "config.h").write_text(entete + config, encoding="utf-8", newline="\n")
    for nom in ("diagram.json", "libraries.txt", "partitions.csv", "pzem-004t.chip.json", "pzem-004t.chip.c"):
        shutil.copy(ICI / nom, SORTIE / nom)
    fichiers = sorted(chemin.name for chemin in SORTIE.iterdir())
    print(f"{len(fichiers)} fichiers écrits dans {SORTIE} :")
    for nom in fichiers:
        print(f"  {nom}")
    print("SECRET : config_compteur.h contient les clés du compteur. Gardez le projet Wokwi privé.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
