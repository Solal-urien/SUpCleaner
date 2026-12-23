"""Couverture des tests : quelles lignes de SUpCleaner ne sont jamais exécutées par les tests ?

    .venv\\Scripts\\python.exe tools\\cover.py          # résumé + page détaillée
    .venv\\Scripts\\python.exe tools\\cover.py --open   # ouvre aussi la page dans le navigateur

Le résumé va du module le moins couvert au plus couvert. La page coverage-html/index.html montre
chaque fichier : en rouge les lignes jamais exécutées, en jaune les conditions testées d'un seul côté.

Une ligne couverte est exécutée, pas forcément vérifiée : voir aussi tools/mutation.py.
"""
from __future__ import annotations

import subprocess  # nosec B404
import sys
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HTML = ROOT / "coverage-html"


def coverage(*args: str) -> int:
    return subprocess.run([sys.executable, "-m", "coverage", *args], cwd=ROOT).returncode  # nosec B603


def main(argv: list[str]) -> int:
    if coverage("run", "--branch", "--source=supcleaner", "-m", "pytest", "-q"):
        print("Tests en échec : la couverture serait trompeuse. Lance d'abord tools\\check.py.")
        return 1
    coverage("report", "--skip-covered", "--sort=cover")
    if coverage("html", "-q", f"--directory={HTML.name}"):
        return 1
    print(f"\nPage détaillée : {HTML.name}/index.html")
    if "--open" in argv:
        webbrowser.open((HTML / "index.html").as_uri())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
