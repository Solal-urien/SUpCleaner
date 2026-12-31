"""Règles communautaires : dossiers protégés et confirmation avant de toucher à des données personnelles."""
import os

import pytest

from supcleaner.cleaning import winapp2
from supcleaner.cleaning.base import Context
from supcleaner.core import registry
from supcleaner.core.config import Settings
from supcleaner.core.models import CleanReport


def real(**kw) -> Context:
    return Context(Settings(**kw), is_admin=True)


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


def test_winapp2_safety():
    assert winapp2.processes_for("Google Chrome Web Browser Google Chrome Caches") == ["chrome.exe"]
    assert winapp2.processes_for("Windows Knowledge Base") == []
    assert "identifiants" in winapp2.sensitivity("Windows Credential Manager Saved Credentials")
    assert "sites à conserver" in winapp2.sensitivity("Google Chrome Web Browsing Cookies")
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


@pytest.mark.parametrize("name, word", [
    ("Windows Notepad", "jamais enregistrées"), ("Windows Clock", "alarmes"),
    ("Google Chrome Web Storage", "déconnexions"), ("Microsoft Edge Web Storage", "déconnexions")])
def test_rules_with_personal_data_ask_first(name, word):
    entry = winapp2.parse(f"[{name} *]\nLangSecRef=3025\nFileKey1=%LocalAppData%\\X|*\n")[0]
    assert word in winapp2.Winapp2Rule(entry, "x").sensitive


def test_notepad_must_be_closed():
    assert winapp2.processes_for("Windows Windows Notepad") == ["Notepad.exe"]
    assert winapp2.sensitivity("Windows Calculator") == "" and winapp2.processes_for("Windows Calculator") == []


def test_creative_software_asks_first():
    assert "projets" in winapp2.sensitivity("Microsoft Clipchamp") and "Live" in winapp2.sensitivity("Ableton Live")
