"""Rapport d'analyse anonymisé, à partager pour diagnostic.

Contient uniquement des statistiques : aucun chemin, aucun nom de fichier,
aucun nom d'utilisateur ni de PC, aucun domaine de cookie.
"""
from __future__ import annotations

import os
import platform
import re
import shutil
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

from supcleaner import __version__
from supcleaner.core import fs
from supcleaner.core.config import Settings
from supcleaner.core.models import CleanReport, ScanEntry, human_size

AGE_BUCKETS = [(1, "< 1 j"), (7, "1 à 7 j"), (30, "7 à 30 j"), (365, "30 j à 1 an"), (float("inf"), "> 1 an")]
SIZE_BUCKETS = [(4 * 1024, "< 4 Ko"), (100 * 1024, "4 à 100 Ko"), (1024 ** 2, "100 Ko à 1 Mo"),
                (100 * 1024 ** 2, "1 à 100 Mo"), (float("inf"), "> 100 Mo")]


def _bucket(value: float, buckets) -> str:
    for limit, label in buckets:
        if value < limit:
            return label
    return buckets[-1][1]


def _ext(p: Path) -> str:
    e = p.suffix.lower()
    if not e:
        return "(sans extension)"
    # Une extension très longue ou bizarre pourrait contenir un nom : on la masque
    return e if len(e) <= 26 and re.fullmatch(r"\.[a-z0-9_-]+", e) else "(autre)"


def _file_stats(entry: ScanEntry) -> tuple[Counter, Counter, Counter]:
    ages: Counter[str] = Counter()
    sizes: Counter[str] = Counter()
    exts: Counter[str] = Counter()
    now = time.time()
    for f, size in zip(entry.files, entry.sizes):
        try:
            age_days = (now - fs.mtime_of(f)) / 86400
        except OSError:
            continue
        ages[_bucket(age_days, AGE_BUCKETS)] += 1
        sizes[_bucket(size, SIZE_BUCKETS)] += 1
        exts[_ext(f)] += 1
    return ages, sizes, exts


def collect_stats(entries: list[ScanEntry]) -> dict[str, tuple[Counter, Counter, Counter]]:
    """À appeler juste après l'analyse, tant que les fichiers existent encore."""
    return {e.rule_id: _file_stats(e) for e in entries if e.files and not e.skipped_reason}


def _fmt_counter(c: Counter, order: list[str] | None = None, top: int | None = None) -> str:
    if order:
        items = [(k, c[k]) for k in order if c.get(k)]
    else:
        items = c.most_common(top)
    return ", ".join(f"{k} : {v}" for k, v in items) or "aucun"


def _clean_reason(text: str) -> str:
    """Garde les motifs de saut sans chemin éventuel."""
    if os.sep in text or "/" in text:
        return "(motif masqué)"
    return text


