"""Chemins de l'application et expansion des variables Windows."""
from __future__ import annotations

import os
import re
from pathlib import Path

from supcleaner import APP_NAME

_ENV_RE = re.compile(r"%([^%]+)%")


def expand_vars(text: str) -> str:
    """Remplace %VAR% (insensible à la casse, comme Windows), sans toucher aux séparateurs."""
    env = {k.upper(): v for k, v in os.environ.items()}

    def repl(m: re.Match) -> str:
        return env.get(m.group(1).upper(), m.group(0))

    return _ENV_RE.sub(repl, text)


def expand(path: str) -> str:
    """Chemin utilisable sur ce système : variables développées."""
    out = os.path.expanduser(expand_vars(path))
    if os.sep != "\\":  # hors Windows (tests) : séparateurs Unix
        out = out.replace("\\", os.sep)
    return out


OLD_NAMES = ("SCleaner", "PCClean")  # anciens noms : versions 0.5 à 0.12, puis 0.1 à 0.4
# Fichiers qui prouvent qu'un dossier est le nôtre : un autre logiciel s'appelle aussi SCleaner
OUR_FILES = ("settings.json", "history.db", "scleaner.log", "pcclean.log")


def data_dir() -> Path:
    """Dossier de données de l'appli : %LOCALAPPDATA%\\SUpCleaner (repris des anciens noms)."""
    base = Path(os.environ.get("LOCALAPPDATA") or os.path.join(Path.home(), ".local", "share"))
    d = base / APP_NAME
    if not d.exists():
        for name in OLD_NAMES:
            if any((base / name / f).is_file() for f in OUR_FILES):
                _migrate(base / name, d)
                break
    d.mkdir(parents=True, exist_ok=True)
    return d


def _migrate(old: Path, new: Path) -> None:
    """Déplace les données de l'ancien nom (réglages, historique, sauvegardes, winapp2.ini)."""
    import shutil
    try:
        shutil.move(str(old), str(new))
    except OSError:
        shutil.copytree(old, new, dirs_exist_ok=True)  # dossier verrouillé : on copie
    # Les sauvegardes du démarrage mémorisent des chemins absolus vers l'ancien dossier
    bk = new / "startup_backup.json"
    if bk.exists():
        txt = bk.read_text(encoding="utf-8")
        esc = lambda p: str(p).replace("\\", "\\\\")  # chemins échappés dans le JSON
        bk.write_text(txt.replace(esc(old), esc(new)).replace(str(old), str(new)), encoding="utf-8")
    for log in ("scleaner", "pcclean"):
        old_log = new / f"{log}.log"
        if old_log.exists():
            old_log.replace(new / f"{log}-ancien.log")
