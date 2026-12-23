"""Classe de base d'une règle de nettoyage et contexte d'exécution."""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Callable

import psutil

from supcleaner.core.config import Settings
from supcleaner.core.models import CleanReport, ScanEntry


@dataclass
class Context:
    settings: Settings
    is_admin: bool = False
    progress: Callable[[str], None] = lambda msg: None
    cancel: threading.Event = field(default_factory=threading.Event)
    _procs: set[str] | None = None

    def running_processes(self) -> set[str]:
        """Noms des processus en cours (minuscules), mis en cache pour l'analyse."""
        if self._procs is None:
            names = set()
            for p in psutil.process_iter(["name"]):
                n = p.info.get("name")
                if n:
                    names.add(n.lower())
            self._procs = names
        return self._procs

    def refresh_processes(self) -> None:
        self._procs = None


class Rule:
    """Une case à cocher dans l'onglet Nettoyage."""

    id: str = ""
    name: str = ""
    section: str = ""       # Windows / Navigateurs / Applications
    group: str = ""         # ex. « Google Chrome », « Discord »
    default: bool = True
    admin: bool = False
    warning: str = ""
    processes: list[str] = []  # si l'un tourne, la règle est ignorée

    origin: str = "intégrée"  # ou « winapp2 »
    sensitive: str = ""       # non vide : demande une confirmation avant un nettoyage réel

    @property
    def label(self) -> str:
        return f"{self.group} › {self.name}" if self.group else self.name

    def available(self) -> bool:
        """La règle concerne-t-elle ce PC (logiciel installé...) ?"""
        return True

    def blocking_process(self, ctx: Context) -> str | None:
        if not self.processes:
            return None
        running = ctx.running_processes()
        for p in self.processes:
            if p.lower() in running:
                return p
        return None

    def new_entry(self) -> ScanEntry:
        return ScanEntry(self.id, self.name, self.section)

    def scan(self, ctx: Context) -> ScanEntry:
        raise NotImplementedError

    def clean(self, entry: ScanEntry, ctx: Context, report: CleanReport) -> None:
        raise NotImplementedError
