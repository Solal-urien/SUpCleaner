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

import ast
import contextlib
import os
import shutil
import signal
import sqlite3
import subprocess  # nosec B404
import sys
import tempfile
import time
import tomllib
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


def annotation_spans(source: str) -> list[tuple[tuple[int, int], tuple[int, int]]]:
    """Début et fin (ligne, colonne) des annotations de type. Avec « from __future__ import annotations », Python ne les
    exécute jamais : un mutant y survit toujours, sans rien dire des tests."""
    tree = ast.parse(source)
    if not any(isinstance(n, ast.ImportFrom) and n.module == "__future__"
               and any(a.name == "annotations" for a in n.names) for n in tree.body):
        return []
    lines = source.splitlines()
    spans = []
    for node in ast.walk(tree):
        found = [getattr(node, "returns", None), getattr(node, "annotation", None)]
        for a in found:
            if isinstance(a, ast.expr) and a.end_lineno is not None and a.end_col_offset is not None:
                # ast compte en octets, cosmic-ray en caractères : différent après un accent
                start, end = (len(lines[ln - 1].encode("utf-8")[:col].decode("utf-8"))
                              for ln, col in ((a.lineno, a.col_offset), (a.end_lineno, a.end_col_offset)))
                spans.append(((a.lineno, start), (a.end_lineno, end)))
    return spans


def drop_annotations(db: Path, source: str) -> int:
    """Retire de la base les mutants placés dans une annotation ; renvoie leur nombre."""
    spans = annotation_spans(source)
    with contextlib.closing(sqlite3.connect(db)) as c, c:
        jobs = [(job,) for job, row, col in c.execute("SELECT job_id, start_pos_row, start_pos_col FROM mutation_specs")
                if any(a <= (row, col) < b for a, b in spans)]
        c.executemany("DELETE FROM mutation_specs WHERE job_id = ?", jobs)
        c.executemany("DELETE FROM work_items WHERE job_id = ?", jobs)
    return len(jobs)


def _count_results(db: Path) -> int:
    """Nombre de mutants déjà évalués (lecture seule, pendant que cosmic-ray écrit)."""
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
    source = project / tomllib.loads(cfg.read_text(encoding="utf-8"))["cosmic-ray"]["module-path"]
    drop_annotations(db, source.read_text(encoding="utf-8"))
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
