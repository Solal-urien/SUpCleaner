"""Rapport de diagnostic global : état de chaque module, tests automatiques, journal.

Anonymisé : uniquement des comptes, des états et des
messages d'erreur débarrassés des chemins, du nom d'utilisateur et du nom du PC.
"""
from __future__ import annotations

import os
import platform
import shutil
import sqlite3
import sys
import time
from collections import Counter
from datetime import datetime
from importlib import import_module
from typing import Callable

from supcleaner import __version__
from supcleaner.core import log as logmod
from supcleaner.core.config import Settings
from supcleaner.core.models import human_size


def _ver(module: str) -> str:
    """Version lue dans le module chargé : l'exécutable n'embarque pas les fiches d'installation de pip."""
    try:
        return str(import_module(module).__version__)
    except (ImportError, AttributeError):
        return "absent"


def _check(name: str, fn) -> tuple[str, bool, str, float]:
    t0 = time.perf_counter()
    try:
        detail = fn() or ""
        ok = True
    except Exception as e:
        detail, ok = f"{type(e).__name__} : {e}", False
    return name, ok, logmod.sanitize(str(detail))[:200], time.perf_counter() - t0


def _self_tests(is_admin: bool) -> list[tuple[str, bool, str, float]]:
    from supcleaner.core import ps, registry
    from supcleaner.core.paths import data_dir

    def t_data():
        p = data_dir() / "_test_ecriture"
        p.write_text("é ok", encoding="utf-8"); p.unlink()
        return "écriture possible"

    def t_reg():
        n = len(registry.REG.subkeys("HKLM", r"Software\Microsoft\Windows\CurrentVersion\Uninstall"))
        if n == 0:
            raise RuntimeError("aucune clé lue")
        return f"{n} clés Uninstall lues"

    def t_ps():
        out = ps.run("$PSVersionTable.PSVersion.ToString()").strip()
        return f"PowerShell {out}"

    def t_sig():
        from supcleaner.core.winfiles import describe
        import os
        exe = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "explorer.exe")
        fi = describe([exe]).get(exe)
        if not fi or not fi.signed:
            raise RuntimeError("signature non lue")
        return f"explorer.exe : {fi.signed}"

    def t_winget():
        # Get-Command lit la version du raccourci d'exécution (0.0.0.0) : on interroge winget lui-même
        from supcleaner.core.stream import run_capture
        from supcleaner.updates.software import winget_path
        out = run_capture([winget_path(), "--version"]).stdout.decode("utf-8", errors="replace").strip()
        if not out:
            raise RuntimeError("winget ne répond pas")
        return f"winget {out.lstrip('v')}"

    def t_sqlite():
        return f"SQLite {sqlite3.sqlite_version}"

    tests = [_check("Dossier de données", t_data), _check("SQLite", t_sqlite)]
    if sys.platform == "win32":
        tests += [_check("Lecture du registre", t_reg), _check("PowerShell", t_ps),
                  _check("Vérification des signatures", t_sig),
                  _check("winget (pour la phase Mises à jour)", t_winget)]
    tests.append(("Droits administrateur", is_admin, "oui" if is_admin else "non (certaines fonctions limitées)", 0))
    return tests


def _diag_restore(is_admin: bool = True) -> str:
    if not is_admin:
        return "non lus (droits administrateur nécessaires)"
    from supcleaner.system import restore
    protected, letter = restore.status()
    pts = restore.list_points()
    return (f"protection sur {letter}: {'activée' if protected else 'désactivée'}, {len(pts)} point(s)"
            + (f", le plus récent du {max(p.created for p in pts if p.created):%d/%m/%Y}"
               if any(p.created for p in pts) else ""))


def _diag_disks() -> str:
    from supcleaner.system import disks
    vols = disks.volumes()
    trim = disks.trim_enabled()
    sched = disks.schedule()
    kinds = Counter(v.kind for v in vols)
    return (", ".join(f"{k} {n}" for k, n in kinds.items()) or "aucun volume") + f" ; TRIM {'actif' if trim else 'inactif' if trim is False else 'inconnu'}" + (
        f" ; optimisation automatique {'activée' if sched.enabled else 'désactivée'}" if sched else "")


def _diag_perf() -> str:
    from supcleaner.perf import gamemode, optimizer
    from supcleaner.perf.processes import list_user_processes
    sleeping = optimizer.load_state()
    items = sum(len(r.get("items", [])) for r in sleeping.values())
    procs = list_user_processes(measure_cpu=0)
    bg = [p for p in procs if not p.has_window]
    plan = next((p.name for p in gamemode.plans() if p.active), "?")
    return (f"{len(sleeping)} programme(s) en veille ({items} élément(s) notés) ; "
            f"{len(bg)} processus de programmes en arrière-plan ({human_size(sum(p.rss for p in bg))}) ; "
            f"mode jeu {'ACTIF' if gamemode.is_active() else 'inactif'} ; alimentation « {plan} »")


