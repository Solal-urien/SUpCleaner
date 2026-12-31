"""Orchestration : charge les règles, analyse, nettoie, enregistre l'historique."""
from __future__ import annotations

import os
import re
import time
from collections import Counter
from collections.abc import Container

import psutil

from supcleaner.cleaning.base import Context, Rule
from supcleaner.cleaning.browsers import browser_rules
from supcleaner.cleaning.file_rules import load_file_rules
from supcleaner.cleaning.special_rules import special_rules
from supcleaner.cleaning import winapp2
from supcleaner.core.history import History
from supcleaner.core.models import CleanReport, ScanEntry

SECTION_ORDER = ["Windows", "Navigateurs", "Applications", winapp2.SECTION]


def all_rules(only_available: bool = True, include_winapp2: bool = True) -> list[Rule]:
    rules = special_rules() + load_file_rules() + browser_rules()
    if include_winapp2:
        rules += winapp2.load_rules()
    if only_available:
        rules = [r for r in rules if _safe_available(r)]
    rules.sort(key=lambda r: (SECTION_ORDER.index(r.section) if r.section in SECTION_ORDER else 99,
                              r.group, r.name))
    return rules


def refresh_community() -> list[Rule] | None:
    """Tâche de fond du démarrage : met winapp2 à jour, puis renvoie toutes les règles si elles ont changé."""
    return all_rules() if winapp2.update() else None


# Règles intégrées non cochées par défaut mais sans risque
RECOMMENDED_EXTRA = {"win_update_cache", "pip_cache", "npm_cache", "win_logs"}
_W2_SAFE = re.compile(r"\b(cache|caches|shader|temporary files|installers?)\b", re.I)


def recommended(r: Rule) -> bool:
    """Sélection recommandée : sans données personnelles, sans journaux de diagnostic."""
    if r.sensitive:
        return False
    if r.origin == "winapp2":
        return bool(_W2_SAFE.search(r.name)) and not r.warning
    return r.default or r.id in RECOMMENDED_EXTRA


def _safe_available(r: Rule) -> bool:
    try:
        return r.available()
    except Exception:
        return False


def scan(rules: list[Rule], ctx: Context) -> list[ScanEntry]:
    ctx.refresh_processes()
    # Les règles intégrées d'abord : elles gardent les fichiers communs avec winapp2
    rules = sorted(rules, key=lambda r: r.origin == "winapp2")
    results = []
    for r in rules:
        if ctx.cancel.is_set():
            break
        ctx.progress(f"Analyse : {r.label}")
        try:
            results.append(r.scan(ctx))
        except Exception as e:  # une règle défaillante ne bloque pas les autres
            e_ = r.new_entry()
            e_.skipped_reason = f"Erreur : {e}"
            results.append(e_)
    dedupe(results)
    return results


def _file_key(path) -> str:
    return os.path.normcase(str(path))


def dedupe(entries: list[ScanEntry]) -> None:
    """Un fichier visé par plusieurs règles n'est gardé que dans la première (voir allot pour la suite)."""
    seen = Counter(_file_key(f) for e in entries for f in e.files)
    for e in entries:
        if not e.files:
            continue
        own: list = []
        sizes: list[int] = []
        for f, size in zip(e.files, e.sizes or [0] * len(e.files)):
            key = _file_key(f)
            if seen[key] > 1:
                e.shared.append((key, f, size))
            else:
                own.append(f); sizes.append(size)
        e.files, e.sizes, e.own = own, sizes, len(own)
        e.bytes = sum(sizes)
    allot(entries, ())


def allot(entries: list[ScanEntry], checked: Container[str]) -> None:
    """Attribue chaque fichier commun à une seule règle : d'abord les règles cochées, puis dans l'ordre d'analyse.

    L'analyse porte sur toutes les règles : sans cela, une règle décochée pourrait garder pour elle un fichier
    qu'une règle cochée doit supprimer.
    """
    claimed: set[str] = set()
    for e in sorted((e for e in entries if e.shared), key=lambda e: e.rule_id not in checked):
        del e.files[e.own:], e.sizes[e.own:]
        for key, f, size in e.shared:
            if key not in claimed:
                claimed.add(key)
                e.files.append(f); e.sizes.append(size)
        e.overlap_files = e.own + len(e.shared) - len(e.files)
        e.bytes = sum(e.sizes)
        e.overlap_bytes = sum(size for _, _, size in e.shared) - sum(e.sizes[e.own:])


def clean(rules: list[Rule], entries: list[ScanEntry], ctx: Context,
          history: History | None = None) -> CleanReport:
    report = CleanReport(simulated=False)
    t0 = time.perf_counter()
    ctx.refresh_processes()
    by_id = {r.id: r for r in rules}
    for entry in entries:
        if ctx.cancel.is_set():
            break
        rule = by_id.get(entry.rule_id)
        if rule is None or entry.skipped_reason or entry.count == 0:
            continue
        proc = rule.blocking_process(ctx)
        if proc:   # programme ouvert depuis l'analyse : toucher à ses fichiers pourrait les abîmer
            report.errors.append(f"{rule.label} : ignoré, {proc} a été ouvert depuis l'analyse")
            continue
        ctx.progress(f"Nettoyage : {rule.label}")
        t_rule = time.perf_counter()
        try:
            rule.clean(entry, ctx, report)
        except Exception as e:
            report.errors.append(f"{rule.name} : {e}")
        report.per_rule_time[rule.label] = time.perf_counter() - t_rule
    report.duration_s = time.perf_counter() - t0
    if history is not None:
        history.add(report, module="cleaner")
    return report


def close_processes(names: list[str], timeout: float = 5, ask=None, windows=None) -> list[str]:
    """Ferme les processus (ex. navigateurs) ; renvoie ceux qui résistent.

    D'abord comme un clic sur la croix : Word ou Excel peuvent ainsi demander d'enregistrer.
    Un programme qui garde une fenêtre ouverte attend une réponse : on n'y touche plus. Seuls
    les processus restés sans fenêtre (arrière-plan) sont arrêtés d'office.
    """
    from supcleaner.perf.processes import ask_to_close, visible_window_pids
    ask, windows = ask or ask_to_close, windows or visible_window_pids
    wanted = {n.lower() for n in names}
    procs = [p for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower() in wanted]
    ask({p.pid for p in procs})
    _, alive = psutil.wait_procs(procs, timeout=timeout)
    busy = windows()
    for p in alive:
        if p.pid not in busy:
            try:
                p.terminate()
            except psutil.Error:
                pass
    _, alive = psutil.wait_procs(alive, timeout=2)
    return sorted({p.info["name"] for p in alive})
