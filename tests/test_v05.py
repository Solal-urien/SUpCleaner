from pathlib import Path

import pytest

from supcleaner import startup as st
from supcleaner import uninstaller as un
from supcleaner.cleaning import winapp2
from supcleaner.cleaning.base import Context
from supcleaner.core import registry
from supcleaner.core.config import Settings


@pytest.fixture
def env(tmp_path, monkeypatch):
    for var, sub in (("ProgramFiles", "pf"), ("ProgramFiles(x86)", "pf86"), ("ProgramData", "pd"),
                     ("APPDATA", "roaming"), ("LOCALAPPDATA", "local"), ("PUBLIC", "public")):
        (tmp_path / sub).mkdir()
        monkeypatch.setenv(var, str(tmp_path / sub))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    fake = registry.FakeRegistry()
    monkeypatch.setattr(registry, "REG", fake)
    return tmp_path, fake


def test_orphan_opera_gx(env):
    tmp, fake = env
    prog = tmp / "local" / "Programs" / "Opera GX"
    (prog / "assistant").mkdir(parents=True)
    (prog / "launcher.exe").write_bytes(b"x" * 300)
    for base in ("roaming", "local"):
        (tmp / base / "Opera Software" / "Opera GX Stable").mkdir(parents=True)
        (tmp / base / "Opera Software" / "Opera Stable").mkdir(parents=True)        # Opera classique : intouché
    sm = tmp / "roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    sm.mkdir(parents=True)
    (sm / "Opera GX Browser.lnk").write_bytes(b"l")
    (sm / "Opera Browser.lnk").write_bytes(b"l")                                   # Opera classique : intouché
    (tmp / "Desktop").mkdir()
    (tmp / "Desktop" / "Opera GX.lnk").write_bytes(b"l")
    (tmp / "Desktop" / "Notes.txt").write_text("perso", encoding="utf-8")
    fake.put("HKCU", r"Software\Classes\OperaGXStable", {})
    fake.put("HKCU", r"Software\Classes\OperaStable", {})
    fake.put("HKCU", r"Software\Opera Software\Opera GX Stable", {})
    fake.put("HKCU", st.RUN, {"Opera GX Browser Assistant": f'"{prog / "assistant" / "browser_assistant.exe"}"'})
    task = st.StartupItem(kind=st.KIND_TASK, name="Opera GX scheduled Autoupdate 1712", enabled=True,
                          scope="Ouverture de session", location="Tâche \\", command="x",
                          exe=str(prog / "launcher.exe"), task_path="\\")
    other_task = st.StartupItem(kind=st.KIND_TASK, name="Opera GX helper", enabled=True, scope="",
                                location="Tâche \\", command="y", exe=r"C:\ailleurs\h.exe", task_path="\\")
    p = un.orphan("Opera GX")
    found = un.find_leftovers(p, [], st._registry_items() + [task, other_task])
    got = {(l.kind, Path(l.path).name if l.kind in ("Dossier", "Raccourci") else l.path): l for l in found}
    names = {k[1] for k in got}
    assert {"Opera GX", "Opera GX Stable", "Opera GX Browser.lnk", "Opera GX.lnk"} <= names
    assert "Opera Stable" not in names and "Opera Browser.lnk" not in names and "Notes.txt" not in names
    assert ("Registre", r"HKCU\Software\Classes\OperaGXStable") in got
    assert ("Registre", r"HKCU\Software\Opera Software\Opera GX Stable") in got
    assert not any("OperaStable" in k[1] for k in got)
    starts = {l.item.name: l for l in found if l.item is not None}
    assert starts["Opera GX scheduled Autoupdate 1712"].preselected      # lance un exe du dossier
    assert starts["Opera GX Browser Assistant"].preselected
    assert not starts["Opera GX helper"].preselected                     # seulement le nom
    # rien n'est coché d'office hors tâches/démarrage (pas de dossier d'installation connu)
    assert not any(l.preselected for l in found if l.item is None)
    for l in found:
        if l.kind == "Raccourci":
            un.remove_leftover(l)
    assert not (tmp / "Desktop" / "Opera GX.lnk").exists() and (tmp / "Desktop" / "Notes.txt").exists()


def test_orphan_refused_when_installed(env):
    tmp, fake = env
    fake.put("HKCU", un.UNINSTALL + r"\Discord", {"DisplayName": "Discord", "UninstallString": "u.exe"})
    progs = un.list_programs()
    assert [p.name for p in un.installed_matches("discord", progs)] == ["Discord"]
    assert un.installed_matches("Opera GX", progs) == []


