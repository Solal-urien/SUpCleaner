"""Test de mutation (cosmic-ray) des modules sensibles de SUpCleaner. Long : compter 20 à 40 minutes par module.

    .venv\\Scripts\\python.exe tools\\mutation.py              # tous les modules
    .venv\\Scripts\\python.exe tools\\mutation.py duplicates   # un seul (nom du module)

cosmic-ray modifie le code un petit peu à la fois (un « mutant ») et relance les tests :
un mutant « tué » a été détecté par les tests, un mutant « survivant » ne l'a pas été.
Tout se passe dans une copie temporaire : le projet n'est jamais modifié, et on peut continuer
à l'utiliser ou à installer une nouvelle version pendant ce temps.

À l'écran : une ligne de progression et le résumé. Le détail des survivants (ligne et
modification) est écrit dans mutation-report.md, à la racine du projet.
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess  # nosec B404
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
REPORT = ROOT / "mutation-report.md"


def venv_config(cfg: Path, python: str = PY) -> Path:
    """Copie de la configuration cosmic-ray où « python » est remplacé par le Python exact.

    Sous Windows, « python » peut désigner un autre Python que celui de l'environnement
    virtuel (où pytest est installé) : le test de mutation échouerait alors entièrement.
    """
    import tomllib
    conf = tomllib.loads(cfg.read_text(encoding="utf-8"))["cosmic-ray"]
    cmd = conf["test-command"]
    if cmd.startswith("python "):
        cmd = f'"{python}" ' + cmd[len("python "):]

    def lit(v: str) -> str:  # chaîne TOML littérale : les \ des chemins Windows restent tels quels
        if "'" in v:
            raise ValueError(f"apostrophe non prise en charge : {v}")
        return f"'{v}'"
    text = "\n".join([
        "[cosmic-ray]",
        f"module-path = {lit(conf['module-path'])}",
        f"timeout = {float(conf.get('timeout', 60.0))}",
        "excluded-modules = []",
        f"test-command = {lit(cmd)}",
        "",
        "[cosmic-ray.distributor]",
        'name = "local"',
        "",
    ])
    out = Path(tempfile.gettempdir()) / f"supcleaner-{cfg.name}"
    out.write_text(text, encoding="utf-8")
    return out


def utf8_env() -> dict[str, str]:
    """cosmic-ray lit la sortie des tests en UTF-8. Sous Windows, Python l'écrit par défaut dans l'encodage du
    système : au premier accent d'un test en échec, le mutant était classé « incompétent » au lieu de « tué »."""
    return dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")


def copy_project(dest: Path, root: Path = ROOT) -> Path:
    """Copie du code, des tests et des réglages : c'est elle que cosmic-ray modifie."""
    for name in ("supcleaner", "tests", "tools"):
        shutil.copytree(root / name, dest / name, ignore=shutil.ignore_patterns("__pycache__"))
    for f in root.iterdir():
        if f.is_file():
            shutil.copy2(f, dest / f.name)
    return dest


def _count_results(db: Path) -> int:
    """Nombre de mutants déjà évalués (lecture seule, pendant que cosmic-ray écrit)."""
    import sqlite3
    try:
        with sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=1) as c:
            return int(c.execute("SELECT COUNT(*) FROM work_results").fetchone()[0])
    except sqlite3.Error:
        return 0


def score(counts: Counter) -> str:
    """Part des mutants détectés, sans compter les « incompétents » (mutants qui cassent tout)."""
    k, s = counts["killed"], counts["survived"]
    return f"{k / (k + s):.0%}" if k + s else "n/a"


def _results(db: Path) -> list[tuple[str, int, str, str]]:
    """(opérateur, ligne, issue, première ligne modifiée) pour chaque mutant de la base."""
    from cosmic_ray.work_db import WorkDB, use_db
    rows = []
    with use_db(str(db), WorkDB.Mode.open) as wdb:
        for item, res in wdb.completed_work_items:
            m = item.mutations[0]
            outcome = res.test_outcome.value if res.test_outcome else res.worker_outcome.value
            changed = next((ln[1:].strip() for ln in (res.diff or "").splitlines()
                            if ln.startswith("+") and not ln.startswith("+++")), "")
            rows.append((m.operator_name.removeprefix("core/"), m.start_pos[0], str(outcome).lower(), changed))
    return sorted(rows, key=lambda r: (r[1], r[0]))


