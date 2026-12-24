from pathlib import Path

import pytest

from supcleaner.cleaning import engine, winapp2
from supcleaner.cleaning.base import Context
from supcleaner.cleaning.file_rules import FileRule
from supcleaner.core.config import Settings

INI = r"""; Version: 999
[Kindle *]
LangSecRef=3021
DetectFile=%LocalAppData%\Amazon\Kindle
FileKey1=%LocalAppData%\Amazon\Kindle\Cache|*|RECURSE
ExcludeKey1=PATH|%LocalAppData%\Amazon\Kindle\Cache\plugins\*\|*.db
ExcludeKey2=FILE|%LocalAppData%\Amazon\Kindle\Cache\|keep.txt

[Absent *]
Section=Games
DetectFile=%LocalAppData%\NotInstalled
FileKey1=%LocalAppData%\NotInstalled|*|RECURSE

[Logs Toto *]
Section=Games
FileKey1=%AppData%\Toto\logs|*.log;*.txt|REMOVESELF
RegKey1=HKCU\Software\Toto|MRU
Warning=Attention test

[Dangereux *]
FileKey1=%LocalAppData%|*|RECURSE
"""


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    return tmp_path


def w(p: Path, size=10):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * size)


def build(tmp_path):
    k = tmp_path / "local" / "Amazon" / "Kindle" / "Cache"
    w(k / "a.bin"); w(k / "keep.txt"); w(k / "plugins" / "p1" / "x.db"); w(k / "plugins" / "p1" / "y.bin")
    t = tmp_path / "roaming" / "Toto" / "logs"
    w(t / "1.log"); w(t / "2.txt"); w(t / "3.dat")
    (tmp_path / "data").mkdir(exist_ok=True)
    winapp2.local_path().write_text(INI, encoding="utf-8")


def ctx():
    c = Context(Settings(simulation=False)); c._procs = set()
    return c


def test_parse_and_availability(tmp_path):
    build(tmp_path)
    rules = {r.name: r for r in winapp2.load_rules()}
    assert set(rules) == {"Kindle", "Absent", "Logs Toto", "Dangereux"}
    assert rules["Kindle"].available() and not rules["Absent"].available()
    assert rules["Kindle"].group == "Applications" and rules["Logs Toto"].group == "Games"
    assert rules["Logs Toto"].warning == "Attention test"
    assert winapp2.version() == "999"


def test_scan_excludes_and_removeself(tmp_path):
    build(tmp_path)
    rules = {r.name: r for r in winapp2.load_rules()}
    c = ctx()
    kin = rules["Kindle"].scan(c)
    assert sorted(p.name for p in kin.files) == ["a.bin", "y.bin"]  # x.db et keep.txt exclus
    toto = rules["Logs Toto"].scan(c)
    assert sorted(p.name for p in toto.files) == ["1.log", "2.txt"]
    assert "registre" in toto.note
    rep = engine.clean([rules["Logs Toto"]], [toto], c)
    assert rep.files_deleted == 2 and not rep.errors
    assert (tmp_path / "roaming" / "Toto" / "logs" / "3.dat").exists()  # dossier gardé : pas vide


def test_too_broad_target_is_ignored(tmp_path):
    build(tmp_path)
    r = next(r for r in winapp2.load_rules() if r.name == "Dangereux")
    e = r.scan(ctx())
    assert not e.files and "sécurité" in e.note


def test_dedupe_between_rules(tmp_path):
    build(tmp_path)
    builtin = FileRule({"id": "b", "name": "Kindle intégré", "targets": [
        {"path": str(tmp_path / "local" / "Amazon" / "Kindle" / "Cache"), "recursive": False}]}, "Applications")
    w2 = next(r for r in winapp2.load_rules() if r.name == "Kindle")
    entries = engine.scan([w2, builtin], ctx())  # ordre inversé exprès : l'intégrée passe quand même en premier
    assert entries[0].bytes == 20  # a.bin + keep.txt
    assert [p.name for p in entries[1].files] == ["y.bin"]
    assert entries[1].overlap_files == 1


def test_large_file_is_read_completely():
    """Le vrai fichier contient plus de 3000 règles : même taille ici, avec des données fabriquées."""
    text = "; Version: 1\n" + "".join(
        f"\n[Logiciel n° {i} *]\nSection=Games\nDetectFile=%AppData%\\Éditeur{i}\n"
        f"FileKey1=%AppData%\\Éditeur{i}\\cache|*.tmp;*.log|RECURSE\n" for i in range(3500))
    es = winapp2.parse(text)
    assert len(es) == 3500 and es[0].name.startswith("Logiciel n° 0") and es[-1].name.startswith("Logiciel n° 3499")


def test_unsaved_office_files_are_sensitive():
    from supcleaner.cleaning.winapp2 import sensitivity
    assert "non enregistrés" in sensitivity("Microsoft Office Unsaved Files")
