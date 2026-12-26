"""Restauration à un instant donné (Windows 11, juin 2026) : lecture seule.

Windows copie chaque jour l'état complet du disque système (Windows, applications, fichiers) et garde ces
copies 72 h, pour revenir en arrière depuis l'environnement de récupération. SUpCleaner affiche l'état et
la place occupée ; le réglage se fait dans Paramètres > Système > Récupération.
"""
from __future__ import annotations

from dataclasses import dataclass

from supcleaner.core import ps, registry

KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Setup\Recovery\PITR"

# Copies instantanées (VSS) du disque système : la place est commune avec les points de restauration
SPACE_PS = (r"""$v=(Get-CimInstance Win32_Volume -Filter "DriveLetter='$env:SystemDrive'" -ErrorAction Stop).DeviceID; """
            r"$s=@(Get-CimInstance Win32_ShadowStorage -ErrorAction Stop | Where-Object { $_.Volume.DeviceID -eq $v }); "
            r"[pscustomobject]@{Used=[long]($s | Measure-Object UsedSpace -Sum).Sum}")


@dataclass(frozen=True)
class Pitr:
    present: bool                # la fonction existe sur ce Windows
    on: bool | None = None       # None : Windows n'a pas noté de choix
    used: int | None = None      # octets, points de restauration compris ; None : non lu


def status(is_admin: bool) -> Pitr:
    if not registry.REG.exists("HKLM", KEY):
        return Pitr(False)
    v = registry.REG.values("HKLM", KEY + r"\Settings").get("Active_UX")
    used = None
    if is_admin:
        try:
            rows = ps.run_json(SPACE_PS)
            used = int(rows[0]["Used"]) if rows else None
        except (ps.PowerShellError, OSError, ValueError, KeyError, TypeError):
            used = None          # l'état reste utile sans la place occupée
    return Pitr(True, bool(v) if isinstance(v, int) else None, used)
