"""0.11.3 : un test par défaut trouvé à la relecture complète du code."""
import json
import os
import sqlite3

import pytest

from supcleaner import duplicates as dup
from supcleaner import startup as st
from supcleaner import uninstaller as un
from supcleaner.cleaning import browsers, engine, winapp2
from supcleaner.cleaning.base import Context, Rule
from supcleaner.cleaning.file_rules import FileRule
from supcleaner.core import fs, log as logmod, registry
from supcleaner.core.config import Settings
from supcleaner.core.models import CleanReport


@pytest.fixture(autouse=True)
def data(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    (tmp_path / "local").mkdir()


@pytest.fixture
def reg(monkeypatch):
    fake = registry.FakeRegistry()
    monkeypatch.setattr(registry, "REG", fake)
    return fake


def real(**kw) -> Context:
    return Context(Settings(simulation=False, **kw), is_admin=True)


# ------------------------------------------------------------------ suppression de fichiers
def test_secure_delete_keeps_the_other_hard_link_intact(tmp_path):
    """Un cache (pip, uv...) partage parfois ses fichiers par lien physique : écraser l'un détruirait l'autre."""
    used, cached = tmp_path / "installe.py", tmp_path / "cache.py"
    used.write_text("important", encoding="utf-8")
    os.link(used, cached)
    fs.delete_file(cached, passes=1)
    assert not cached.exists() and used.read_text(encoding="utf-8") == "important"


def test_recycle_bin_receives_the_link_not_its_target(tmp_path):
    from conftest import make_dir_link
    target = tmp_path / "vrai"
    target.mkdir()
    (target / "doc.txt").write_text("x", encoding="utf-8")
    link = tmp_path / "lien"
    make_dir_link(target, link)
    assert fs.bin_path(link) == str(link)


def test_no_recycle_bin_on_usb_or_network_drives():
    assert fs.bin_refusal(3) == ""                                   # disque fixe
    assert "Corbeille" in fs.bin_refusal(2) and "Corbeille" in fs.bin_refusal(4)


def test_filtered_rule_keeps_unrelated_empty_folders(tmp_path):
    root = tmp_path / "logs"
    (root / "attendu_par_le_programme").mkdir(parents=True)
    (root / "a.log").write_text("x", encoding="utf-8")
    rule = FileRule({"id": "t", "name": "t", "targets": [{"path": str(root), "pattern": "*.log"}]}, "Windows")
    ctx = real()
    rule.clean(rule.scan(ctx), ctx, CleanReport(simulated=False))
    assert not (root / "a.log").exists() and (root / "attendu_par_le_programme").is_dir()


# ------------------------------------------------------------------ winapp2
def w2(text: str) -> winapp2.Winapp2Rule:
    return winapp2.Winapp2Rule(winapp2.parse(text)[0], "w2_t")


def test_winapp2_never_touches_empty_folders_of_a_protected_root(monkeypatch, tmp_path):
    home, app = tmp_path / "home", tmp_path / "app"
    (home / "vide").mkdir(parents=True)
    app.mkdir()
    (app / "x.tmp").write_text("x", encoding="utf-8")
    monkeypatch.setenv("USERPROFILE", str(home))
    r = w2(f"[T *]\nFileKey1={home}|*|RECURSE\nFileKey2={app}|*.tmp\n")
    ctx = real()
    r.clean(r.scan(ctx), ctx, CleanReport(simulated=False))
    assert not (app / "x.tmp").exists() and (home / "vide").is_dir()


def test_winapp2_refuses_the_parent_of_a_protected_root(monkeypatch, tmp_path):
    home = tmp_path / "users" / "moi"
    home.mkdir(parents=True)
    (home / "doc.txt").write_text("x", encoding="utf-8")
    monkeypatch.setenv("USERPROFILE", str(home))
    assert w2(f"[T *]\nFileKey1={tmp_path / 'users'}|*|RECURSE\n").scan(real()).count == 0


def test_winapp2_star_dot_star_exclusion_also_protects_files_without_extension(tmp_path):
    (tmp_path / "garder").mkdir()
    (tmp_path / "garder" / "Cookies").write_text("x", encoding="utf-8")
    r = w2(f"[T *]\nFileKey1={tmp_path}|*|RECURSE\nExcludeKey1=PATH|{tmp_path / 'garder'}{os.sep}|*.*\n")
    assert r.scan(real()).count == 0


# ------------------------------------------------------------------ navigateurs
def test_database_opens_with_special_characters_in_the_path(tmp_path):
    d = tmp_path / "C# 100% ?" if os.name != "nt" else tmp_path / "C# 100%25"
    d.mkdir()
    db = d / "History"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE visits (id)")
    con.commit(); con.close()
    con = browsers._connect(db)
    assert browsers._table_exists(con, "visits")
    con.close()


def test_temporary_cookie_copy_is_always_removed(monkeypatch, tmp_path):
    from supcleaner.core.paths import data_dir
    prof = tmp_path / "Default"
    prof.mkdir()
    (prof / "Cookies").write_text("pas une base", encoding="utf-8")
    b = browsers.Browser("chrome", "Chrome", "chromium", str(tmp_path), ["chrome.exe"])
    monkeypatch.setattr(browsers, "BROWSERS", [b])
    assert browsers.cookie_domains() == {}
    assert not list(data_dir().glob("_cookies_tmp*"))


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


# ------------------------------------------------------------------ doublons
def test_last_copy_is_kept_when_the_other_one_vanished(tmp_path):
    a, b = tmp_path / "a.bin", tmp_path / "b.bin"
    a.write_bytes(b"x" * 2000); b.write_bytes(b"x" * 2000)
    groups, _ = dup.find([str(tmp_path)])
    b.unlink()                                      # la copie à garder a disparu depuis l'analyse
    n, _, errors = dup.delete(groups, {str(a)})
    assert n == 0 and a.exists() and errors


def test_last_folder_copy_is_kept_when_the_other_one_vanished(tmp_path):
    import shutil
    for d in ("a", "b"):
        (tmp_path / d).mkdir()
        (tmp_path / d / "f.bin").write_bytes(b"x" * 2000)
    groups, _ = dup.find_folders([str(tmp_path)])
    shutil.rmtree(tmp_path / "b")
    n, _, errors = dup.delete_folders(groups, {str(tmp_path / "a")})
    assert n == 0 and (tmp_path / "a").is_dir() and errors


# ------------------------------------------------------------------ désinstalleur
def test_each_registry_backup_has_its_own_file(reg):
    from supcleaner.core.paths import data_dir
    for hive, view in (("HKCU", 64), ("HKLM", 64), ("HKLM", 32)):
        reg.put(hive, r"Software\Appli", {"v": f"{hive}{view}"}, view)
        un.remove_leftover(un.Leftover("Registre", rf"{hive}\Software\Appli", hive=hive, view=view))
    saved = [p.read_text(encoding="utf-8") for p in (data_dir() / "backups" / "registry").glob("*.reg")]
    assert len(saved) == 3 and len(set(saved)) == 3


def test_personal_folders_and_drive_roots_are_never_leftovers(monkeypatch, tmp_path, reg):
    home = tmp_path / "home"
    (home / "Documents").mkdir(parents=True)
    windir = tmp_path / "Windows"
    (windir / "System32").mkdir(parents=True)
    monkeypatch.setenv("USERPROFILE", str(home)); monkeypatch.setenv("WINDIR", str(windir))
    for loc in (home / "Documents", tmp_path, windir / "System32", os.path.abspath(os.sep)):
        p = un.Program("Appli Test", location=str(loc), hive="HKLM", key="k")
        assert not [l for l in un.find_leftovers(p, []) if l.kind == "Dossier"], loc


# ------------------------------------------------------------------ démarrage
def test_startup_command_with_variables_is_restored_as_expandable(reg, monkeypatch):
    seen = {}
    monkeypatch.setattr(reg, "set_string", lambda h, p, n, d, view=64, expand=False: seen.update(expand=expand))
    reg.put("HKCU", st.RUN, {"App": r"%ProgramFiles%\App\app.exe"})
    st.delete(st._registry_items()[0])
    st.restore(0)
    assert seen["expand"] is True


def test_startup_entry_is_not_deleted_if_the_backup_fails(reg, monkeypatch):
    reg.put("HKCU", st.RUN, {"App": "app.exe"})
    item = st._registry_items()[0]

    def full(_rows):
        raise OSError("disque plein")
    monkeypatch.setattr(st, "_save_backups", full)
    with pytest.raises(OSError):
        st.delete(item)
    assert "App" in reg.values("HKCU", st.RUN)


def test_service_backup_survives_a_failed_restore(monkeypatch):
    item = st.StartupItem(st.KIND_SERVICE, "Svc", "x", True, "", "", service="Svc", start_mode="Auto")
    st._remember_service(item)

    def boom(*a, **k):
        raise RuntimeError("accès refusé")
    monkeypatch.setattr(st.ps, "run", boom)
    with pytest.raises(RuntimeError):
        st.restore(0)
    assert len(st.backups()) == 1


def test_service_that_refuses_to_stop_is_still_restored_on_wake():
    from supcleaner.perf import optimizer as opt
    modes = []

    def refuse(_name):
        raise RuntimeError("arrêt refusé")
    ops = opt.Ops(set_service_mode=lambda i, m: modes.append(m), stop_service=refuse,
                  start_service=lambda n: None)
    svc = st.StartupItem(st.KIND_SERVICE, "Svc", "x", True, "en cours", "", service="Svc", start_mode="Auto")
    errors = opt.sleep(opt.AppGroup("k", "App", items=[svc]), ops)
    assert errors and "k" in opt.load_state()
    opt.wake("k", ops)
    assert modes == ["Manual", "Auto"]


# ------------------------------------------------------------------ réglages
def test_unreadable_settings_fall_back_to_simulation():
    Settings.path().write_text("[1, 2]", encoding="utf-8")
    assert Settings.load().simulation is True


# ------------------------------------------------------------------ anonymisation et journal
@pytest.mark.parametrize("text, secrets", [
    (r"Échec : C:\Users\Jean Dupont\Mes Documents\bilan secret.docx introuvable", ["Dupont", "Documents", "secret"]),
    (r"'C:\\Users\\Jean Dupont\\AppData\\x.log'", ["Dupont", "AppData"]),
    (r"D:\Photos de famille\Noël : accès refusé", ["famille", "Noël"]),
])
def test_paths_with_spaces_are_fully_hidden(text, secrets):
    out = logmod.sanitize(text)
    assert not [s for s in secrets if s in out], out
    assert "<chemin>" in out


def test_text_after_a_path_stays_readable():
    assert "accès refusé" in logmod.sanitize(r"D:\Photos de famille\Noël : accès refusé")


def test_log_only_shows_errors_of_the_current_version():
    from supcleaner import __version__
    logmod.log_path().write_text(
        "2026-12-13 01:26:22 ERROR [x] Échec ancien\nTraceback\n"
        f"2026-12-22 10:00:00 INFO [x] Démarrage de SUpCleaner {__version__}, administrateur : True\n"
        "2026-12-22 10:01:00 WARNING [x] Nouveau\n", encoding="utf-8")
    lines, hidden = logmod.recent()
    assert len(lines) == 1 and "Nouveau" in lines[0] and hidden == 1


# ------------------------------------------------------------------ rapport : états de sécurité
def test_report_gives_the_state_of_security_checks_only():
    from supcleaner import health
    from supcleaner.core.diagnostic import _diag_health
    health.save_last([health.Check("Sécurité", "Démarrage sécurisé", "warn", "désactivé"),
                      health.Check("Sécurité", "Antivirus", "ok", "NomDuProduit : actif, à jour"),
                      health.Check("Stockage", "Espace libre", "warn", "C: 12 Go libres")])
    text = "\n".join(_diag_health(health.load_last()))
    assert "Démarrage sécurisé (désactivé)" in text
    assert "12 Go" not in text and "NomDuProduit" not in text
    assert "NomDuProduit" not in json.dumps(health.load_last(), ensure_ascii=False)


def test_legacy_boot_gets_an_advice():
    from supcleaner import health
    checks = health.security_checks({"SecureBoot": "unsupported"}, True)
    assert "msinfo32" in next(c for c in checks if c.name == "Démarrage sécurisé").advice


def test_sfc_failure_is_not_reported_as_success():
    from supcleaner.health import repair
    ok, _ = repair.sfc_summary("La protection des ressources Windows a trouvé des fichiers endommagés, "
                               "mais n'a pas réussi à réparer certains d'entre eux.")
    assert ok is False
