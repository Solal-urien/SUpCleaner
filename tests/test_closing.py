"""Tâches de fond à la fermeture de la fenêtre."""
import threading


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
    shown = list(w.filters)      # chaque page, y compris celles réunies dans une même entrée du menu
    assert w.wipe in shown and w.game in shown
    missing = [type(p).__name__ for p in shown if p not in known and not p.findChildren(type(w.prefs))
               and type(p) is not QWidget and "History" not in type(p).__name__]
    assert missing == []         # une nouvelle page doit être ajoutée à _working_pages
    w.deleteLater(); app.processEvents()
