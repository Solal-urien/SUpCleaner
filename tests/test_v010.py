"""0.10.5 : fichiers d'anciennes versions, identité de SUpCleaner dans les raccourcis."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import stale  # noqa: E402


def make_project(root: Path) -> None:
    for f in ("supcleaner/__init__.py", "supcleaner/core/fs.py", "tests/test_a.py", "tools/check.py"):
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        (root / f).write_text("x = 1\n", encoding="utf-8")


def test_stale_files_detected_and_cleaned(tmp_path):
    make_project(tmp_path)
    stale.write_manifest(tmp_path)
    assert stale.stale(tmp_path) == []
    (tmp_path / "tests" / "test_langcheck.py").write_text("x = 1\n", encoding="utf-8")   # ancienne version
    (tmp_path / "supcleaner" / "core" / "__pycache__").mkdir()
    (tmp_path / "supcleaner" / "core" / "__pycache__" / "fs.pyc").write_bytes(b"")          # ignoré
    assert stale.stale(tmp_path) == ["tests/test_langcheck.py"]


def test_no_manifest_means_nothing_to_compare(tmp_path):
    make_project(tmp_path)
    assert stale.stale(tmp_path) == []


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
