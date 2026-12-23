"""Vérification complète du code de SUpCleaner.

    python tools/check.py   # pyflakes, vulture, bandit, mypy, tests (moins d'une minute)

Le test de mutation, beaucoup plus long, est à part : tools/mutation.py

À lancer depuis le dossier du projet, avec le Python de l'environnement virtuel :
    .venv\\Scripts\\python.exe tools\\check.py
    .venv\\Scripts\\python.exe tools\\check.py --clean   # supprime aussi les fichiers d'anciennes versions
"""
from __future__ import annotations

import subprocess  # nosec B404
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable

CLEAN = ["--clean"] if "--clean" in sys.argv else []

STEPS = [
    # en premier : les fichiers d'une ancienne version fausseraient les vérifications suivantes
    ("fichiers d'anciennes versions", [PY, "tools/stale.py", *CLEAN]),
    ("pyflakes (erreurs simples : imports et variables inutilisés, noms inconnus)",
     [PY, "-m", "pyflakes", "supcleaner", "tests"]),
    ("vulture (code mort)",
     [PY, "-m", "vulture", "supcleaner", "tests", "tools/vulture_whitelist.py", "--min-confidence", "60"]),
    ("bandit (sécurité)", [PY, "-m", "bandit", "-r", "supcleaner", "-q"]),
    ("mypy (cohérence des types)", [PY, "-m", "mypy", "supcleaner"]),
    ("français (accents, encodages, caractères invisibles)", [PY, "tools/frcheck.py"]),
    # -X warn_default_encoding : Python signale chaque ouverture de fichier sans encodage explicite
    ("pytest (tests automatiques, dont tests par propriétés Hypothesis)",
     [PY, "-X", "warn_default_encoding", "-m", "pytest", "-q", "--durations=5"]),
]


def run(title: str, cmd: list[str]) -> bool:
    print(f"\n=== {title}", flush=True)
    ok = subprocess.run(cmd, cwd=ROOT).returncode == 0  # nosec B603
    print("OK" if ok else "ÉCHEC", flush=True)
    return ok


def main() -> int:
    results = [run(t, c) for t, c in STEPS]
    print("\nRésultat :", "tout est vert" if all(results) else "au moins une vérification a échoué")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
