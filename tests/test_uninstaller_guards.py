"""Garde-fous du désinstalleur, ajoutés après le test de mutation (cosmic-ray)."""
import os
from pathlib import Path

import pytest

from supcleaner import startup as st, uninstaller as un
from supcleaner.core import registry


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


def names(found):
    return {Path(l.path).name if l.kind in ("Dossier", "Raccourci") else l.path for l in found}


def test_short_or_generic_names_are_never_keys():
    assert un.name_keys(un.Program(name="R 4.5.2")) == set()          # « r » : beaucoup trop court
    assert un.name_keys(un.Program(name="Git")) == {"git"}             # 3 lettres : accepté
    assert un.name_keys(un.Program(name="Microsoft")) == set()
    assert un.strip_channels("stable") == "stable"                     # un seul mot : conservé
    assert un.strip_channels("opera gx stable beta") == "opera gx"
    assert un.compact_strip("gxstable") == "gxstable"                  # reste trop court : intact
    assert un.compact_strip("operagxstable") == "operagx"


def test_user_document_named_like_program_is_never_proposed(env):
    tmp, _ = env
    (tmp / "Desktop").mkdir()
    for f in ("Opera GX.txt", "Opera GX.docx", "aaa.txt"):
        (tmp / "Desktop" / f).write_text("perso", encoding="utf-8")
    (tmp / "Desktop" / "Opera GX.lnk").write_bytes(b"l")
    sm = tmp / "roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Opera GX"
    sm.mkdir(parents=True)
    found = un.find_leftovers(un.orphan("Opera GX"), [])
    assert names(found) == {"Opera GX.lnk", "Opera GX"}
    assert not any(l.preselected for l in found)                       # dossier du menu : pas coché


def test_missing_base_or_shortcut_dir_does_not_stop_search(env, monkeypatch):
    tmp, _ = env
    monkeypatch.setenv("ProgramFiles", str(tmp / "absent"))            # premier dossier de base absent
    (tmp / "roaming" / "Acme Tool").mkdir()
    (tmp / "Desktop").mkdir()
    (tmp / "Desktop" / "Acme Tool.lnk").write_bytes(b"l")              # menu Démarrer absent, Bureau présent
    found = un.find_leftovers(un.orphan("Acme Tool"), [])
    assert names(found) == {"Acme Tool", "Acme Tool.lnk"}


def test_other_vendor_folder_is_not_searched(env):
    tmp, _ = env
    (tmp / "roaming" / "Mozilla" / "Firefox").mkdir(parents=True)
    (tmp / "roaming" / "Contoso" / "Firefox").mkdir(parents=True)      # autre éditeur : ignoré
    ff = un.Program(name="Mozilla Firefox", publisher="Mozilla", hive="HKLM", key="ff")
    found = un.find_leftovers(ff, [ff])
    assert {l.path for l in found} == {str(tmp / "roaming" / "Mozilla" / "Firefox")}


def test_generic_first_word_does_not_open_vendor_folders(env):
    tmp, _ = env
    (tmp / "roaming" / "Microsoft" / "Foo Bar").mkdir(parents=True)
    assert un.find_leftovers(un.orphan("Microsoft Foo Bar"), []) == []


def test_protected_and_shared_locations(env):
    tmp, _ = env
    p = un.Program(name="Bidule", location=str(tmp / "roaming"), hive="HKCU", key="b")   # racine AppData !
    assert un.find_leftovers(p, [p]) == []


def test_services_never_proposed_and_short_names_not_matched_by_name(env):
    tmp, _ = env
    loc = tmp / "pf" / "Zoom"
    loc.mkdir()
    svc = st.StartupItem(kind=st.KIND_SERVICE, name="Zoom Service", enabled=True, scope="", location="Services",
                         command="x", exe=str(loc / "svc.exe"), service="zoomsvc")
    task = st.StartupItem(kind=st.KIND_TASK, name="Zoom Updater", enabled=True, scope="", location="Tâche",
                          command="x", exe=r"C:\ailleurs\u.exe", task_path="\\")
    p = un.Program(name="Zoom", location=str(loc), hive="HKLM", key="z")
    found = un.find_leftovers(p, [p], [svc, task])
    assert all(l.item is None for l in found)   # ni le service, ni la tâche (nom « zoom » trop court)


def test_short_compact_key_does_not_match_classes(env):
    tmp, fake = env
    fake.put("HKCU", r"Software\Classes\Zoom", {})
    assert un.find_leftovers(un.orphan("Zoom"), []) == []


def test_registry_key_not_deleted_if_backup_fails(env, monkeypatch):
    tmp, fake = env
    fake.put("HKCU", r"Software\Acme", {"a": 1})
    monkeypatch.setattr(fake, "export_key", lambda *a, **k: False)
    with pytest.raises(OSError):
        un.remove_leftover(un.Leftover("Registre", r"HKCU\Software\Acme", hive="HKCU"))
    assert fake.exists("HKCU", r"Software\Acme")


