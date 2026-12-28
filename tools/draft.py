"""Dépose une version signée sur GitHub, en brouillon, avec « gh » (outil officiel de GitHub, facultatif).

Rien n'est rendu public ici : la publication reste un clic de l'auteur sur le site. SUpCleaner ne lit jamais le code
d'accès de gh, et une release déjà présente n'est jamais modifiée.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess  # nosec B404
from pathlib import Path


def notes(changelog: str, version: str) -> str:
    """Partie du CHANGELOG consacrée à cette version."""
    m = re.search(rf"^## {re.escape(version)}[ \t]*\n(.*?)(?=^## |\Z)", changelog, re.M | re.S)
    if not m or not m[1].strip():
        raise ValueError(f"CHANGELOG.md n'a pas de titre « ## {version} » suivi de texte (retirer « en préparation »)")
    # GitHub affiche chaque retour à la ligne : les lignes coupées à 120 caractères sont recollées
    return re.sub(r"\n {2,}(?=[^\s-])", " ", m[1].strip()) + "\n"


def find_gh() -> str | None:
    # Une fenêtre PowerShell ouverte avant l'installation ne connaît pas encore gh : d'abord son dossier habituel
    usual = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "GitHub CLI" / "gh.exe"
    return str(usual) if usual.is_file() else shutil.which("gh")


def _run(gh: str, *args: str, text: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run([gh, *args], input=text, capture_output=True, encoding="utf-8", errors="replace",  # nosec B603
                          env=os.environ | {"GH_PROMPT_DISABLED": "1", "NO_COLOR": "1"})


def create(repo: str, version: str, files: list[Path], text: str) -> str:
    """Crée le brouillon et renvoie son adresse ; ValueError dit pourquoi ce n'est pas possible."""
    gh = find_gh()
    if gh is None:
        raise ValueError("gh n'est pas installé (winget install --id GitHub.cli --exact)")
    if _run(gh, "auth", "status", "--hostname", "github.com").returncode:
        raise ValueError("gh n'est pas connecté à GitHub (gh auth login)")
    tag = f"v{version}"
    if not _run(gh, "release", "view", tag, "--repo", repo).returncode:
        raise ValueError(f"une release {tag} existe déjà, elle n'a pas été modifiée")
    r = _run(gh, "release", "create", tag, *map(str, files), "--repo", repo, "--draft", "--verify-tag",
             "--title", tag, "--notes-file", "-", text=text)
    if r.returncode:
        raise ValueError(f"gh a répondu : {r.stderr.strip() or r.returncode}")
    return r.stdout.strip()
