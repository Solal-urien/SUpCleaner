"""Données reprises des anciens noms de l'application."""
import json
from pathlib import Path

from supcleaner.core import paths


def test_data_of_the_previous_name_are_taken_over(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    old = tmp_path / "SCleaner"
    (old / "backups").mkdir(parents=True)
    (old / "settings.json").write_text('{"simulation": false}', encoding="utf-8")
    (old / "scleaner.log").write_text("ancien", encoding="utf-8")
    moved = str(old / "startup_removed" / "x.lnk")
    (old / "startup_backup.json").write_text(json.dumps([{"moved_to": moved}]), encoding="utf-8")
    new = paths.data_dir()
    assert new == tmp_path / "SUpCleaner" and not old.exists()
    assert (new / "settings.json").is_file() and (new / "backups").is_dir()
    assert (new / "scleaner-ancien.log").is_file()
    rows = json.loads((new / "startup_backup.json").read_text(encoding="utf-8"))
    assert rows[0]["moved_to"] == str(new / "startup_removed" / "x.lnk")


def test_folder_of_the_other_scleaner_is_left_alone(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    other = tmp_path / "SCleaner"
    other.mkdir()
    (other / "autre.config").write_text("x", encoding="utf-8")
    assert not any(paths.data_dir().iterdir())
    assert (other / "autre.config").is_file()


def test_existing_data_are_never_overwritten(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    for name in ("SCleaner", "SUpCleaner"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "settings.json").write_text(name, encoding="utf-8")
    assert (paths.data_dir() / "settings.json").read_text(encoding="utf-8") == "SUpCleaner"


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
