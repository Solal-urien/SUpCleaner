"""Fichiers laissés par une version précédente de SUpCleaner.

Décompresser une nouvelle version (tar) ajoute et remplace des fichiers, mais ne supprime jamais
ceux qui ont disparu entre deux versions. tools/files.txt, livré avec chaque version, liste les
fichiers attendus : tout autre fichier de code dans supcleaner/, tests/ ou tools/ est un reste.

    python tools/stale.py           # liste
    python tools/stale.py --clean   # supprime
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "tools" / "files.txt"
WATCHED = ("supcleaner", "tests", "tools")
# Créé sur le PC de l'auteur (tools/release.py --new-key) : absent de la liste, mais jamais un reste
KEEP = {"supcleaner/assets/release-keys.txt"}
IGNORED_PARTS = {"__pycache__", ".mypy_cache", ".pytest_cache", ".hypothesis"}
CODE_EXT = {".py", ".yaml", ".yml", ".txt", ".toml", ".ini", ".json", ".ico", ".png", ".md"}


def project_files(root: Path = ROOT) -> list[str]:
    out = []
    for top in WATCHED:
        for p in (root / top).rglob("*"):
            rel = p.relative_to(root)
            if p.is_file() and not (set(rel.parts) & IGNORED_PARTS) and p.suffix.lower() in CODE_EXT \
                    and rel.as_posix() not in KEEP:
                out.append(rel.as_posix())
    return sorted(out)


def write_manifest(root: Path = ROOT) -> None:
    files = project_files(root)
    mf = (root / "tools" / "files.txt").relative_to(root).as_posix()
    if mf not in files:
        files.append(mf)
    (root / "tools" / "files.txt").write_text("\n".join(sorted(files)) + "\n", encoding="utf-8")


def stale(root: Path = ROOT) -> list[str]:
    try:
        expected = set((root / "tools" / "files.txt").read_text(encoding="utf-8").split())
    except OSError:
        return []          # pas de liste : version de développement, rien à comparer
    return [f for f in project_files(root) if f not in expected]


def main(argv: list[str]) -> int:
    if "--write" in argv:          # au moment de préparer une version
        write_manifest()
        return 0
    old = stale()
    if not old:
        print("OK")
        return 0
    for f in old:
        if "--clean" in argv:
            (ROOT / f).unlink()
            print(f"supprimé : {f}")
        else:
            print(f"reste d'une version précédente : {f}")
    if "--clean" in argv:
        print("OK")
        return 0
    print("Pour les supprimer : .venv\\Scripts\\python.exe tools\\check.py --clean")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
