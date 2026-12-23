"""0.15.0 : une seule barre d'activité, commune à toutes les pages."""
import threading
import time

import pytest

from supcleaner.gui import workers


@pytest.fixture
def window():
    from PySide6.QtWidgets import QApplication
    from supcleaner.core.config import Settings
    from supcleaner.gui.main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    Settings(welcomed=True, check_new_version=False).save()
    w = MainWindow(False)
    yield app, w
    w.deleteLater()
    app.processEvents()


def wait(app, condition):
    end = time.monotonic() + 5
    while not condition() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    assert condition()


def test_every_page_drives_the_common_bar(window):
    app, w = window
    for page in w._working_pages():
        index = next(i for i in range(w.stack.count())
                     if w.stack.widget(i) is page or w.stack.widget(i).isAncestorOf(page))
        w.nav.setCurrentRow(index)
        gate = threading.Event()
        workers.start(page, gate.wait, 5)
        name = type(page).__name__
        assert not w.busy_bar.isHidden(), name
        w.nav.setCurrentRow((index + 1) % w.stack.count())
        assert w.busy_bar.isHidden(), f"{name} : la barre ne concerne que la page affichée"
        w.nav.setCurrentRow(index)
        assert not w.busy_bar.isHidden(), name
        gate.set()
        wait(app, w.busy_bar.isHidden)


def test_bar_stops_after_an_error_and_stays_for_chained_tasks(window):
    app, w = window
    gate, messages = threading.Event(), []

    def boom():
        raise RuntimeError("panne")
    workers.start(w.health, boom, on_error=messages.append)
    wait(app, w.busy_bar.isHidden)
    assert messages == ["panne"]
    workers.start(w.health, lambda: 1, on_done=lambda _: (messages.append("suite"), workers.start(w.health, gate.wait, 5)))
    wait(app, lambda: "suite" in messages)
    assert not w.busy_bar.isHidden()
    gate.set()
    wait(app, w.busy_bar.isHidden)


def test_discreet_task_does_not_show_the_bar(window):
    app, w = window
    done = []
    workers.start(w.health, lambda: 1, on_done=done.append, show_busy=False)
    assert w.busy_bar.isHidden()
    wait(app, lambda: done)


def test_startup_page_can_be_read_again_after_an_error(window):
    _, w = window
    w.startup.btn_refresh.setEnabled(False)
    w.startup._failed("panne")
    assert w.startup.btn_refresh.isEnabled() and "panne" in w.startup.status.text()
