"""Restes d'un programme, encore installé ou non (cas réel : Opera GX)."""
from pathlib import Path

import pytest

from supcleaner import startup as st, uninstaller as un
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
    return tmp_path, fake


def test_opera_gx_complete_removal(env):
    tmp, fake = env
    U = un.UNINSTALL
    loc = tmp / "local" / "Programs" / "Opera GX"
    (loc / "assistant").mkdir(parents=True)
    (loc / "launcher.exe").write_bytes(b"x" * 1000)
    (tmp / "roaming" / "Opera Software" / "Opera GX Stable").mkdir(parents=True)
    (tmp / "local" / "Opera Software" / "Opera GX Stable").mkdir(parents=True)
    (tmp / "roaming" / "Opera Software" / "Opera Stable").mkdir(parents=True)   # autre produit : ignoré
    fake.put("HKCU", U + r"\Opera GX 115.0.5322.124", {
        "DisplayName": "Opera GX Stable 115.0.5322.124", "Publisher": "Opera Software",
        "UninstallString": f'"{loc}\\launcher.exe" --uninstall', "InstallLocation": str(loc)})
    fake.put("HKCU", r"Software\Classes\OperaGXStable", {"": "Opera GX Web Document"})
    fake.put("HKCU", r"Software\Classes\OperaGXStable.HTML", {})
    fake.put("HKCU", r"Software\Classes\OperaStable", {})                         # autre produit : ignoré
    fake.put("HKCU", r"Software\Clients\StartMenuInternet\Opera GXStable", {})
    fake.put("HKCU", st.RUN, {"Opera GX Browser Assistant": f'"{loc / "assistant" / "browser_assistant.exe"}"',
                              "Discord": r'"C:\Discord\Update.exe"'})
    task = st.StartupItem(kind=st.KIND_TASK, name="Opera GX scheduled Autoupdate 1712", enabled=True,
                          scope="Ouverture de session", location="Tâche \\",
                          command=f"{loc}\\launcher.exe --scheduledautoupdate",
                          exe=str(loc / "launcher.exe"), task_path="\\")
    items = st._registry_items()
    items.append(task)
    progs = un.list_programs()
    opera = progs[0]
    assert un.name_keys(opera) >= {"opera gx stable", "opera gx"}
    found = un.find_leftovers(opera, progs, items)
    kinds = {(l.kind, Path(l.path).name if l.kind == "Dossier" else l.path) for l in found}
    assert ("Dossier", "Opera GX") in kinds
    assert ("Dossier", "Opera GX Stable") in kinds
    assert ("Registre", r"HKCU\Software\Classes\OperaGXStable") in kinds
    assert ("Registre", r"HKCU\Software\Classes\OperaGXStable.HTML") in kinds
    assert ("Registre", r"HKCU\Software\Clients\StartMenuInternet\Opera GXStable") in kinds
    assert not any("OperaStable" in p or p.endswith("Opera Stable") for _, p in kinds)
    starts = [l for l in found if l.kind in ("Démarrage", "Tâche planifiée")]
    assert {l.item.name for l in starts} == {"Opera GX Browser Assistant", "Opera GX scheduled Autoupdate 1712"}
    assert all(l.preselected for l in starts)
    # suppression de l'entrée de démarrage : sauvegardée et restaurable
    run_left = next(l for l in starts if l.kind == "Démarrage")
    un.remove_leftover(run_left)
    assert "Opera GX Browser Assistant" not in fake.values("HKCU", st.RUN)
    assert st.backups()[-1]["item"]["name"] == "Opera GX Browser Assistant"


@pytest.fixture
def removed_program(tmp_path, monkeypatch):
    for var, sub in (("ProgramFiles", "pf"), ("ProgramFiles(x86)", "pf86"), ("ProgramData", "pd"),
                     ("APPDATA", "roaming"), ("LOCALAPPDATA", "local"), ("PUBLIC", "public")):
        (tmp_path / sub).mkdir()
        monkeypatch.setenv(var, str(tmp_path / sub))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    fake = registry.FakeRegistry()
    monkeypatch.setattr(registry, "REG", fake)
    return tmp_path, fake


def test_orphan_opera_gx(removed_program):
    tmp, fake = removed_program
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


def test_orphan_refused_when_installed(removed_program):
    tmp, fake = removed_program
    fake.put("HKCU", un.UNINSTALL + r"\Discord", {"DisplayName": "Discord", "UninstallString": "u.exe"})
    progs = un.list_programs()
    assert [p.name for p in un.installed_matches("discord", progs)] == ["Discord"]
    assert un.installed_matches("Opera GX", progs) == []


def _dialog(after):
    from PySide6.QtWidgets import QApplication
    from supcleaner.gui.uninstall_page import LeftoverDialog
    app = QApplication.instance() or QApplication([])
    found = [un.Leftover("Dossier", r"C:\\Program Files\\Acme", preselected=True, reason="dossier d'installation"),
             un.Leftover("Registre", r"HKCU\\Software\\Acme", hive="HKCU", reason="même nom")]
    return app, LeftoverDialog(None, un.orphan("Acme"), found, after)


def test_check_all_leftovers_then_none():
    _app, dlg = _dialog(after=True)
    assert len(dlg.selected()) == 1 and dlg.btn_all.text() == "Tout cocher" and not dlg.btn_all.isHidden()
    dlg.btn_all.click()
    assert len(dlg.selected()) == 2 and dlg.btn_all.text() == "Tout décocher"
    dlg.btn_all.click()
    assert dlg.selected() == [] and dlg.btn_all.text() == "Tout cocher"
    assert dlg.result() == 0                             # cocher ne valide pas la fenêtre


def test_check_all_is_not_offered_while_the_program_is_installed():
    _app, dlg = _dialog(after=False)
    assert dlg.btn_all.isHidden() and dlg.selected() == []
