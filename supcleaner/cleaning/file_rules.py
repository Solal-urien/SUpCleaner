"""Règles « fichiers » décrites en YAML (Windows et applications tierces), fonctions 1 et 3.

Format d'une règle :

    - id: discord_cache
      group: Discord
      name: Cache
      default: true
      admin: false
      processes: [Discord.exe]
      warning: ""
      targets:
        - path: "%APPDATA%\\discord\\Cache"   # jokers * autorisés dans le chemin
          pattern: "*"                        # filtre sur le nom de fichier
          recursive: true
          min_age_hours: 0                    # "temp" = valeur des paramètres
"""
from __future__ import annotations

import glob
from pathlib import Path

import yaml

from supcleaner.cleaning.base import Context, Rule
from supcleaner.core import fs
from supcleaner.core.models import CleanReport, ScanEntry
from supcleaner.core.paths import expand

RULES_DIR = Path(__file__).parent / "rules"


class FileRule(Rule):
    def __init__(self, data: dict, section: str):
        self.id = data["id"]
        self.name = data["name"]
        self.group = data.get("group", "")
        self.section = section
        self.default = bool(data.get("default", True))
        self.admin = bool(data.get("admin", False))
        self.warning = data.get("warning", "") or ""
        self.processes = list(data.get("processes", []))
        self.targets = data["targets"]

    def _roots(self, target: dict) -> list[Path]:
        p = expand(target["path"])
        if any(ch in p for ch in "*?["):
            return [Path(x) for x in glob.glob(p)]
        return [Path(p)]

    def available(self) -> bool:
        return any(r.exists() for t in self.targets for r in self._roots(t))

    def scan(self, ctx: Context) -> ScanEntry:
        entry = self.new_entry()
        if self.admin and not ctx.is_admin:
            entry.skipped_reason = "Droits administrateur requis"
            return entry
        proc = self.blocking_process(ctx)
        if proc:
            entry.skipped_reason = f"{proc} est en cours d'exécution"
            return entry
        seen: set[Path] = set()
        for t in self.targets:
            age = t.get("min_age_hours", 0)
            if age == "temp":
                age = ctx.settings.temp_min_age_hours
            for root in self._roots(t):
                for path, size in fs.iter_files(root, t.get("pattern", "*"),
                                                t.get("recursive", True), float(age)):
                    if ctx.cancel.is_set():
                        return entry
                    if path in seen:
                        continue
                    seen.add(path)
                    entry.add(path, size)
        return entry

    def clean(self, entry: ScanEntry, ctx: Context, report: CleanReport) -> None:
        freed = 0
        for path in entry.files:
            if ctx.cancel.is_set():
                break
            if report.simulated:
                try:
                    freed += fs.size_of(path)
                    report.files_deleted += 1
                except OSError:
                    pass
                continue
            try:
                freed += fs.delete_file(path, ctx.settings.secure_passes)
                report.files_deleted += 1
            except FileNotFoundError:
                pass
            except OSError as e:  # fichier verrouillé : normal pour certains temp
                report.errors.append(f"{path} : {e.strerror or e}")
        if not report.simulated:
            for t in self.targets:
                if t.get("recursive", True) and fs.matches_all(t.get("pattern", "*")):
                    for root in self._roots(t):
                        fs.remove_empty_dirs(root)
        report.bytes_freed += freed
        report.per_rule[self.label] = freed


def load_file_rules() -> list[Rule]:
    rules: list[Rule] = []
    for fname, section in (("windows.yaml", "Windows"), ("apps.yaml", "Applications")):
        data = yaml.safe_load((RULES_DIR / fname).read_text(encoding="utf-8")) or []
        rules.extend(FileRule(d, section) for d in data)
    # Fichier optionnel pour tes propres règles (même format)
    from supcleaner.core.paths import data_dir
    custom = data_dir() / "custom_rules.yaml"
    if custom.exists():
        data = yaml.safe_load(custom.read_text(encoding="utf-8")) or []
        rules.extend(FileRule(d, "Applications") for d in data)
    return rules
