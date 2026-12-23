"""Journal de l'application : %LOCALAPPDATA%\\SUpCleaner\\supcleaner.log.

Capture les erreurs Python non gérées (fil principal et threads) et les
avertissements de Qt, pour que le rapport de diagnostic puisse les montrer.
"""
from __future__ import annotations

import logging
import logging.handlers
import os
import re
import sys
import threading

from supcleaner import __version__
from supcleaner.core.paths import data_dir

log = logging.getLogger("supcleaner")


def log_path():
    return data_dir() / "supcleaner.log"


def setup() -> None:
    if log.handlers:
        return
    log.setLevel(logging.INFO)
    h = logging.handlers.RotatingFileHandler(log_path(), maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(threadName)s] %(message)s",
                                     "%Y-%m-%d %H:%M:%S"))
    log.addHandler(h)

    def excepthook(exc_type, exc, tb):
        log.error("Erreur non gérée", exc_info=(exc_type, exc, tb))
        sys.__excepthook__(exc_type, exc, tb)

    def thread_hook(args):
        log.error("Erreur non gérée dans un thread", exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    sys.excepthook = excepthook
    threading.excepthook = thread_hook


def install_qt_handler() -> None:
    """Redirige les messages de Qt (avertissements, erreurs) vers le journal."""
    from PySide6.QtCore import QtMsgType, qInstallMessageHandler

    levels = {QtMsgType.QtDebugMsg: logging.DEBUG, QtMsgType.QtInfoMsg: logging.INFO,
              QtMsgType.QtWarningMsg: logging.WARNING, QtMsgType.QtCriticalMsg: logging.ERROR,
              QtMsgType.QtFatalMsg: logging.CRITICAL}

    def handler(mode, context, message):
        if "propagateSizeHints" in message:  # bruit connu, sans conséquence
            return
        where = f" ({context.function})" if getattr(context, "function", None) else ""
        log.log(levels.get(mode, logging.WARNING), f"Qt : {message}{where}")
        if sys.stderr is not None:           # absent sans console (SUpCleaner.exe, pythonw)
            sys.stderr.write(message + "\n")

    qInstallMessageHandler(handler)


# ---------------------------------------------------------------------------
# Anonymisation
# ---------------------------------------------------------------------------
# Un dossier peut contenir des espaces (« C:\\Users\\Jean Dupont\\... ») : il est reconnu à la barre
# oblique qui le suit (jamais précédée d'une espace). Le dernier élément va jusqu'à son extension, sinon jusqu'au premier espace.
_WIN_PATH = re.compile(r"""(?ix) \b[a-z]:\\+
    (?: [^\\/:*?"<>|\r\n]* [^\s\\/:*?"<>|] \\+ )*
    (?: [^\\/:*?"'<>|\r\n]*? \.\w{1,8}\b | [^\s\\/:*?"'<>|,;)]* )""")
_UNC = re.compile(r"\\\\[^\s\"'<>|]+")


def sanitize(text: str) -> str:
    """Retire chemins, nom d'utilisateur et nom du PC d'un texte.

    Les fichiers du projet restent lisibles (« <projet>\\supcleaner\\gui\\x.py ») pour le débogage.
    """
    from pathlib import Path
    project = str(Path(__file__).resolve().parents[2])
    out = re.sub(re.escape(project), "<projet>", text, flags=re.I)
    out = _WIN_PATH.sub("<chemin>", out)
    out = _UNC.sub("<chemin>", out)
    home = os.path.expanduser("~")
    if len(home) > 3:
        out = out.replace(home, "<chemin>")
    for var in ("USERNAME", "COMPUTERNAME", "USERDOMAIN"):
        v = os.environ.get(var)
        if v and len(v) >= 3:
            out = re.sub(re.escape(v), f"<{var.lower()}>", out, flags=re.I)
    return out


def start_message() -> str:
    """Première ligne écrite à chaque lancement ; recent() s'en sert pour repérer la version."""
    return f"Démarrage de SUpCleaner {__version__},"


def recent(levels=("WARNING", "ERROR", "CRITICAL"), limit: int = 60) -> tuple[list[str], int]:
    """(lignes importantes du journal, anonymisées ; nombre d'alertes plus anciennes masquées).

    Seules comptent les alertes écrites depuis l'installation de la version actuelle : une
    erreur d'une ancienne version concerne souvent du code corrigé ou supprimé depuis.
    """
    p = log_path()
    if not p.exists():
        return [], 0
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    first = next((i for i, line in enumerate(lines) if start_message() in line), 0)
    alert = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d (?:" + "|".join(levels) + ") ")
    hidden = sum(bool(alert.match(line)) for line in lines[:first])
    keep, in_block = [], False
    for line in lines[first:]:
        head = re.match(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d (\w+) ", line)
        if head:
            in_block = head.group(1) in levels
            if in_block:
                keep.append(line)
        elif in_block:
            keep.append(line)
    return [sanitize(l) for l in keep[-limit:]], hidden
