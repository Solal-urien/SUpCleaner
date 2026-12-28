"""Garde-fous du nettoyage : dossiers vides, programmes ouverts, totaux."""
from supcleaner.cleaning import engine
from supcleaner.cleaning.base import Context, Rule
from supcleaner.cleaning.file_rules import FileRule
from supcleaner.core.config import Settings
from supcleaner.core.models import CleanReport


def real(**kw) -> Context:
    return Context(Settings(**kw), is_admin=True)


def test_filtered_rule_keeps_unrelated_empty_folders(tmp_path):
    root = tmp_path / "logs"
    (root / "attendu_par_le_programme").mkdir(parents=True)
    (root / "a.log").write_text("x", encoding="utf-8")
    rule = FileRule({"id": "t", "name": "t", "targets": [{"path": str(root), "pattern": "*.log"}]}, "Windows")
    ctx = real()
    rule.clean(rule.scan(ctx), ctx, CleanReport(simulated=False))
    assert not (root / "a.log").exists() and (root / "attendu_par_le_programme").is_dir()


def test_program_opened_after_the_scan_is_left_alone():
    class R(Rule):
        id, name, processes = "r", "R", ["jeu.exe"]
        cleaned = False

        def clean(self, entry, ctx, report):
            self.cleaned = True
    r, ctx = R(), real()
    e = r.new_entry(); e.items = 1
    ctx.running_processes = lambda: {"jeu.exe"}
    rep = engine.clean([r], [e], ctx)
    assert not r.cleaned and "jeu.exe" in rep.errors[0]


REAL_RUNNING = Context.running_processes      # lue avant que conftest ne la remplace


def test_running_processes_are_read_in_lower_case(monkeypatch):
    class P:
        info = {"name": "Chrome.EXE"}
    monkeypatch.setattr(engine.psutil, "process_iter", lambda *a: [P()])
    assert "chrome.exe" in REAL_RUNNING(real())


def test_only_programs_without_a_window_are_stopped_by_force(monkeypatch):
    class P:
        def __init__(self, pid):
            self.pid, self.info, self.killed = pid, {"name": "winword.exe"}, False

        def terminate(self):
            self.killed = True
    word, background = P(1), P(2)
    monkeypatch.setattr(engine.psutil, "process_iter", lambda _: [word, background])
    monkeypatch.setattr(engine.psutil, "wait_procs", lambda ps, timeout=0: ([], [p for p in ps if not p.killed]))
    asked = []
    still = engine.close_processes(["WINWORD.EXE"], ask=asked.append, windows=lambda: {1})
    assert asked == [{1, 2}] and background.killed and not word.killed and still == ["winword.exe"]


def test_simulation_counts_what_the_scan_found(tmp_path):
    """Analyse et simulation doivent donner le même total (l'écart de Windows Update)."""
    from supcleaner.cleaning.base import Context
    from supcleaner.cleaning.file_rules import FileRule
    from supcleaner.core.config import Settings
    from supcleaner.core.models import CleanReport
    import os
    from supcleaner.core.fs import long_path
    # Chemins de plus de 260 caractères, comme dans Windows Update. Sous Windows, même Python
    # ne peut les créer qu'avec le préfixe étendu : c'est exactement le cas à vérifier.
    d = tmp_path / ("p" * 60) / ("q" * 60)
    os.makedirs(long_path(d), exist_ok=True)
    names = [d / f"{'f' * 80}{i}.cab" for i in range(5)]
    for i, f in enumerate(names):
        with open(long_path(f), "wb") as out:
            out.write(b"x" * (1000 + i))
    assert all(len(str(f)) > 260 for f in names)
    rule = FileRule({"id": "t", "group": "T", "name": "t", "targets": [{"path": str(tmp_path)}]}, "Windows")
    ctx = Context(Settings(), True)
    entry = rule.scan(ctx)
    assert sorted(entry.files) == sorted(names)                    # chemins sans préfixe
    rep = CleanReport(simulated=True)
    rule.clean(entry, ctx, rep)
    assert entry.bytes == rep.bytes_freed == sum(1000 + i for i in range(5))
    real = CleanReport(simulated=False)
    rule.clean(entry, ctx, real)                                    # suppression réelle
    assert real.bytes_freed == entry.bytes and not real.errors
    assert not any(os.path.exists(long_path(f)) for f in names)
