"""Annonce des nouvelles versions de SUpCleaner (une question par jour au plus à GitHub).

Rien n'est téléchargé ni installé : l'application affiche seulement un bouton vers la page de la version.
La requête ne contient aucune donnée du PC ; comme toute visite d'un site, elle montre l'adresse IP.
"""
from __future__ import annotations

import json
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta

from supcleaner import __version__
from supcleaner.core import fs
from supcleaner.core.log import log
from supcleaner.core.paths import data_dir

REPO = "Solal-urien/SUpCleaner"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
EVERY = timedelta(days=1)
MAX_BYTES = 1_000_000          # une réponse normale fait quelques Ko

Version = tuple[int, int, int]


@dataclass
class Result:
    """newer : version plus récente que celle-ci, ou « » ; published : GitHub a au moins une version."""
    newer: str = ""
    published: bool = True


def parse(text: object) -> Version | None:
    """« v0.14.0 » -> (0, 14, 0). Tout autre format est ignoré (« 0.10 » > « 0.9 » : comparer des nombres)."""
    m = re.fullmatch(r"v?(\d{1,6})\.(\d{1,6})\.(\d{1,6})", str(text or "").strip(), re.ASCII)
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


def page(version: str) -> str:
    """Adresse construite ici, jamais reprise de la réponse : elle mène toujours à notre dépôt."""
    if parse(version) is None:
        raise ValueError("numéro de version invalide")
    return f"https://github.com/{REPO}/releases/tag/v{version.removeprefix('v')}"


def _newer(text: object) -> str:
    v, mine = parse(text), parse(__version__)
    return ".".join(map(str, v)) if v and mine and v > mine else ""


def check(timeout: float = 10) -> Result:
    """Interroge GitHub et mémorise la réponse. Erreur de réseau : exception (OSError ou ValueError)."""
    req = urllib.request.Request(API, headers={"User-Agent": "SUpCleaner", "Accept": "application/vnd.github+json"})
    try:
        # Sécurité (B310) : adresse https fixe, définie ci-dessus
        with urllib.request.urlopen(req, timeout=timeout) as r:  # nosec B310
            data = json.loads(r.read(MAX_BYTES).decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code != 404:       # 404 : aucune version publiée (les brouillons ne comptent pas)
            raise
        data = None
    tag = data.get("tag_name") if isinstance(data, dict) else None
    if data is not None and parse(tag) is None:
        raise ValueError("réponse de GitHub non reconnue")
    fs.write_json(_file(), {"date": datetime.now().isoformat(timespec="seconds"), "version": tag or ""})
    return Result(_newer(tag), data is not None)


def _file():
    return data_dir() / "new_version.json"


def _last() -> tuple[datetime | None, str]:
    try:
        raw = json.loads(_file().read_text(encoding="utf-8"))
        return datetime.fromisoformat(raw["date"]), str(raw["version"])
    except (OSError, ValueError, KeyError, TypeError):
        return None, ""


def daily() -> Result:
    """Au démarrage : réponse mémorisée si elle a moins d'un jour. Sans connexion, on se tait."""
    when, version = _last()
    if when is not None and timedelta(0) <= datetime.now() - when < EVERY:
        return Result(_newer(version))
    try:
        return check()
    except (OSError, ValueError) as e:
        log.info("Nouvelle version non vérifiée : %s", type(e).__name__)
        return Result(_newer(version))


def open_page(version: str) -> None:
    """Ouvre la page de la version dans le navigateur.

    On passe par l'Explorateur, qui tourne avec les droits normaux : ouvert directement par
    SUpCleaner, le navigateur pourrait hériter des droits administrateur.
    """
    url = page(version)
    if sys.platform == "win32":
        from supcleaner.core import sysbin
        sysbin.launch([sysbin.EXPLORER, url])
    else:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl(url))
