"""Points de restauration du système (18) : liste, création, suppression.

Un point de restauration est un instantané des fichiers système, des pilotes et du registre,
pris par Windows (service VSS). Il permet de revenir en arrière après une installation ou un
réglage qui pose problème ; il ne sauvegarde pas les documents personnels.
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from supcleaner.core import ps

KINDS = {0: "Installation d'application", 1: "Désinstallation d'application", 7: "Point automatique",
         10: "Installation de pilote", 12: "Modification des paramètres", 13: "Opération annulée"}

LIST_PS = ("Get-ComputerRestorePoint | Select-Object SequenceNumber, Description, RestorePointType, "
           "@{n='Created';e={$_.ConvertToDateTime($_.CreationTime).ToString('o')}}")

# Liste des volumes protégés tenue par Windows (même source que la fenêtre « Protection du système »)
STATUS_PS = (r"$v=(Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\SPP\Clients' "
             r"-ErrorAction SilentlyContinue).'{09F7EDC5-294E-4180-AF6A-FB0E6A0E9513}'; "
             r"[pscustomobject]@{Volumes=@($v); System=$env:SystemDrive}")

FREQ_KEY = r"HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\SystemRestore"


@dataclass
class RestorePoint:
    seq: int
    description: str
    kind: str
    created: datetime | None


def parse_points(rows: list[dict]) -> list[RestorePoint]:
    out = []
    for r in rows:
        try:
            created: datetime | None = datetime.fromisoformat(str(r.get("Created")))
        except ValueError:
            created = None
        k = r.get("RestorePointType")
        out.append(RestorePoint(int(r["SequenceNumber"]), str(r.get("Description") or ""),
                                KINDS.get(k, f"Type {k}") if isinstance(k, int) else "", created))
    return sorted(out, key=lambda p: p.seq)


def list_points() -> list[RestorePoint]:
    return parse_points(ps.run_json(LIST_PS))


def parse_status(row: dict) -> tuple[bool, str]:
    """(protection active sur le disque système, lettre du disque système)."""
    system = str(row.get("System") or "C:").rstrip(":\\").upper()
    letters: set[str] = set()
    for v in row.get("Volumes") or []:
        letters.update(m.upper() for m in re.findall(r"\(([A-Za-z])%3A\)", str(v)))
    return system in letters, system


def status() -> tuple[bool, str]:
    rows = ps.run_json(STATUS_PS)
    return parse_status(rows[0] if rows else {})


def enable(letter: str) -> None:
    if not re.fullmatch(r"[A-Za-z]", letter):
        raise ValueError("lettre de lecteur invalide")
    ps.run(f"Enable-ComputerRestore -Drive {ps.quote(letter.upper() + ':' + chr(92))}")


def create_script(description: str) -> str:
    """Checkpoint-Computer, en levant temporairement la limite « un point par 24 h ».

    Par défaut, Windows ignore silencieusement une création si un point a moins de 24 h
    (valeur SystemRestorePointCreationFrequency). On met cette valeur à 0 le temps de la
    création, puis on remet exactement l'état d'avant, même en cas d'erreur.
    """
    return (f"$k='{FREQ_KEY}'; $n='SystemRestorePointCreationFrequency';"
            "$old=(Get-ItemProperty $k -Name $n -ErrorAction SilentlyContinue).$n;"
            "if (-not (Test-Path $k)) { New-Item $k -Force | Out-Null };"
            "Set-ItemProperty $k -Name $n -Value 0 -Type DWord;"
            f"try {{ Checkpoint-Computer -Description {ps.quote(description[:200])} "
            "-RestorePointType MODIFY_SETTINGS -WarningAction Stop }"
            "finally { if ($null -eq $old) { Remove-ItemProperty $k -Name $n -ErrorAction SilentlyContinue }"
            " else { Set-ItemProperty $k -Name $n -Value $old -Type DWord } }")


def create(description: str = "SUpCleaner") -> RestorePoint:
    before = {p.seq for p in list_points()}
    ps.run(create_script(description), timeout=900)
    new = [p for p in list_points() if p.seq not in before]
    if not new:
        raise RuntimeError("Windows n'a pas créé le point de restauration (protection du système "
                           "désactivée, ou espace réservé insuffisant).")
    return new[-1]


def _sr_remove(seq: int) -> None:
    """API officielle de Windows (srclient.dll) pour supprimer un point précis."""
    if sys.platform != "win32":
        raise OSError("disponible uniquement sous Windows")
    import ctypes
    res = ctypes.WinDLL("srclient.dll").SRRemoveRestorePoint(ctypes.c_uint32(seq))
    if res != 0:
        raise OSError(f"SRRemoveRestorePoint : {ctypes.FormatError(res)} (code {res})")


def delete(seqs: list[int], points: list[RestorePoint],
           remover: Callable[[int], None] = _sr_remove) -> list[int]:
    """Supprime les points demandés, sauf le plus récent, toujours conservé. Renvoie les supprimés."""
    if not points:
        return []
    newest = max(p.seq for p in points)
    known = {p.seq for p in points}
    done = []
    for s in seqs:
        if s == newest or s not in known:
            continue
        remover(s)
        done.append(s)
    return done