def run_one(cfg: Path, project: Path) -> tuple[str, Counter, list[tuple[str, int, str, str]]]:
    module = cfg.stem.removeprefix("cosmic-ray").strip("-") or "uninstaller"
    db = Path(tempfile.gettempdir()) / f"supcleaner-{cfg.stem}.sqlite"
    db.unlink(missing_ok=True)
    conf = str(venv_config(cfg))
    subprocess.run([PY, "-m", "cosmic_ray.cli", "init", conf, str(db)], cwd=project,  # nosec B603
                   check=True, capture_output=True)
    from cosmic_ray.work_db import WorkDB, use_db
    with use_db(str(db), WorkDB.Mode.open) as wdb:
        total = wdb.num_work_items
    print(f"\n=== {module} : {total} mutants", flush=True)
    start = time.monotonic()
    log = Path(tempfile.gettempdir()) / f"supcleaner-{cfg.stem}.log"
    with open(log, "w", encoding="utf-8") as out:
        proc = subprocess.Popen([PY, "-m", "cosmic_ray.cli", "exec", conf, str(db)], cwd=project,  # nosec B603
                                env=utf8_env(), stdout=out, stderr=subprocess.STDOUT)
    try:
        while proc.poll() is None:
            time.sleep(3)
            done = _count_results(db)
            if done:
                left = (time.monotonic() - start) / done * (total - done)
                print(f"\r  {done}/{total} ({done / total:.0%}), reste environ {left / 60:.0f} min   ",
                      end="", flush=True)
    finally:
        if proc.poll() is None:        # interruption (Ctrl+C)
            proc.kill()
            proc.wait()
    print()
    rows = _results(db)
    counts = Counter(r[2] for r in rows)
    print(f"  tués {counts['killed']}, survivants {counts['survived']}, incompétents {counts['incompetent']}"
          f" ; score {score(counts)} (tués / (tués + survivants))", flush=True)
    return module, counts, rows


def write_report(results: list[tuple[str, Counter, list[tuple[str, int, str, str]]]]) -> None:
    out = ["# Rapport de mutation SUpCleaner", "",
           "| Module | Tués | Survivants | Incompétents | Score |", "|---|---:|---:|---:|---:|"]
    for module, c, _ in results:
        out.append(f"| {module} | {c['killed']} | {c['survived']} | {c['incompetent']} | {score(c)} |")
    for module, _, rows in results:
        surv = [r for r in rows if r[2] == "survived"]
        out += ["", f"## Survivants : {module} ({len(surv)})", "",
                "Par opérateur : " + ", ".join(f"{op} {n}" for op, n in Counter(r[0] for r in surv).most_common()),
                "", "| Ligne | Opérateur | Ligne modifiée |", "|---:|---|---|"]
        out += [f"| {ln} | {op} | `{code.replace('|', '¦')[:100]}` |" for op, ln, _, code in surv]
    REPORT.write_text("\n".join(out) + "\n", encoding="utf-8")


def main(argv: list[str]) -> int:
    # Fermeture de la fenêtre ou arrêt du processus : même nettoyage qu'avec Ctrl+C.
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    cfgs = sorted((ROOT / "tools").glob("cosmic-ray*.toml"))
    if argv:
        cfgs = [c for c in cfgs if any(a in c.stem or (a == "uninstaller" and c.stem == "cosmic-ray")
                                       for a in argv)]
        if not cfgs:
            print("Module inconnu. Disponibles : uninstaller, duplicates, updater")
            return 2
    try:
        with tempfile.TemporaryDirectory(prefix="supcleaner-mutation-", ignore_cleanup_errors=True) as tmp:
            project = copy_project(Path(tmp))
            results = [run_one(c, project) for c in cfgs]
    except KeyboardInterrupt:
        print("\nInterrompu. Le projet n'a pas été modifié.")
        return 1
    write_report(results)
    print(f"\nDétail des survivants : {REPORT.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
