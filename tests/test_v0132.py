"""0.13.2 : droits demandés dès le double-clic, exe encore ouvert détecté, tâches de fond à la fermeture."""
import sys
import threading
from pathlib import Path

import pytest

from supcleaner.core import admin

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import build_exe  # noqa: E402


@pytest.mark.parametrize("frozen, argv, expected", [
    (True, ["SUpCleaner.exe"], True),
    (True, ["SUpCleaner.exe", "--admin"], True),
    (True, ["SUpCleaner.exe", admin.RELAUNCHED], False),      # jamais de relance en boucle
    (False, ["run.py"], False),
    (False, ["run.py", "--admin"], True),
    (False, ["run.py", "--admin", admin.RELAUNCHED], False),
])
def test_when_admin_rights_are_requested(monkeypatch, frozen, argv, expected):
    monkeypatch.setattr(sys, "frozen", frozen, raising=False)
    assert admin.wants_admin(argv) is expected


def test_relaunch_is_marked_once(monkeypatch):
    import ctypes
    from types import SimpleNamespace
    seen = []
    shell = SimpleNamespace(ShellExecuteW=lambda *a: (seen.append(a), 42)[1])
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(shell32=shell), raising=False)
    monkeypatch.setattr(admin, "IS_WINDOWS", True)
    monkeypatch.setattr(sys, "argv", ["run.py", "--admin", admin.RELAUNCHED])
    assert admin.relaunch_as_admin()
    assert seen[0][1] == "runas" and seen[0][3] == f"-m supcleaner {admin.RELAUNCHED}"


def test_running_exe_is_detected_before_the_build(monkeypatch, tmp_path):
    (tmp_path / "a.exe").write_bytes(b"x")
    (tmp_path / "notes.txt").write_bytes(b"x")
    assert build_exe.locked_file(tmp_path) is None
    assert build_exe.locked_file(tmp_path / "absent") is None

    def refuse(self, *a, **k):
        raise PermissionError(13, "utilisé")
    monkeypatch.setattr(Path, "open", refuse)
    assert build_exe.locked_file(tmp_path) == tmp_path / "a.exe"


def test_background_task_is_seen_as_running():
    from PySide6.QtCore import QCoreApplication, QObject
    from PySide6.QtWidgets import QApplication
    from supcleaner.gui import workers
    app = QCoreApplication.instance() or QApplication([])
    assert app is not None
    owner, gate = QObject(), threading.Event()
    assert not workers.running(owner)
    workers.start(owner, gate.wait, 10)
    assert workers.running(owner)
    gate.set()
    workers.wait_all(owner)
    assert not workers.running(owner)


def test_window_knows_about_every_page(monkeypatch, tmp_path):
    from PySide6.QtWidgets import QApplication, QWidget
    from supcleaner.gui import main_window
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    app = QApplication.instance() or QApplication([])
    w = main_window.MainWindow(False)
    known = set(w._working_pages())
    assert w.health in known
    shown = [w.stack.widget(i) for i in range(w.stack.count())]
    missing = [type(p).__name__ for p in shown if p not in known and not p.findChildren(type(w.prefs))
               and type(p) is not QWidget and "History" not in type(p).__name__]
    assert missing == []         # une nouvelle page doit être ajoutée à _working_pages
    w.deleteLater(); app.processEvents()
