"""Mise en veille des programmes (8), à la manière du Performance Optimizer de CCleaner.

Un programme « en veille » ne démarre plus rien tout seul : ses entrées de démarrage et ses
tâches planifiées sont désactivées, ses services passent en démarrage manuel et sont arrêtés,
et ses processus d'arrière-plan (sans fenêtre) sont fermés. Le programme reste installé et
s'ouvre normalement si on le lance soi-même. « Réveiller » remet exactement l'état d'avant,
noté dans sleeping.json au moment de la mise en veille.
"""
from __future__ import annotations

import json
import ntpath
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

import psutil

from supcleaner import startup as st
from supcleaner.core import fs
from supcleaner.core import ps
from supcleaner.core.paths import data_dir
from supcleaner.perf.processes import Proc, is_caution, is_system
from supcleaner.uninstaller import Program, compact

ROOTS = ("program files (x86)", "program files", "programdata", "appdata\\local\\programs",
         "appdata\\local", "appdata\\roaming")


@dataclass
class AppGroup:
    key: str
    name: str
    publisher: str = ""
    items: list[st.StartupItem] = field(default_factory=list)   # éléments actifs au démarrage
    procs: list[Proc] = field(default_factory=list)              # processus sans fenêtre
    foreground: int = 0                                           # processus avec une fenêtre ouverte
    sleeping: bool = False
    caution: bool = False

    @property
    def ram(self) -> int:
        return sum(p.rss for p in self.procs)

    @property
    def cpu(self) -> float:
        return sum(p.cpu for p in self.procs)


# ---------------------------------------------------------------------------- regroupement
def _inside(child: str, parent: str) -> bool:
    c, p = ntpath.normcase(ntpath.normpath(child)), ntpath.normcase(ntpath.normpath(parent))
    return c == p or c.startswith(p.rstrip("\\") + "\\")


def _folder_key(exe: str) -> str:
    """Dossier de l'éditeur ou du logiciel, juste sous Program Files, AppData... ; sinon le nom de l'exe."""
    low = exe.replace("/", "\\").lower()
    parts = exe.replace("/", "\\").split("\\")
    for root in ROOTS:
        i = low.find("\\" + root + "\\")
        if i >= 0:
            depth = low[: i + len(root) + 2].count("\\")
            if depth < len(parts) - 1:
                return parts[depth]
    return _stem(exe)


def _stem(exe: str) -> str:
    """Nom de l'exécutable sans extension (chemins Windows, y compris dans les tests)."""
    return ntpath.splitext(ntpath.basename(exe))[0]


def resolve(exe: str, label: str, programs: list[Program]) -> tuple[str, str, str]:
    """(clé, nom affiché, éditeur) du programme auquel appartient un exécutable."""
    best = None
    for p in programs:
        if p.location and _inside(exe, p.location):
            if best is None or len(p.location) > len(best.location):
                best = p
    if best is None:
        stem = compact(_stem(exe))
        lab = compact(label)
        for p in programs:
            pn = compact(p.name)
            if len(pn) >= 4 and ((len(stem) >= 4 and (stem in pn or pn in stem)) or (len(lab) >= 4 and pn in lab)):
                best = p
                break
    if best is not None:
        uid = best.uid if (best.key or best.package) else best.name.lower()
        return "prog:" + uid, best.name, best.publisher
    folder = _folder_key(exe)
    return "dir:" + folder.lower(), folder, ""


def _active(i: st.StartupItem) -> bool:
    if i.kind == st.KIND_SERVICE:
        return i.start_mode == "Auto" or "en cours" in i.scope
    return i.enabled and i.can_toggle


def group(programs: list[Program], items: list[st.StartupItem], procs: list[Proc],
          sleeping: dict | None = None) -> list[AppGroup]:
    groups: dict[str, AppGroup] = {}

    def get(exe: str, label: str) -> AppGroup:
        key, name, pub = resolve(exe, label, programs)
        g = groups.get(key)
        if g is None:
            g = groups[key] = AppGroup(key, name, pub)
        return g

    for i in items:
        if not i.exe or is_system(i.exe) or not _active(i):
            continue
        g = get(i.exe, i.display or i.name)
        g.items.append(i)
    for p in procs:
        if is_system(p.exe):
            continue
        g = get(p.exe, p.name)
        if p.has_window:
            g.foreground += 1
        else:
            g.procs.append(p)
    for key, rec in (sleeping or {}).items():
        g = groups.get(key) or groups.setdefault(key, AppGroup(key, rec.get("name", key), rec.get("publisher", "")))
        g.sleeping = True
    out = [g for g in groups.values() if g.items or g.procs or g.sleeping]
    for g in out:
        g.caution = is_caution(g.name, g.publisher, *(i.display for i in g.items), *(p.name for p in g.procs))
    return sorted(out, key=lambda g: (not g.sleeping, -(g.ram + 50_000_000 * len(g.items)), g.name.lower()))


