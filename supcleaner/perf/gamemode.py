"""Mode jeu (11) : suspendre des programmes d'arrière-plan et passer en mode performances.

Suspendre un processus le fige : il ne prend plus de processeur, de disque ni de réseau, mais
garde son état et reprend exactement là où il en était. Sa mémoire n'est pas libérée tout de
suite ; Windows peut la déplacer vers le disque si le jeu en a besoin. L'état est noté dans
gamemode.json : si SUpCleaner se ferme ou plante, les processus sont repris au prochain lancement.
"""
from __future__ import annotations

import json
import re
import subprocess  # nosec B404
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

import psutil

from supcleaner.core import fs
from supcleaner.core.paths import data_dir
from supcleaner.core.sysbin import POWERCFG
from supcleaner.perf.processes import Proc, is_caution, is_system

HIGH = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
ULTIMATE = "e9a42b02-d5df-448d-aa00-03f14749eb61"

# Lanceurs de jeux, messagerie vocale, musique : on ne les propose jamais par défaut.
NEVER_SUGGEST = ("steam", "epicgames", "battle.net", "eadesktop", "origin", "ubisoft", "upc.exe", "gog",
                 "riot", "discord", "spotify", "obs", "nvidia", "xbox", "gamebar")
# Mises à jour, synchronisation, messageries de travail : bons candidats à la suspension.
SUGGEST = ("update", "updater", "onedrive", "dropbox", "googledrive", "teams", "olk", "outlook", "zoom",
           "adobe", "acrobat", "creative cloud", "wondershare", "ccleaner", "hpsupport", "hp smart",
           "hpcommrecovery", "ccxprocess", "agsservice", "msedgewebview2")


@dataclass
class PowerPlan:
    guid: str
    name: str
    active: bool


def parse_plans(text: str) -> list[PowerPlan]:
    """Sortie de « powercfg /list » (traduite) : seule la structure GUID (nom) * compte."""
    out = []
    for line in text.splitlines():
        m = re.search(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})"
                      r"\s*\(([^)]*)\)\s*(\*)?", line)
        if m:
            out.append(PowerPlan(m.group(1).lower(), m.group(2).strip(), bool(m.group(3))))
    return out


def _powercfg(*args: str) -> str:
    # Sécurité (B603) : powercfg.exe de System32, arguments fournis par SUpCleaner (GUID vérifiés)
    r = subprocess.run([POWERCFG, *args], capture_output=True, timeout=30,  # nosec B603
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    from supcleaner.core.stream import OEM, decode as _decode
    if r.returncode:
        raise OSError(_decode(r.stderr or r.stdout, OEM).strip() or f"powercfg a renvoyé le code {r.returncode}")
    return _decode(r.stdout, OEM)


def plans() -> list[PowerPlan]:
    return parse_plans(_powercfg("/list"))


def set_plan(guid: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", guid):
        raise ValueError("identifiant de mode d'alimentation invalide")
    _powercfg("/setactive", guid)


def best_plan(available: list[PowerPlan]) -> PowerPlan | None:
    """Performances optimales, sinon élevées. Absent sur beaucoup de portables récents (veille moderne)."""
    by = {p.guid: p for p in available}
    return by.get(ULTIMATE) or by.get(HIGH)


def windows_game_mode() -> bool | None:
    """Réglage « Mode Jeu » de Windows (activé par défaut si la valeur n'existe pas)."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\GameBar") as k:
            v, _ = winreg.QueryValueEx(k, "AutoGameModeEnabled")
            return bool(v)
    except FileNotFoundError:
        return True
    except (OSError, ImportError):
        return None


# ---------------------------------------------------------------------------- choix des processus
def can_suspend(p: Proc) -> tuple[bool, str]:
    if is_system(p.exe):
        return False, "Composant de Windows"
    if is_caution(p.name, p.exe):
        return False, "Sécurité ou matériel (son, pavé tactile, pilote)"
    return True, ""


def suggested(p: Proc) -> bool:
    t = f"{p.name} {p.exe}".lower()
    if any(k in t for k in NEVER_SUGGEST):
        return False
    return not p.has_window and any(k in t for k in SUGGEST)


# ---------------------------------------------------------------------------- état mémorisé
def state_file() -> Path:
    return data_dir() / "gamemode.json"


def load_state() -> dict | None:
    try:
        data = json.loads(state_file().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _save(data: dict) -> None:
    fs.write_json(state_file(), data)


def is_active() -> bool:
    return load_state() is not None


def _same(pid: int, created: float) -> psutil.Process | None:
    try:
        p = psutil.Process(pid)
        return p if abs(p.create_time() - created) <= 1 else None
    except psutil.Error:
        return None


@dataclass
class Ops:
    suspend: Callable[[int, float], None]
    resume: Callable[[int, float], None]
    plans: Callable[[], list[PowerPlan]] = plans
    set_plan: Callable[[str], None] = set_plan


def _suspend(pid: int, created: float) -> None:
    p = _same(pid, created)
    if p is not None:
        p.suspend()


def _resume(pid: int, created: float) -> None:
    p = _same(pid, created)
    if p is not None:
        p.resume()


def real_ops() -> Ops:
    return Ops(_suspend, _resume)


def start(chosen: list[Proc], use_power_plan: bool = True, ops: Ops | None = None) -> tuple[list[str], str]:
    """Active le mode jeu. Renvoie (erreurs, message sur l'alimentation)."""
    ops = ops or real_ops()
    if is_active():
        raise RuntimeError("Le mode jeu est déjà actif.")
    state: dict = {"at": datetime.now().isoformat(timespec="seconds"), "plan": None, "procs": []}
    power = ""
    if use_power_plan:
        try:
            avail = ops.plans()
            cur = next((p for p in avail if p.active), None)
            best = best_plan(avail)
            if best is None:
                power = ("Pas de mode « Performances élevées » sur ce PC (fréquent sur les portables récents) : "
                         "choisissez « Performances optimales » dans Paramètres > Système > Alimentation.")
            elif cur is not None and cur.guid != best.guid:
                ops.set_plan(best.guid)
                state["plan"] = cur.guid
                power = f"Alimentation : « {best.name} » (avant : « {cur.name} »)."
            else:
                power = f"Alimentation déjà sur « {best.name} »."
        except Exception as e:
            power = f"Alimentation inchangée ({e})."
    _save(state)
    errors = []
    for p in chosen:
        ok, why = can_suspend(p)
        if not ok:
            errors.append(f"{p.name} : {why}")
            continue
        try:
            ops.suspend(p.pid, p.created)
            state["procs"].append(asdict(p))
            _save(state)                     # noté au fur et à mesure
        except Exception as e:
            errors.append(f"{p.name} : {e}")
    return errors, power


def stop(ops: Ops | None = None) -> list[str]:
    """Reprend tous les processus suspendus et remet le mode d'alimentation d'avant."""
    ops = ops or real_ops()
    state = load_state()
    if state is None:
        return []
    errors = []
    for d in state.get("procs", []):
        try:
            ops.resume(int(d["pid"]), float(d["created"]))
        except Exception as e:
            errors.append(f"{d.get('name')} : {e}")
    if state.get("plan"):
        try:
            ops.set_plan(state["plan"])
        except Exception as e:
            errors.append(f"alimentation : {e}")
    try:
        state_file().unlink()
    except OSError:
        pass
    return errors