def test_list_programs_filters(env):
    tmp, fake = env
    U = un.UNINSTALL
    fake.put("HKLM", U + r"\KB1", {"DisplayName": "Correctif", "ReleaseType": "Security Update", "UninstallString": "x"})
    fake.put("HKLM", U + r"\NoUninst", {"DisplayName": "Sans désinstalleur"})
    fake.put("HKLM", U + r"\NotAGuid", {"DisplayName": "MSI bizarre", "WindowsInstaller": 1, "UninstallString": "keep.exe"})
    fake.put("HKLM", U + r"\Old32", {"DisplayName": "Vieux", "UninstallString": "v.exe", "InstallDate": "2024"}, view=32)
    progs = {p.name: p for p in un.list_programs()}
    assert set(progs) == {"MSI bizarre", "Vieux"}
    assert progs["MSI bizarre"].uninstall == "keep.exe"
    assert progs["Vieux"].scope == "32 bits" and progs["Vieux"].install_date == ""
    assert un.Program(name="x", store=True).scope == "Store"


@pytest.fixture
def reg(monkeypatch):
    fake = registry.FakeRegistry()
    monkeypatch.setattr(registry, "REG", fake)
    return fake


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


@pytest.fixture
def ghost(monkeypatch, tmp_path):
    fake = registry.FakeRegistry()
    monkeypatch.setattr(registry, "REG", fake)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path)); monkeypatch.setenv("OUTILS", str(tmp_path))
    fake.put("HKLM", un.UNINSTALL + r"\Fantome", {"DisplayName": "Fantome"})
    return un.Program("Fantome", hive="HKLM", key="Fantome", uninstall=f'"{tmp_path / "absent.exe"}" /S')


def test_missing_uninstaller_is_detected_and_its_entry_offered(ghost, tmp_path):
    assert un.uninstaller_missing(ghost)
    left = [l for l in un.find_leftovers(ghost, []) if l.kind == "Registre" and l.path.endswith("Fantome")]
    assert left and not left[0].preselected
    un.remove_leftover(left[0])
    assert not un.still_installed(ghost)
    assert list((tmp_path / "SUpCleaner" / "backups" / "registry").glob("*.reg"))


def test_existing_or_windows_uninstallers_are_not_missing(ghost, tmp_path):
    (tmp_path / "u.exe").write_bytes(b"x")
    ghost.uninstall = f"%OUTILS%{os.sep}u.exe /S"                   # variable développée
    assert not un.uninstaller_missing(ghost)
    ghost.uninstall = "MsiExec.exe /X{0000}"                        # trouvé par Windows
    assert not un.uninstaller_missing(ghost)


def test_another_publisher_with_the_same_product_name_is_left_alone(env):
    """« Outil » d'un autre éditeur, classé avant ou après dans l'ordre alphabétique."""
    tmp, fake = env
    p = un.Program(name="Outil", publisher="Mercure", hive="HKLM", key="o")
    for pub in ("Alpha", "Mercure", "Zeta"):
        (tmp / "pf" / pub / "Outil").mkdir(parents=True)
        fake.put("HKLM", rf"Software\{pub}\Outil", {"x": 1})
    paths = {l.path for l in un.find_leftovers(p, [])}
    assert paths == {str(tmp / "pf" / "Mercure" / "Outil"), r"HKLM\Software\Mercure\Outil"}


@pytest.mark.parametrize("other", ["a", "z"])
def test_folder_shared_with_another_program_is_never_proposed(env, other):
    tmp, _ = env
    shared = tmp / "pf" / "Outil"
    shared.mkdir()
    p = un.Program(name="Outil", hive="HKLM", key="m", location=str(shared))
    assert names(un.find_leftovers(p, [p])) == {"Outil"}
    assert un.find_leftovers(p, [p, un.Program(name="Autre", hive="HKLM", key=other, location=str(shared))]) == []


def test_startup_entries_of_other_programs_are_never_proposed(env):
    tmp, _ = env

    def item(kind, name):
        return st.StartupItem(kind=kind, name=name, enabled=True, command="", exe="", location="x", scope="")
    p = un.Program(name="Merlin Outil", hive="HKLM", key="m")
    items = [item("Service", "Merlin Outil"), item(st.KIND_TASK, "Alpha"), item(st.KIND_TASK, "Zeta"),
             item(st.KIND_TASK, "Merlin Outil Mise a jour")]
    assert [l.path for l in un.find_leftovers(p, [], items)] == ["Merlin Outil Mise a jour (x)"]


def test_publisher_is_only_removed_from_the_start_of_the_name():
    assert un.name_keys(un.Program(name="Grand Logiciel", publisher="Abc")) == {"grand logiciel"}
    assert un.name_keys(un.Program(name="Abc Logiciel", publisher="Abc")) == {"abc logiciel", "logiciel"}


def test_32_bit_registry_keys_are_searched_too(env):
    _, fake = env
    fake.put("HKLM", r"Software\Outil", {"x": 1}, view=32)
    (l,) = un.find_leftovers(un.Program(name="Outil", hive="HKLM", key="o"), [])
    assert (l.path, l.view) == (r"HKLM\Software\Outil", 32)
