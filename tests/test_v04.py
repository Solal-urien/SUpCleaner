import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from supcleaner import startup as st
from supcleaner import uninstaller as un
from supcleaner.core import log as logmod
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


def test_callbacks_run_in_main_thread():
    from PySide6.QtCore import QThread
    from PySide6.QtWidgets import QApplication, QWidget
    from supcleaner.gui.common import run_bg
    app = QApplication.instance() or QApplication([])
    w = QWidget()
    res = {}
    run_bg(w, lambda: 1, lambda r: res.setdefault("ok", QThread.currentThread() == app.thread()))
    run_bg(w, lambda: 1 / 0, None, on_error=lambda m: res.setdefault("err", QThread.currentThread() == app.thread()))
    end = time.time() + 5
    while time.time() < end and len(res) < 2:
        app.processEvents(); time.sleep(0.02)
    assert res == {"ok": True, "err": True}


def test_sanitize(monkeypatch):
    monkeypatch.setenv("USERNAME", "camille")
    monkeypatch.setenv("COMPUTERNAME", "PC-TEST")
    txt = r'Échec : C:\Users\camille\AppData\x.db verrouillé ; PC PC-TEST ; \\serveur\partage\f'
    out = logmod.sanitize(txt)
    assert "camille" not in out.lower() and "AppData" not in out and "serveur" not in out
    assert out.count("<chemin>") == 2
    from pathlib import Path
    proj = str(Path(logmod.__file__).resolve().parents[2])
    assert logmod.sanitize(f'File "{proj}/supcleaner/gui/workers.py"') == 'File "<projet>/supcleaner/gui/workers.py"'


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


def test_diagnostic_builds(env, monkeypatch):
    from supcleaner.core import diagnostic
    from supcleaner.core.config import Settings
    monkeypatch.setattr(st.ps, "run_json", lambda *a, **k: [])
    text = diagnostic.build(False, Settings())
    assert "## Tests automatiques" in text and "## Démarrage" in text and "## Désinstalleur" in text
    assert str(env[0]) not in text


def test_report_extension_labels():
    from supcleaner.core.report import _ext
    assert _ext(Path("a.automaticDestinations-ms")) == ".automaticdestinations-ms"
    assert _ext(Path("f_000123")) == "(sans extension)"
    assert _ext(Path("x.mon fichier secret")) == "(autre)"
