"""Raccourcis de SUpCleaner : identité, cible, nettoyage des anciens."""
import sys

from supcleaner.core import shortcut


def test_shortcut_scripts_carry_the_app_identity():
    from supcleaner.core import shortcut
    s = shortcut.aumid_script("$p")
    assert "9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3" in shortcut._AUMID_CS          # System.AppUserModel.ID
    assert "[ScAumid]::Set($l, 'SUpCleaner')" in s and "Test-Path -LiteralPath $l" in s
    assert "Add-Type" in s and "'ScAumid' -as [type]" in s                      # compilé une seule fois
    pinned = shortcut.pinned_paths_expr()
    assert "User Pinned\\TaskBar\\SUpCleaner.lnk" in pinned and "'Desktop'" in pinned


def test_create_writes_identity(monkeypatch):
    from supcleaner.core import shortcut
    seen = []
    monkeypatch.setattr(shortcut.ps, "run", lambda script, timeout=60: (seen.append(script), "C:\\x\\SUpCleaner.lnk\n")[1])
    assert shortcut.create("Desktop") == "C:\\x\\SUpCleaner.lnk"
    assert "$s.Save();" in seen[0] and "[ScAumid]::Set" in seen[0]


def test_shortcut_target_from_the_executable(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "executable", str(tmp_path / "SUpCleaner.exe"))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert shortcut.target() == (str(tmp_path / "SUpCleaner.exe"), "--admin", str(tmp_path))
    monkeypatch.setattr(sys, "frozen", False)
    assert shortcut.target()[1] == "-m supcleaner --admin"


def test_only_our_old_shortcuts_are_removed(monkeypatch):
    seen = []
    monkeypatch.setattr(shortcut.ps, "run", lambda script, timeout=60: (seen.append(script), "x.lnk")[1])
    shortcut.create()
    assert "'SCleaner','PCClean'" in seen[0] and "-match '-m (scleaner|pcclean)'" in seen[0]
    assert "SUpCleaner.lnk" in seen[0]
