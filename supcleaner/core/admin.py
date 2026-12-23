"""Détection des droits administrateur et relance élevée (UAC)."""
from __future__ import annotations

import os
import sys

IS_WINDOWS = sys.platform == "win32"


def is_admin() -> bool:
    if IS_WINDOWS:
        import ctypes
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except OSError:
            return False
    return hasattr(os, "geteuid") and os.geteuid() == 0


# Ajouté à la relance élevée : si elle n'obtient pas les droits (UAC désactivé), elle n'en redemande pas une autre
RELAUNCHED = "--relaunched"


def wants_admin(argv: list[str]) -> bool:
    """Faut-il demander les droits au démarrage ? Toujours pour l'exécutable, sur demande depuis les sources."""
    if RELAUNCHED in argv:
        return False
    return "--admin" in argv or bool(getattr(sys, "frozen", False))


def relaunch_as_admin() -> bool:
    """Relance le programme avec élévation UAC. Renvoie True si la relance a démarré."""
    if not IS_WINDOWS:
        return False
    import ctypes
    from pathlib import Path
    # Le processus élevé démarre dans System32 : chemins absolus + dossier du projet.
    project_root = str(Path(__file__).resolve().parents[2])
    kept = [a for a in sys.argv[1:] if a not in ("--admin", RELAUNCHED)]
    extra = " ".join([f'"{a}"' for a in kept] + [RELAUNCHED])
    if getattr(sys, "frozen", False):  # exécutable PyInstaller
        exe, params = sys.executable, extra
    else:
        exe, params = sys.executable, f"-m supcleaner {extra}"
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, project_root, 1)
    return rc > 32