def build(entries: list[ScanEntry], rules: dict, settings: Settings, is_admin: bool,
          clean_report: CleanReport | None = None, detail_top: int = 25,
          stats: dict | None = None) -> str:
    from supcleaner.cleaning import winapp2

    L: list[str] = []
    add = L.append
    add(f"# Rapport SUpCleaner {__version__}")
    add("")
    add(f"Généré le {datetime.now():%d/%m/%Y à %H:%M}. Rapport anonymisé : aucun chemin ni nom de fichier.")
    add("")
    add("## Système")
    add(f"- Windows : {platform.release()} (build {platform.version()}), {platform.machine()}")
    add(f"- Python {sys.version.split()[0]}, droits administrateur : {'oui' if is_admin else 'non'}")
    try:
        du = shutil.disk_usage(os.environ.get("SystemDrive", "C:") + os.sep)
        add(f"- Disque système : {human_size(du.free)} libres sur {human_size(du.total)}")
    except OSError:
        pass
    add("")
    add("## Paramètres")
    add(f"- Mode simulation : {'oui' if settings.simulation else 'non'}")
    add(f"- Âge minimal des fichiers temporaires : {settings.temp_min_age_hours} h")
    add(f"- Suppression sécurisée : {settings.secure_passes or 'non'}"
        + (" passe(s)" if settings.secure_passes else ""))
    add(f"- Domaines en liste blanche de cookies : {len(settings.cookie_whitelist)}")
    w2v = winapp2.version()
    n_w2 = sum(1 for r in rules.values() if getattr(r, "origin", "") == "winapp2")
    add(f"- winapp2.ini : {'version ' + w2v if w2v else 'non téléchargé'}, "
        f"{n_w2} règles applicables sur ce PC")
    add("")

    valid = [e for e in entries if not e.skipped_reason]
    total_b = sum(e.bytes for e in valid)
    total_f = sum(len(e.files) for e in valid)
    total_i = sum(e.items for e in valid)
    ov_f = sum(e.overlap_files for e in entries)
    ov_b = sum(e.overlap_bytes for e in entries)
    add("## Totaux de l'analyse")
    add(f"- Règles analysées : {len(entries)} (dont {len(entries) - len(valid)} ignorées)")
    add(f"- Espace récupérable : {human_size(total_b)}")
    add(f"- Fichiers : {total_f}, autres éléments (lignes de bases, corbeille...) : {total_i}")
    add(f"- Fichiers communs à plusieurs règles (comptés une seule fois) : {ov_f} ({human_size(ov_b)})")
    by_origin: Counter[str] = Counter()
    for e in valid:
        by_origin[getattr(rules.get(e.rule_id), "origin", "?")] += e.bytes
    add("- Par origine : " + ", ".join(f"{k} {human_size(v)}" for k, v in by_origin.items()))
    add("")

    # Répartition globale
    g_ages: Counter[str] = Counter()
    g_sizes: Counter[str] = Counter()
    g_exts: Counter[str] = Counter()
    per_rule_stats = {}
    stats = stats if stats is not None else collect_stats(entries)
    empty: tuple[Counter[str], Counter[str], Counter[str]] = (Counter(), Counter(), Counter())
    for e in valid:
        a, s, x = stats.get(e.rule_id, empty)
        per_rule_stats[e.rule_id] = (a, s, x)
        g_ages.update(a); g_sizes.update(s); g_exts.update(x)
    add("## Répartition des fichiers")
    add(f"- Par ancienneté : {_fmt_counter(g_ages, [b for _, b in AGE_BUCKETS])}")
    add(f"- Par taille : {_fmt_counter(g_sizes, [b for _, b in SIZE_BUCKETS])}")
    add(f"- Extensions les plus fréquentes : {_fmt_counter(g_exts, top=12)}")
    add("")

    # Tableau par règle
    add("## Détail par règle")
    add("")
    add("| Section | Règle | Origine | Taille | Fichiers | Autres | Communs | Remarque |")
    add("|---|---|---|---:|---:|---:|---:|---|")
    for e in sorted(entries, key=lambda e: (-e.bytes, -e.count)):
        r = rules.get(e.rule_id)
        if r is None:
            continue
        remark = _clean_reason(e.skipped_reason or e.note)
        add(f"| {r.section} | {r.label} | {r.origin} | {human_size(e.bytes) if e.bytes else ''} | "
            f"{len(e.files) or ''} | {e.items or ''} | {e.overlap_files or ''} | {remark} |")
    add("")

    # Profil des plus grosses règles
    add(f"## Profil des {detail_top} règles les plus volumineuses")
    add("")
    for e in sorted(valid, key=lambda e: -e.bytes)[:detail_top]:
        if not e.files:
            continue
        a, s, x = per_rule_stats[e.rule_id]
        add(f"**{rules[e.rule_id].label}** : {human_size(e.bytes)}, {len(e.files)} fichiers")
        add(f"- ancienneté : {_fmt_counter(a, [b for _, b in AGE_BUCKETS])}")
        add(f"- taille : {_fmt_counter(s, [b for _, b in SIZE_BUCKETS])}")
        add(f"- extensions : {_fmt_counter(x, top=5)}")
        add("")

    if clean_report is not None:
        add("## Dernier nettoyage")
        add(f"- Type : {'simulation' if clean_report.simulated else 'réel'}")
        add(f"- Libéré : {human_size(clean_report.bytes_freed)}, fichiers : {clean_report.files_deleted}, "
            f"autres : {clean_report.items_deleted}, durée : {clean_report.duration_s:.1f} s")
        reasons: Counter[str] = Counter()
        for err in clean_report.errors:
            reasons[_clean_reason(err.rsplit(" : ", 1)[-1])] += 1
        add(f"- Fichiers ignorés : {len(clean_report.errors)}"
            + (f" ({_fmt_counter(reasons, top=5)})" if reasons else ""))
        add("")
        if clean_report.per_rule:
            add("| Règle | " + ("Libérable" if clean_report.simulated else "Libéré") + " | Durée |")
            add("|---|---:|---:|")
            for label, b in sorted(clean_report.per_rule.items(), key=lambda kv: -kv[1]):
                t = clean_report.per_rule_time.get(label)
                add(f"| {label} | {human_size(b)} | {f'{t:.1f} s' if t is not None else ''} |")
            add("")
    return "\n".join(L)