def test_winapp2_safety():
    assert winapp2.processes_for("Google Chrome Web Browser Google Chrome Caches") == ["chrome.exe"]
    assert winapp2.processes_for("Windows Knowledge Base") == []
    assert "identifiants" in winapp2.sensitivity("Windows Credential Manager Saved Credentials")
    assert "liste blanche" in winapp2.sensitivity("Google Chrome Web Browsing Cookies")
    assert winapp2.sensitivity("Google Chrome Caches") == ""


def test_winapp2_rule_blocked_when_browser_open(env, tmp_path):
    tmp, _ = env
    (tmp / "local" / "G").mkdir()
    (tmp / "local" / "G" / "c").write_bytes(b"x")
    ini = ("[Google Chrome Web Browsing History *]\nSection=Google Chrome Web Browser\n"
           "FileKey1=%LocalAppData%\\G|*\n\n[Windows Recycle Bin *]\nFileKey1=%LocalAppData%\\G|*\n")
    winapp2.local_path().write_text(ini, encoding="utf-8")
    rules = winapp2.load_rules()
    assert [r.name for r in rules] == ["Google Chrome Web Browsing History"]   # doublon Corbeille exclu
    r = rules[0]
    assert r.sensitive and r.processes == ["chrome.exe"]
    c = Context(Settings()); c._procs = {"chrome.exe"}
    assert "chrome.exe" in r.scan(c).skipped_reason
    c._procs = set()
    assert len(r.scan(c).files) == 1


def test_data_migration_from_pcclean(tmp_path, monkeypatch):
    import json
    from supcleaner.core import paths
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    old = tmp_path / "PCClean"
    (old / "startup_backup").mkdir(parents=True)
    (old / "settings.json").write_text('{"simulation": false}', encoding="utf-8")
    (old / "history.db").write_bytes(b"db")
    moved = old / "startup_backup" / "x.lnk"
    moved.write_bytes(b"l")
    (old / "startup_backup.json").write_text(json.dumps([{"moved_to": str(moved)}]), encoding="utf-8")
    d = paths.data_dir()
    assert d == tmp_path / "SUpCleaner" and not old.exists()
    assert (d / "settings.json").read_text(encoding="utf-8") == '{"simulation": false}'
    rec = json.loads((d / "startup_backup.json").read_text(encoding="utf-8"))[0]
    assert rec["moved_to"] == str(d / "startup_backup" / "x.lnk") and Path(rec["moved_to"]).exists()
    assert paths.data_dir() == d  # second appel : rien à migrer


def test_system_commands_use_full_paths(monkeypatch, tmp_path):
    """Les commandes système partent bien avec leur chemin complet ET tous leurs arguments."""
    import subprocess
    from types import SimpleNamespace
    from supcleaner.core import ps, sysbin
    from supcleaner.core.registry import Registry
    from supcleaner.cleaning import special_rules
    from supcleaner.core.models import CleanReport, ScanEntry
    calls = []
    fake_run = lambda args, **kw: calls.append(args) or SimpleNamespace(returncode=0, stdout=b"ok", stderr=b"")
    monkeypatch.setattr(subprocess, "run", fake_run)
    R = Registry()
    assert R.export_key("HKCU", r"Software\X", str(tmp_path / "x.reg"), 32)
    R.delete_tree("HKLM", r"Software\Y")
    assert calls[0] == [sysbin.REG, "export", r"HKCU\Software\X", str(tmp_path / "x.reg"), "/y", "/reg:32"]
    assert calls[1] == [sysbin.REG, "delete", r"HKLM\Software\Y", "/f", "/reg:64"]
    monkeypatch.setattr(ps.sys, "platform", "win32")
    ps.run("Get-Date")
    assert calls[2][0] == sysbin.POWERSHELL and calls[2][-1].endswith("Get-Date")
    rule = special_rules.DnsCacheRule()
    rep = CleanReport(simulated=False)
    rule.clean(ScanEntry(rule.id, rule.name, rule.section, items=1), None, rep)
    assert calls[3] == [sysbin.IPCONFIG, "/flushdns"] and rep.items_deleted == 1


def test_search_ignores_case_and_accents():
    from supcleaner.core.textsearch import matches
    assert matches("journaux evenements", "Journaux d'événements", "Windows")
    assert matches("CHROME cache", "Google Chrome › Cache Internet")
    assert not matches("chrome historique", "Google Chrome › Cache Internet")
    assert matches("   ", "n'importe quoi")
