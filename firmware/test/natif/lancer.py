"""Compile et exécute les tests natifs du firmware sur PC (sans ESP32).

    python firmware/test/natif/lancer.py

Compilateur : g++ / clang++ s'il est présent, sinon Zig (`pip install ziglang`, un compilateur
C++ complet en paquet Python, pratique sous Windows). ArduinoJson est pris dans les
bibliothèques téléchargées par PlatformIO (`pio pkg install` dans firmware/).

Les trames de référence (test/natif/trames/) sont réécrites à chaque passage : si le firmware
change ce qu'il envoie, `git diff` le montre, et backend/energy/tests_firmware.py vérifie que le
serveur les accepte toujours.
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ICI = Path(__file__).resolve().parent
FIRMWARE = ICI.parents[1]
SOURCES = FIRMWARE / "compteur_vse"
COEUR = ["vse_sha256.cpp", "vse_clavier_code.cpp", "vse_journal.cpp"]
PROGRAMMES = {
    "test_coeur": COEUR,
    "test_protocole": COEUR + ["vse_protocole.cpp", "vse_logique.cpp", "vse_envoi.cpp"],
}


def compilateur(langage: str = "c++") -> list[str]:
    for nom in (("g++", "clang++") if langage == "c++" else ("gcc", "clang")):
        if shutil.which(nom):
            return [nom]
    try:
        import ziglang  # noqa: F401  (seulement pour savoir s'il est installé)
    except ImportError:
        sys.exit("Aucun compilateur C/C++ : installez g++ ou `pip install ziglang`.")
    return [sys.executable, "-m", "ziglang", "c++" if langage == "c++" else "cc"]


def arduinojson() -> Path:
    for dossier in sorted((FIRMWARE / ".pio" / "libdeps").glob("*/ArduinoJson/src")):
        return dossier
    sys.exit("ArduinoJson introuvable : lancez d'abord `pio pkg install` dans firmware/.")


def main() -> int:
    cxx = compilateur()
    trames = ICI / "trames"
    trames.mkdir(exist_ok=True)
    echecs = 0
    with tempfile.TemporaryDirectory() as travail:
        for nom, fichiers in PROGRAMMES.items():
            executable = Path(travail) / (nom + (".exe" if sys.platform == "win32" else ""))
            commande = [*cxx, "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror", f"-I{SOURCES}", f"-I{ICI}",
                        "-isystem", str(arduinojson()), str(ICI / f"{nom}.cpp"), *(str(SOURCES / f) for f in fichiers),
                        "-o", str(executable)]
            print(f"== {nom}")
            if subprocess.run(commande).returncode:  # noqa: S603  (commande construite ici)
                echecs += 1
                continue
            arguments = [str(executable)] + ([str(trames)] if nom == "test_protocole" else [])
            # Exécuté dans un dossier temporaire : les fichiers de test en flash y sont créés.
            if subprocess.run(arguments, cwd=travail).returncode:  # noqa: S603
                echecs += 1
        # Puce Wokwi « PZEM-004T » (C) : protocole Modbus et charges de la démonstration.
        puce = Path(travail) / ("test_puce_pzem" + (".exe" if sys.platform == "win32" else ""))
        print("== test_puce_pzem")
        commande = [*compilateur("c"), "-std=c11", "-O1", "-Wall", "-Wextra", "-Werror", f"-I{ICI}",
                    f"-I{FIRMWARE / 'wokwi'}", str(ICI / "test_puce_pzem.c"), "-lm", "-o", str(puce)]
        if subprocess.run(commande).returncode or subprocess.run([str(puce)], cwd=travail).returncode:  # noqa: S603
            echecs += 1
    print("Tests natifs : " + ("OK" if not echecs else f"{echecs} programme(s) en échec"))
    return 1 if echecs else 0


if __name__ == "__main__":
    sys.exit(main())