# ---------------------------------------------------------------------------- état mémorisé
def state_file() -> Path:
    return data_dir() / "sleeping.json"


def load_state() -> dict:
    try:
        data = json.loads(state_file().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(data: dict) -> None:
    fs.write_json(state_file(), data)


# ---------------------------------------------------------------------------- actions système
def _check_service(name: str) -> str:
    if not re.fullmatch(r"[\w.\-$ ]{1,256}", name):
        raise ValueError(f"nom de service inattendu : {name!r}")
    return ps.quote(name)


def stop_service(name: str) -> None:
    ps.run(f"Stop-Service -Name {_check_service(name)} -Force -ErrorAction Stop")


def start_service(name: str) -> None:
    ps.run(f"Start-Service -Name {_check_service(name)} -ErrorAction Stop")


def end_process(p: Proc) -> None:
    """Ferme un processus, seulement si c'est bien le même (numéro réutilisable par Windows)."""
    try:
        proc = psutil.Process(p.pid)
        if abs(proc.create_time() - p.created) > 1:
            return
        proc.terminate()
        try:
            proc.wait(3)
        except psutil.TimeoutExpired:
            proc.kill()
    except psutil.NoSuchProcess:
        pass


@dataclass
class Ops:
    """Actions réelles ; remplaçables dans les tests."""
    set_enabled: Callable = st.set_enabled
    set_service_mode: Callable = st.set_service_mode
    stop_service: Callable = stop_service
    start_service: Callable = start_service
    end_process: Callable = end_process


# ---------------------------------------------------------------------------- veille / réveil
def sleep(g: AppGroup, ops: Ops | None = None) -> list[str]:
    """Met le programme en veille ; renvoie les erreurs (éléments laissés tels quels)."""
    ops = ops or Ops()
    state = load_state()
    rec = state.setdefault(g.key, {"name": g.name, "publisher": g.publisher,
                                   "at": datetime.now().isoformat(timespec="seconds"), "items": []})
    errors: list[str] = []
    for i in g.items:
        entry = {"item": asdict(i), "enabled": i.enabled, "mode": i.start_mode, "delayed": i.delayed,
                 "running": "en cours" in i.scope}
        try:
            changed = False
            if i.kind == st.KIND_SERVICE:
                if i.start_mode == "Auto":
                    ops.set_service_mode(i, "Manual")
                    changed = True     # à rétablir au réveil, même si l'arrêt qui suit est refusé
                if entry["running"]:
                    ops.stop_service(i.service)
            else:
                ops.set_enabled(i, False)
            changed = True
        except Exception as e:
            errors.append(f"{i.display} : {e}")
        if changed:
            rec["items"].append(entry)
            save_state(state)          # noté au fur et à mesure : rien n'est perdu en cas d'arrêt brutal
    if not rec["items"]:
        state.pop(g.key, None)
    save_state(state)
    for p in g.procs:
        try:
            ops.end_process(p)
        except Exception as e:
            errors.append(f"{p.name} : {e}")
    return errors


def wake(key: str, ops: Ops | None = None) -> list[str]:
    """Remet l'état noté avant la mise en veille ; ce qui échoue reste noté pour un nouvel essai."""
    ops = ops or Ops()
    state = load_state()
    rec = state.get(key)
    if not rec:
        return []
    errors: list[str] = []
    left = []
    for entry in rec.get("items", []):
        item = st.StartupItem(**entry["item"])
        try:
            if item.kind == st.KIND_SERVICE:
                if entry.get("mode") == "Auto":
                    ops.set_service_mode(item, "AutoDelayed" if entry.get("delayed") else "Auto")
                if entry.get("running"):
                    ops.start_service(item.service)
            elif entry.get("enabled"):
                ops.set_enabled(item, True)
        except Exception as e:
            errors.append(f"{item.display} : {e}")
            left.append(entry)
    if left:
        rec["items"] = left
    else:
        state.pop(key, None)
    save_state(state)
    return errors


def collect(programs: list[Program] | None = None) -> list[AppGroup]:
    from supcleaner import uninstaller
    from supcleaner.perf.processes import list_user_processes
    items, _ = st.collect(with_signatures=True)
    return group(programs if programs is not None else uninstaller.list_programs(), items,
                 list_user_processes(), load_state())
