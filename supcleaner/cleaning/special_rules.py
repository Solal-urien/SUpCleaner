"""Règles Windows qui ne sont pas de simples fichiers : corbeille, cache DNS."""
from __future__ import annotations

import ctypes
# Sécurité (B404) : ipconfig appelé par chemin complet
import subprocess  # nosec B404
import sys
import time

from pathlib import Path

from supcleaner.cleaning.base import Context, Rule
from supcleaner.core import fs, ps, sysbin
from supcleaner.core.models import CleanReport, ScanEntry, human_size
from supcleaner.core.paths import expand

IS_WIN = sys.platform == "win32"


class _SHQUERYRBINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint32), ("i64Size", ctypes.c_int64),
                ("i64NumItems", ctypes.c_int64)]


class RecycleBinRule(Rule):
    id = "win_recycle_bin"
    name = "Corbeille"
    section = "Windows"
    group = "Système"
    default = False              # filet de sécurité des autres pages : à vider en connaissance de cause
    warning = "Vérifiez son contenu avant : les restes, doublons et programmes retirés par SUpCleaner y sont."

    def available(self) -> bool:
        return IS_WIN

    def scan(self, ctx: Context) -> ScanEntry:
        entry = self.new_entry()
        info = _SHQUERYRBINFO()
        info.cbSize = ctypes.sizeof(info)
        if ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(info)) == 0:
            entry.bytes = info.i64Size
            entry.items = info.i64NumItems
        return entry

    def clean(self, entry: ScanEntry, ctx: Context, report: CleanReport) -> None:
        if entry.items and not report.simulated:
            # SHERB_NOCONFIRMATION | SHERB_NOPROGRESSUI | SHERB_NOSOUND
            hr = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 0x7)
            if hr not in (0, -2147418113):  # S_OK, E_UNEXPECTED (déjà vide)
                report.errors.append(f"Corbeille : code {hr:#x}")
                return
        report.bytes_freed += entry.bytes
        report.items_deleted += entry.items
        report.per_rule["Corbeille"] = entry.bytes


class DnsCacheRule(Rule):
    id = "win_dns_cache"
    name = "Cache DNS"
    section = "Windows"
    group = "Réseau"
    default = False

    def available(self) -> bool:
        return IS_WIN

    def scan(self, ctx: Context) -> ScanEntry:
        e = self.new_entry()
        e.items = 1
        e.note = "Vidage du cache de résolution de noms"
        return e

    def clean(self, entry: ScanEntry, ctx: Context, report: CleanReport) -> None:
        if not report.simulated:
            # Sécurité (B603) : ipconfig de System32, arguments fixes
            r = subprocess.run([sysbin.IPCONFIG, "/flushdns"], capture_output=True,  # nosec B603
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if r.returncode:
                report.errors.append("Cache DNS : échec de ipconfig /flushdns")
                return
        report.items_deleted += 1


class DeliveryOptimizationRule(Rule):
    """Cache de l'optimisation de distribution (Windows Update).

    Le nettoyage passe par la commande officielle Delete-DeliveryOptimizationCache,
    qui gère elle-même les téléchargements en cours, au lieu de supprimer les fichiers.
    """
    id = "win_delivery_opt"
    name = "Cache de l'optimisation de distribution"
    section = "Windows"
    group = "Système"
    admin = True
    folder = r"%WINDIR%\ServiceProfiles\NetworkService\AppData\Local\Microsoft\Windows\DeliveryOptimization\Cache"
    wait_s = 30

    def available(self) -> bool:
        return IS_WIN

    def scan(self, ctx: Context) -> ScanEntry:
        entry = self.new_entry()
        if not ctx.is_admin:
            entry.skipped_reason = "Droits administrateur requis"
            return entry
        for path, size in fs.iter_files(Path(expand(self.folder))):
            entry.add(path, size)
        entry.note = "Nettoyé par la commande officielle de Windows"
        return entry

    def clean(self, entry: ScanEntry, ctx: Context, report: CleanReport) -> None:
        if report.simulated:
            report.bytes_freed += entry.bytes
            report.files_deleted += len(entry.files)
            report.per_rule[self.label] = entry.bytes
            return
        try:
            ps.run("Delete-DeliveryOptimizationCache -Force", timeout=600)
        except (ps.PowerShellError, OSError) as e:
            report.errors.append(f"Optimisation de distribution : {e}")
            return
        left = self._left()
        few = entry.bytes // 10                          # Windows garde toujours quelques petits fichiers
        for _ in range(self.wait_s):                     # le service finit de supprimer après la fin de la commande
            if sum(left) <= few:
                break
            time.sleep(1)
            left = self._left()
        remaining = sum(left)
        freed = max(0, entry.bytes - remaining)
        report.bytes_freed += freed
        report.files_deleted += max(0, len(entry.files) - len(left))
        report.per_rule[self.label] = freed
        if remaining > few:
            report.notes.append(f"{self.name} : {human_size(remaining)} encore présents. Windows finit souvent la "
                                "suppression un peu plus tard : refaites une analyse dans quelques minutes.")

    def _left(self) -> list[int]:
        return [size for _, size in fs.iter_files(Path(expand(self.folder)))]


def special_rules() -> list[Rule]:
    return [RecycleBinRule(), DnsCacheRule(), DeliveryOptimizationRule()]