def _diag_hardware() -> str:
    from supcleaner.system import hardware
    rows = hardware.collect()
    flagged = [f"{r.label} ({r.value})" for r in rows if r.level in ("warn", "bad")
               and not r.section.startswith("Disque :")]
    flagged += [f"disque {r.label.lower()} ({r.value})" for r in rows
                if r.level in ("warn", "bad") and r.section.startswith("Disque :")]
    return "tout est au vert" if not flagged else "à surveiller : " + ", ".join(flagged)


def _diag_privacy() -> str:
    from supcleaner import privacy
    return ", ".join(f"{st.setting.label} : {st.text}" + (" (par SUpCleaner)" if st.ours else "")
                     for st in privacy.collect())


def _diag_windows_options(is_admin: bool) -> str:
    from supcleaner import health
    from supcleaner.system import faststart, pitr
    return (f"démarrage rapide {health.fast_check(faststart.status()).value} ; "
            f"restauration à un instant donné : {health.pitr_check(pitr.status(is_admin)).value}")


def _diag_health(last: dict | None) -> list[str]:
    """Dernier bilan de santé : note et points non verts.

    L'état (« désactivé »...) n'est donné que pour les vérifications de health.SHAREABLE, dont le
    texte ne peut contenir ni nom ni mesure propre à ce PC.
    """
    if not last:
        return ["- Aucun bilan lancé depuis SUpCleaner."]
    try:
        when = datetime.fromisoformat(last["date"]).strftime("%d/%m/%Y à %H:%M")
    except (KeyError, ValueError):
        when = "?"
    checks = last.get("checks") or []
    out = [f"- Note : {last.get('score')}/100, bilan du {when} ({len(checks)} vérifications"
           + (", partiel : sans droits administrateur)" if last.get("admin") is False else ")")]
    for lvl, label in (("bad", "À corriger"), ("warn", "À surveiller"), ("unknown", "Non vérifié")):
        names = [f"{c.get('category')} › {c.get('name')}" + (f" ({c['state']})" if c.get("state") else "")
                 for c in checks if c.get("level") == lvl]
        if names:
            out.append(f"- {label} : " + ", ".join(names))
    return out


def _diag_cleaning(is_admin: bool, settings: Settings, cleaner_page, progress: Callable[[str], None]) -> str:
    """Analyse complète du nettoyage : celle de la page Nettoyage si elle a été faite, sinon une nouvelle."""
    from supcleaner.cleaning import engine
    from supcleaner.cleaning.base import Context
    from supcleaner.core import report
    if cleaner_page is not None and cleaner_page.last_scan:
        return report.build(list(cleaner_page.last_scan), cleaner_page.rule_by_id, settings, cleaner_page.last_clean,
                            stats=cleaner_page.scan_stats)
    rules = engine.all_rules(include_winapp2=settings.winapp2_enabled)
    entries = engine.scan([r for r in rules if is_admin or not r.admin], Context(settings, is_admin, progress))
    return report.build(entries, {r.id: r for r in rules}, settings)


