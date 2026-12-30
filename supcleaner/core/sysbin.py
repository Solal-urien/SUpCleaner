"""Chemins complets des outils système.

SUpCleaner tourne souvent en administrateur : appeler « powershell » ou « reg » par leur
seul nom laisserait Windows chercher dans le PATH, où un faux programme pourrait
s'intercaler. On vise donc toujours l'exemplaire de C:\\Windows\\System32.
"""
from __future__ import annotations

import os

ROOT = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\Windows"
SYS32 = os.path.join(ROOT, "System32")

POWERSHELL = os.path.join(SYS32, "WindowsPowerShell", "v1.0", "powershell.exe")
REG = os.path.join(SYS32, "reg.exe")
IPCONFIG = os.path.join(SYS32, "ipconfig.exe")
EXPLORER = os.path.join(ROOT, "explorer.exe")
# Dans les scripts PowerShell (résolu par PowerShell lui-même, hors PATH) :
PS_SC = r'& "$env:SystemRoot\System32\sc.exe"'


def show_in_explorer(path: str, select: bool = True) -> None:
    """Ouvre l'Explorateur sur un dossier, ou sur le dossier parent avec le fichier sélectionné."""
    import subprocess  # nosec B404
    target = os.path.normpath(path)
    args = [EXPLORER, "/select,", target] if select else [EXPLORER, target]
    # Sécurité (B603) : explorer.exe de Windows (chemin complet) ouvre un dossier, rien n'est exécuté
    subprocess.Popen(args)  # nosec B603
FSUTIL = os.path.join(SYS32, "fsutil.exe")
CIPHER = os.path.join(SYS32, "cipher.exe")
RSTRUI = os.path.join(SYS32, "rstrui.exe")      # fenêtre « Restauration du système »
DFRGUI = os.path.join(SYS32, "dfrgui.exe")      # fenêtre « Optimiser les lecteurs »
POWERCFG = os.path.join(SYS32, "powercfg.exe")
SHUTDOWN = os.path.join(SYS32, "shutdown.exe")
MMC = os.path.join(SYS32, "mmc.exe")
CTTUNE = os.path.join(SYS32, "cttune.exe")      # réglage du lissage des polices (ClearType)
UAC_SETTINGS = os.path.join(SYS32, "UserAccountControlSettings.exe")   # réglage du contrôle de compte


def launch(args: list[str]) -> None:
    """Ouvre un outil de Windows (chemin complet en premier) sans attendre sa fermeture."""
    import subprocess  # nosec B404
    # Sécurité (B603) : outil de Windows par chemin complet, arguments fournis par SUpCleaner
    subprocess.Popen(args)  # nosec B603
