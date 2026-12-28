"""Tâches de fond : le résultat revient dans le fil principal."""
import time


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
