from pathlib import Path

import pytest

from supcleaner import uninstaller as un
from supcleaner.core import registry


@pytest.fixture
def env(tmp_path, monkeypatch):
    for var, sub in (("ProgramFiles", "pf"), ("ProgramFiles(x86)", "pf86"), ("ProgramData", "pd"),
                     ("APPDATA", "roaming"), ("LOCALAPPDATA", "local")):
        (tmp_path / sub).mkdir()
        monkeypatch.setenv(var, str(tmp_path / sub))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    fake = registry.FakeRegistry()
    monkeypatch.setattr(registry, "REG", fake)
    U = un.UNINSTALL
    fake.put("HKLM", U + r"\Mozilla Firefox 133.0 (x64 fr)", {
        "DisplayName": "Mozilla Firefox (x64 fr)", "Publisher": "Mozilla", "DisplayVersion": "133.0",
        "UninstallString": r'"C:\pf\Mozilla Firefox\uninstall\helper.exe"',
        "InstallLocation": str(tmp_path / "pf" / "Mozilla Firefox"), "EstimatedSize": 250000,
        "InstallDate": "20261101"})
    fake.put("HKLM", U + r"\{11111111-2222-3333-4444-555555555555}", {
        "DisplayName": "Acme Tool 2.3", "Publisher": "Acme Corp", "WindowsInstaller": 1,
        "UninstallString": "MsiExec.exe /I{11111111-2222-3333-4444-555555555555}"})
    fake.put("HKLM", U + r"\KB123", {"DisplayName": "Correctif", "ParentKeyName": "Office",
                                     "UninstallString": "x"})
    fake.put("HKLM", U + r"\Sys", {"DisplayName": "Composant", "SystemComponent": 1, "UninstallString": "x"})
    fake.put("HKLM", U + r"\Acme32", {"DisplayName": "Acme Tool 2.3", "UninstallString": "y"}, view=32)
    fake.put("HKCU", U + r"\Discord", {"DisplayName": "Discord", "Publisher": "Discord Inc.",
                                       "UninstallString": "Update.exe --uninstall",
                                       "InstallLocation": str(tmp_path / "local" / "Discord")})
    return tmp_path, fake


def test_list_programs(env):
    progs = {p.name: p for p in un.list_programs()}
    assert set(progs) == {"Mozilla Firefox (x64 fr)", "Acme Tool 2.3", "Discord"}
    acme = progs["Acme Tool 2.3"]
    assert acme.msi and acme.uninstall == "MsiExec.exe /X{11111111-2222-3333-4444-555555555555}"
    ff = progs["Mozilla Firefox (x64 fr)"]
    assert ff.install_date == "2026-11-01" and ff.size_kb == 250000 and ff.scope == "64 bits"
    assert progs["Discord"].scope == "Utilisateur"


def test_norm_and_keys():
    assert un.norm("Mozilla Firefox 133.0 (x64 fr-FR)") == "mozilla firefox"
    p = un.Program(name="Mozilla Firefox (x64 fr)", publisher="Mozilla")
    assert un.name_keys(p) == {"mozilla firefox", "firefox"}
    assert un.name_keys(un.Program(name="Google", publisher="Google")) == set()  # trop générique


def test_leftovers(env, monkeypatch):
    monkeypatch.setattr(un, "uninstaller_missing", lambda p: False)     # programme sain
    tmp, fake = env
    (tmp / "pf" / "Mozilla Firefox" / "browser").mkdir(parents=True)
    (tmp / "pf" / "Mozilla Firefox" / "browser" / "x.dll").write_bytes(b"x" * 100)
    (tmp / "roaming" / "Mozilla" / "Firefox").mkdir(parents=True)          # via l'éditeur
    (tmp / "local" / "Firefox Helper").mkdir()                              # nom différent : ignoré
    (tmp / "local" / "Discord").mkdir()                                     # autre programme : ignoré
    (tmp / "pd" / "Mozilla").mkdir()                                        # dossier éditeur seul : ignoré
    fake.put("HKCU", r"Software\Mozilla\Firefox", {"a": 1})
    fake.put("HKCU", r"Software\Mozilla\Thunderbird", {"a": 1})
    progs = un.list_programs()
    ff = next(p for p in progs if p.name.startswith("Mozilla"))
    found = un.find_leftovers(ff, progs)
    paths = {Path(l.path).name if l.kind == "Dossier" else l.path: l for l in found}
    assert set(paths) == {"Mozilla Firefox", "Firefox", r"HKCU\Software\Mozilla\Firefox"}
    assert paths["Mozilla Firefox"].preselected and paths["Mozilla Firefox"].size == 100
    assert not paths["Firefox"].preselected
    for l in found:
        un.remove_leftover(l)
    assert not (tmp / "pf" / "Mozilla Firefox").exists()
    assert not fake.exists("HKCU", r"Software\Mozilla\Firefox")
    assert fake.exists("HKCU", r"Software\Mozilla\Thunderbird")


def test_leftover_shared_location_ignored(env):
    tmp, fake = env
    progs = un.list_programs()
    discord = next(p for p in progs if p.name == "Discord")
    (tmp / "local" / "Discord").mkdir()
    other = un.Program(name="Autre", location=str(tmp / "local" / "Discord" / "sub"), hive="HKCU", key="o")
    assert un.find_leftovers(discord, progs + [other]) == []