def build(is_admin: bool, settings: Settings, cleaner_page=None,
          progress: Callable[[str], None] = lambda _text: None) -> str:
    L: list[str] = []
    add = L.append
    add(f"# Diagnostic SUpCleaner {__version__}")
    add("")
    add(f"Généré le {datetime.now():%d/%m/%Y à %H:%M}. Anonymisé : comptes, états et erreurs sans chemins ni noms.")
    add("")
    add("## Environnement")
    add(f"- Windows {platform.release()} (build {platform.version()}), {platform.machine()}")
    add(f"- Python {sys.version.split()[0]} ({'exécutable' if getattr(sys, 'frozen', False) else 'environnement virtuel' if sys.prefix != sys.base_prefix else 'Python global'})")
    add(f"- PySide6 {_ver('PySide6')}, psutil {_ver('psutil')}, PyYAML {_ver('yaml')}")
    add(f"- Administrateur : {'oui' if is_admin else 'non'}")
    try:
        du = shutil.disk_usage(os.environ.get("SystemDrive", "C:") + os.sep)
        add(f"- Disque système : {human_size(du.free)} libres sur {human_size(du.total)}")
    except OSError:
        pass
    add(f"- Annonce des nouvelles versions : {'activée' if settings.check_new_version else 'désactivée'}")
    add(f"- Mise à jour automatique des règles winapp2 : {'activée' if settings.winapp2_auto else 'désactivée'}")
    add("")

    add("## Tests automatiques")
    add("")
    add("| Test | Résultat | Détail | Durée |")
    add("|---|---|---|---:|")
    for name, ok, detail, dt in _self_tests(is_admin):
        add(f"| {name} | {'✅' if ok else '❌'} | {detail} | {dt:.1f} s |")
    add("")

    # --- Nettoyage
    add("## Nettoyage")
    try:
        from supcleaner.cleaning import engine, winapp2
        rules = engine.all_rules(include_winapp2=settings.winapp2_enabled)
        by_sec = Counter(r.section for r in rules)
        add(f"- Règles applicables : {len(rules)} (" + ", ".join(f"{k} {v}" for k, v in by_sec.items()) + ")")
        checked = [r for r in rules if settings.is_rule_checked(r.id, r.default)]
        add(f"- Règles cochées : {len(checked)}")
        risky = [r.label for r in checked if r.sensitive]
        if risky:
            add(f"- ⚠ Règles sensibles cochées : {', '.join(risky)}")
        add(f"- winapp2.ini : {winapp2.version() or 'non téléchargé'}")
        add("")
        add(_diag_cleaning(is_admin, settings, cleaner_page, progress))
    except Exception as e:
        add(f"- ❌ Erreur : {logmod.sanitize(str(e))}")
    add("")

    # --- Démarrage
    progress("Diagnostic : autres modules…")
    add("## Démarrage")
    try:
        from supcleaner import startup as st
        items, errors = st.collect()
        kinds = Counter(i.kind for i in items)
        add("- Éléments : " + (", ".join(f"{k} {v}" for k, v in kinds.items()) or "aucun"))
        add(f"- Activés : {sum(i.enabled for i in items)}, désactivés : {sum(not i.enabled for i in items)}")
        sig = Counter(i.signed or "non lue" for i in items)
        add("- Signatures : " + ", ".join(f"{k} {v}" for k, v in sig.items()))
        add(f"- Noms lisibles (description du fichier) trouvés : {sum(1 for i in items if i.display != i.name)}")
        add(f"- Éléments supprimés sauvegardés : {len(st.backups())}")
        for err in errors:
            add(f"- ❌ {logmod.sanitize(err)}")
    except Exception as e:
        add(f"- ❌ Erreur : {logmod.sanitize(str(e))}")
    add("")

    # --- Extensions
    add("## Extensions")
    try:
        from supcleaner import extensions as ex
        exts = ex.collect()
        by_b = Counter(e.browser_name for e in exts)
        add("- Par navigateur : " + (", ".join(f"{k} {v}" for k, v in by_b.items()) or "aucune"))
        add(f"- Actives : {sum(e.enabled for e in exts)} ; accès : "
            + ", ".join(f"{k} {v}" for k, v in Counter(e.risk for e in exts).items()))
        add(f"- Hors store : {sum(not e.from_store for e in exts)}")
    except Exception as e:
        add(f"- ❌ Erreur : {logmod.sanitize(str(e))}")
    add("")

    # --- Désinstalleur
    add("## Désinstalleur")
    try:
        from supcleaner import uninstaller as un
        progs = un.list_programs()
        add(f"- Programmes : {len(progs)} (" + ", ".join(f"{k} {v}" for k, v in Counter(p.scope for p in progs).items())
            + f"), dont {sum(p.msi for p in progs)} MSI, {sum(bool(p.location) for p in progs)} avec emplacement déclaré")
        try:
            apps = un.list_store_apps()
            add(f"- Applications du Store : {len(apps)}, dont {sum(a.sideloaded for a in apps)} installées hors du Store")
        except Exception as e:
            add(f"- ❌ Applications du Store : {logmod.sanitize(str(e))}")
    except Exception as e:
        add(f"- ❌ Erreur : {logmod.sanitize(str(e))}")
    add("")

    # --- Outils système (phase 4)
    add("## Système (points de restauration, disques, matériel)")
    for title, fn in (("Points de restauration", lambda: _diag_restore(is_admin)), ("Disques", _diag_disks),
                      ("Matériel", _diag_hardware), ("Performances", _diag_perf),
                      ("Options de Windows", lambda: _diag_windows_options(is_admin)),
                      ("Confidentialité", _diag_privacy)):
        try:
            add(f"- {title} : {fn()}")
        except Exception as e:
            add(f"- ❌ {title} : {logmod.sanitize(str(e))}")
    add("")

    # --- Bilan de santé (phase 7)
    add("## Bilan de santé")
    try:
        from supcleaner import health
        for line in _diag_health(health.load_last()):
            add(line)
    except Exception as e:
        add(f"- ❌ {logmod.sanitize(str(e))}")
    add("")

    # --- Historique
    add("## Historique")
    try:
        from supcleaner.core.history import History
        runs = History().all(simulations=True)
        by_m = Counter((r["module"], "simulation" if r["simulated"] else "réel") for r in runs)
        add("- Passages : " + (", ".join(f"{m} ({k}) {v}" for (m, k), v in by_m.items()) or "aucun"))
        add(f"- Total libéré (réel) : {human_size(History().total_freed())}")
    except Exception as e:
        add(f"- ❌ Erreur : {logmod.sanitize(str(e))}")
    add("")

    add("## Journal (avertissements et erreurs récents)")
    add("")
    lines, hidden = logmod.recent()
    if lines:
        add("```")
        L.extend(lines)
        add("```")
    else:
        add("Aucun avertissement depuis l'installation de cette version.")
    if hidden:
        add("")
        add(f"({hidden} alerte(s) de versions précédentes masquée(s) : elles restent dans supcleaner.log.)")
    return "\n".join(L)
