"""Volumes, TRIM et optimisation des disques (26).

Défragmenter : sur un disque dur (HDD), un fichier peut être éparpillé en morceaux sur le
plateau ; la tête de lecture doit alors sauter de l'un à l'autre. La défragmentation
regroupe les morceaux pour accélérer la lecture.
TRIM : sur un SSD, il n'y a pas de tête de lecture, la défragmentation n'apporte rien et
use la mémoire. Le SSD doit en revanche savoir quels blocs ne servent plus (fichiers
supprimés) pour les effacer à l'avance et garder des écritures rapides : c'est la commande
TRIM. « Optimize-Volume » (l'outil officiel de Windows) choisit seul la bonne opération.
"""
from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from supcleaner.core import ps
from supcleaner.core.stream import OEM, run_stream
from supcleaner.core.sysbin import FSUTIL, POWERSHELL

VOLUMES_PS = r"""
$sys=$env:SystemDrive.TrimEnd(':')
Get-Volume | Where-Object { $_.DriveLetter -and $_.DriveType -in 'Fixed','Removable' } | ForEach-Object {
  $p=Get-Partition -DriveLetter $_.DriveLetter -ErrorAction SilentlyContinue
  $pd=$null; if ($p) { $pd=Get-PhysicalDisk | Where-Object { $_.DeviceId -eq "$($p.DiskNumber)" } | Select-Object -First 1 }
  [pscustomobject]@{Letter="$($_.DriveLetter)"; Label=$_.FileSystemLabel; FS=$_.FileSystem; Size=$_.Size;
    Free=$_.SizeRemaining; Type="$($_.DriveType)"; Media="$($pd.MediaType)"; Bus="$($pd.BusType)";
    System=("$($_.DriveLetter)" -eq $sys)}
}
"""

SCHEDULE_PS = r"""
$t=Get-ScheduledTask -TaskPath '\Microsoft\Windows\Defrag\' -TaskName ScheduledDefrag -ErrorAction SilentlyContinue
if ($t) { $i=$t | Get-ScheduledTaskInfo
  [pscustomobject]@{State="$($t.State)"; Last=$i.LastRunTime.ToString('o'); Next=$(if ($i.NextRunTime) { $i.NextRunTime.ToString('o') })} }
"""


@dataclass
class Volume:
    letter: str
    label: str
    fs: str
    size: int
    free: int
    media: str        # "SSD", "HDD" ou "" (inconnu)
    bus: str
    removable: bool
    system: bool

    @property
    def kind(self) -> str:
        base = {"SSD": "SSD", "HDD": "Disque dur"}.get(self.media, "Type inconnu")
        return base + (" amovible" if self.removable or self.bus == "USB" else "")


def parse_volumes(rows: list[dict]) -> list[Volume]:
    out = []
    for r in rows:
        letter = str(r.get("Letter") or "").upper()
        if not re.fullmatch(r"[A-Z]", letter):
            continue
        media = str(r.get("Media") or "")
        out.append(Volume(letter, str(r.get("Label") or ""), str(r.get("FS") or ""),
                          int(r.get("Size") or 0), int(r.get("Free") or 0),
                          media if media in ("SSD", "HDD") else "", str(r.get("Bus") or ""),
                          str(r.get("Type")) == "Removable", bool(r.get("System"))))
    return sorted(out, key=lambda v: v.letter)


def volumes() -> list[Volume]:
    return parse_volumes(ps.run_json(VOLUMES_PS))


def parse_trim(text: str) -> bool | None:
    """Sortie de « fsutil behavior query DisableDeleteNotify » (traduite selon la langue de Windows).

    Seul le chiffre compte : DisableDeleteNotify = 0 veut dire TRIM actif.
    """
    for line in text.splitlines():
        if "NTFS" in line.upper():
            m = re.search(r"=\s*(\d)", line)
            if m:
                return m.group(1) == "0"
    m = re.search(r"DisableDeleteNotify\s*=\s*(\d)", text)
    return m.group(1) == "0" if m else None


def trim_enabled() -> bool | None:
    out: list[str] = []
    run_stream([FSUTIL, "behavior", "query", "DisableDeleteNotify"], out.append, encoding=OEM)
    return parse_trim("".join(out))


@dataclass
class Schedule:
    enabled: bool
    last: datetime | None
    next: datetime | None


def parse_schedule(row: dict | None) -> Schedule | None:
    if not row:
        return None

    def dt(v) -> datetime | None:
        try:
            d = datetime.fromisoformat(str(v))
        except ValueError:
            return None
        return d if d.year >= 2000 else None   # 1999 = jamais exécutée
    return Schedule(str(row.get("State")) != "Disabled", dt(row.get("Last")), dt(row.get("Next")))


def schedule() -> Schedule | None:
    rows = ps.run_json(SCHEDULE_PS)
    return parse_schedule(rows[0] if rows else None)


NOT_SUPPORTED = 50   # code de sortie choisi ici : Windows a répondu « Not Supported »


def unsupported_reason(v: Volume) -> str:
    """Pourquoi Windows ne sait pas optimiser ce lecteur ; texte vide s'il sait le faire.

    D'après la documentation de Microsoft : Optimize-Volume ne fait rien sur un support amovible en FAT, et
    defrag n'accepte que NTFS, ReFS, FAT et FAT32 (donc pas exFAT).
    """
    fs = v.fs.upper()
    if not fs:
        return f"{v.letter}: n'a pas de système de fichiers lisible (lecteur vide, verrouillé ou non formaté)."
    if fs not in ("NTFS", "REFS", "FAT", "FAT32") or (v.removable and fs.startswith("FAT")):
        where = "un support amovible (clé USB, carte mémoire) en" if v.removable else "un lecteur en"
        return (f"Windows ne propose aucune optimisation pour {where} {v.fs}. "
                "C'est normal, il n'y a rien à faire.")
    return ""


def action_for(v: Volume) -> str:
    if unsupported_reason(v):
        return "Aucune (non pris en charge)"
    if v.media == "SSD":
        return "TRIM"
    if v.media == "HDD":
        return "Défragmentation"
    return "Choisie par Windows"


def optimize_args(letter: str) -> list[str]:
    if not re.fullmatch(r"[A-Za-z]", letter):
        raise ValueError("lettre de lecteur invalide")
    # « StorageWMI 1 » : réponse « Not Supported », identique dans toutes les langues de Windows
    script = (ps.PREFIX + f"try {{ Optimize-Volume -DriveLetter {letter.upper()} -Verbose -ErrorAction Stop 4>&1 | "
              "ForEach-Object { $_.ToString() } } catch { "
              f"if ($_.FullyQualifiedErrorId -like 'StorageWMI 1,*') {{ exit {NOT_SUPPORTED} }}; "
              "$_.Exception.Message; exit 1 }")
    return [POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script]


def optimize(letter: str, on_text: Callable[[str], None], cancel: threading.Event | None = None) -> int:
    """Optimize-Volume : TRIM pour un SSD, défragmentation pour un disque dur.

    Renvoie 0 si tout va bien, NOT_SUPPORTED si Windows ne sait pas optimiser ce lecteur, -1 si annulé.
    """
    return run_stream(optimize_args(letter), on_text, cancel)
