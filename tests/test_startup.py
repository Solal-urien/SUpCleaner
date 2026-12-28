from pathlib import Path

import pytest

from supcleaner import startup as st
from supcleaner.core import registry


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path / "pd"))
    fake = registry.FakeRegistry()
    monkeypatch.setattr(registry, "REG", fake)
    # Pas de PowerShell ici : tâches et services simulés
    tasks = [{"Name": "Updater", "Path": "\\", "State": "Ready", "Exec": r"C:\X\upd.exe /logon", "Boot": False},
             {"Name": "MsTask", "Path": "\\Microsoft\\Windows\\", "State": "Ready", "Exec": "x.exe", "Boot": True}]
    services = [{"Name": "acme", "Display": "Acme Service", "Mode": "Auto", "State": "Running",
                 "Path": r'"C:\Program Files\Acme\svc.exe" -k', "Delayed": False},
                {"Name": "wuauserv", "Display": "Windows Update", "Mode": "Manual", "State": "Stopped",
                 "Path": r"C:\Windows\system32\svchost.exe -k netsvcs", "Delayed": False}]
    monkeypatch.setenv("WINDIR", r"C:\Windows")
    monkeypatch.setattr(st.ps, "run_json", lambda script, timeout=120: tasks if "ScheduledTask" in script else services)
    calls = []
    monkeypatch.setattr(st.ps, "run", lambda script, timeout=120: calls.append(script) or "<Task/>")
    return fake, calls


def setup_reg(fake):
    fake.put("HKCU", st.RUN, {"Discord": r'"C:\Users\a\Discord\Update.exe" --processStart Discord.exe',
                              "OneDrive": r'"C:\OneDrive.exe" /background'})
    fake.put("HKLM", st.RUN, {"SecurityHealth": r"%windir%\system32\SecurityHealthSystray.exe"})
    fake.put("HKLM", st.RUN, {"Old32": r"C:\Old\old.exe"}, view=32)
    # OneDrive désactivé via le Gestionnaire des tâches
    fake.put("HKCU", st.APPROVED + "\\Run", {"OneDrive": b"\x03\x00\x00\x00" + b"\x11" * 8})


def test_approved_bytes():
    assert st.approved_enabled(None) and st.approved_enabled(b"\x02" + b"\0" * 11)
    assert st.approved_enabled(b"\x06" + b"\0" * 11)
    assert not st.approved_enabled(st.approved_value(False))
    assert len(st.approved_value(False)) == 12 and st.approved_enabled(st.approved_value(True))


def test_collect(env, tmp_path):
    fake, _ = env
    setup_reg(fake)
    folder = Path(st.expand(st.USER_FOLDER)); folder.mkdir(parents=True)
    (folder / "Notes.lnk").write_bytes(b"x"); (folder / "desktop.ini").write_text("", encoding="utf-8")
    items, errors = st.collect(with_signatures=False)
    assert not errors
    by = {i.name: i for i in items}
    assert set(by) == {"Discord", "OneDrive", "SecurityHealth", "Old32", "Notes", "Updater", "Acme Service"}
    assert by["OneDrive"].enabled is False and by["Discord"].enabled is True
    assert by["Discord"].exe.endswith("Update.exe") and not by["Discord"].admin
    assert by["Old32"].approved_key.endswith("Run32") and by["Old32"].admin
    assert by["Updater"].kind == st.KIND_TASK and by["Acme Service"].kind == st.KIND_SERVICE


def test_toggle_registry_and_folder(env):
    fake, _ = env
    setup_reg(fake)
    folder = Path(st.expand(st.USER_FOLDER)); folder.mkdir(parents=True)
    (folder / "Notes.lnk").write_bytes(b"x")
    items, _ = st.collect(with_signatures=False)
    by = {i.name: i for i in items}
    st.set_enabled(by["Discord"], False)
    st.set_enabled(by["OneDrive"], True)
    st.set_enabled(by["Notes"], False)
    items, _ = st.collect(with_signatures=False)
    by = {i.name: i for i in items}
    assert not by["Discord"].enabled and by["OneDrive"].enabled and not by["Notes"].enabled


def test_delete_and_restore(env):
    fake, _ = env
    setup_reg(fake)
    folder = Path(st.expand(st.USER_FOLDER)); folder.mkdir(parents=True)
    lnk = folder / "Notes.lnk"; lnk.write_bytes(b"x")
    items, _ = st.collect(with_signatures=False)
    by = {i.name: i for i in items}
    st.delete(by["Discord"]); st.delete(by["Notes"])
    assert "Discord" not in fake.values("HKCU", st.RUN) and not lnk.exists()
    assert len(st.backups()) == 2
    st.restore(0); st.restore(0)
    assert "Update.exe" in fake.values("HKCU", st.RUN)["Discord"] and lnk.exists()
    assert st.backups() == []


def test_task_and_service_actions(env):
    fake, calls = env
    items, _ = st.collect(with_signatures=False)
    by = {i.name: i for i in items}
    st.set_enabled(by["Updater"], False)
    assert "Disable-ScheduledTask" in calls[-1] and "'Updater'" in calls[-1]
    st.set_service_mode(by["Acme Service"], "AutoDelayed")
    assert "delayed-auto" in calls[-1] and by["Acme Service"].delayed
    assert st.backups()[0]["mode"] == "Auto"  # ancien mode mémorisé
    with pytest.raises(ValueError):
        st.delete(by["Acme Service"])


@pytest.mark.parametrize("error, missing", [(None, False), (FileNotFoundError, True), (PermissionError, False)])
def test_startup_entry_of_a_vanished_program(monkeypatch, error, missing):
    """Tâche OneDrive d'une ancienne installation : l'exécutable n'existe plus."""
    def lstat(path):
        if error:
            raise error(path)
    monkeypatch.setattr(st.os, "lstat", lstat)
    item = st.StartupItem(st.KIND_TASK, "OneDrive", "", True, "", "", exe=r"C:\x\OneDriveLauncher.exe")
    assert item.missing is missing
    item.signed = "Valide"
    assert not item.missing
    assert not st.StartupItem(st.KIND_REG, "x", "", True, "", "", exe="rundll32.exe").missing
