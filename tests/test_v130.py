"""1.3.0 : barre des tâches, redémarrage dans le BIOS, applications Microsoft 365 Companion."""
import ctypes
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from supcleaner import health
from supcleaner.core import registry, taskbar
from supcleaner.core.config import Settings
from supcleaner.health import repair
from supcleaner.updates import software as sw

PROTO = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)


class FakeCom:
    """Faux objet COM : une vraie table de fonctions en mémoire, comme celles de Windows."""

    def __init__(self, functions):
        self.released, self.keep = 0, []
        self.table = (ctypes.c_void_p * 12)()
        for rank, (args, fn) in ({taskbar.RELEASE: (0, self._release)} | functions).items():
            c = PROTO(ctypes.c_long, *[ctypes.c_void_p] * (args + 1))(fn)
            self.keep.append(c)
            self.table[rank] = ctypes.cast(c, ctypes.c_void_p).value
        self.obj = ctypes.pointer(ctypes.cast(self.table, ctypes.c_void_p))
        self.ptr = ctypes.cast(self.obj, ctypes.c_void_p)

    def _release(self, _this):
        self.released += 1
        return 0


def put(kind, value):
    def fn(_this, out):
        ctypes.cast(out, ctypes.POINTER(kind))[0] = value
        return 0
    return 1, fn


@pytest.fixture
def windows(monkeypatch):
    """Windows simulé : renvoie l'état de la demande et tous les objets créés."""
    monkeypatch.setattr(registry, "REG", registry.FakeRegistry())
    state = {"status": taskbar.STARTED, "result": 1, "allowed": 1, "desktop": True}

    def ask_status(_this, out):
        ctypes.cast(out, ctypes.POINTER(ctypes.c_int))[0] = state["status"]
        return 0

    def result(_this, out):
        ctypes.cast(out, ctypes.POINTER(ctypes.c_ubyte))[0] = state["result"]
        return 0

    def allowed(_this, out):
        ctypes.cast(out, ctypes.POINTER(ctypes.c_ubyte))[0] = state["allowed"]
        return 0
    info = FakeCom({taskbar.ASYNC_STATUS: (1, ask_status), taskbar.ASYNC_ERROR: put(ctypes.c_long, -2147024891)})
    marker = FakeCom({})

    def give(com):
        def query(_this, iid, out):
            if com is marker and not state["desktop"]:
                return -2147467262
            ctypes.cast(out, ctypes.POINTER(ctypes.c_void_p))[0] = com.ptr.value
            return 0
        return 2, query
    operation = FakeCom({taskbar.QUERY: give(info), taskbar.ASYNC_RESULT: (1, result)})
    manager = FakeCom({taskbar.PINNING_ALLOWED: (1, allowed),
                       taskbar.REQUEST_PIN: put(ctypes.c_void_p, operation.ptr.value)})
    factory = FakeCom({taskbar.QUERY: give(marker), taskbar.GET_DEFAULT: put(ctypes.c_void_p, manager.ptr.value)})
    monkeypatch.setattr(taskbar, "_factory", lambda: factory.ptr)
    state["objects"] = [info, marker, operation, manager, factory]
    return state


def test_pin_request_until_the_answer(windows):
    r = taskbar.PinRequest()
    assert r.poll() is None
    windows["status"] = taskbar.COMPLETED
    assert r.poll() is True
    windows["result"] = 0
    assert r.poll() is False
    r.close(); r.close()                                   # fermer deux fois ne libère qu'une fois
    assert [o.released for o in windows["objects"]] == [1] * 5


def test_pin_canceled_or_failed(windows):
    r = taskbar.PinRequest()
    windows["status"] = taskbar.CANCELED
    assert r.poll() is False
    windows["status"] = 3
    with pytest.raises(OSError, match="0x80070005"):
        r.poll()


@pytest.mark.parametrize("key, value, error", [("allowed", 0, taskbar.Unavailable), ("desktop", False, OSError)])
def test_pin_unavailable_releases_everything(windows, key, value, error):
    windows[key] = value
    with pytest.raises(error):
        taskbar.PinRequest()
    _, marker, operation, manager, factory = windows["objects"]
    assert factory.released == 1 and operation.released == 0


def test_older_windows_reserve_the_function(windows):
    registry.REG.put("HKLM", taskbar.LIMITED, {taskbar.LIMITED_NAME: 1})
    with pytest.raises(taskbar.Unavailable, match="autorisés"):
        taskbar.PinRequest()


# ----------------------------------------------------------------------------- bouton des Paramètres
@pytest.fixture
def page(monkeypatch):
    from supcleaner.gui import settings_page
    app = QApplication.instance() or QApplication([])
    made = []
    monkeypatch.setattr("supcleaner.core.shortcut.create", made.append)
    monkeypatch.setattr(settings_page.workers, "start", lambda o, fn, *a, on_done, on_error: on_done(fn(*a)))
    monkeypatch.setattr(settings_page.QTimer, "singleShot", lambda ms, fn: fn())
    p = settings_page.SettingsPage(Settings())
    p.made = made
    yield p
    p._pin_timer.stop(); p.deleteLater(); app.processEvents()


@pytest.mark.parametrize("answer, text", [(1, "est dans la barre"), (0, "clic droit")])
def test_button_follows_the_answer(windows, page, answer, text):
    page.btn_pin.click()
    assert page.made == ["Programs"] and not page.btn_pin.isEnabled() and page._pin_timer.isActive()
    page._pin_poll()
    assert "Répondez" in page.tools_status.text()
    windows.update(status=taskbar.COMPLETED, result=answer)
    page._pin_poll()
    assert text in page.tools_status.text() and page.btn_pin.isEnabled() and not page._pin_timer.isActive()


def test_button_explains_the_manual_way(windows, page):
    windows["allowed"] = 0
    page.btn_pin.click()
    assert "clic droit" in page.tools_status.text() and page.btn_pin.isEnabled()


def test_button_gives_up_after_a_while(windows, page):
    page.btn_pin.click()
    page._pin_left = 1
    page._pin_poll()
    assert page.btn_pin.isEnabled() and windows["objects"][2].released == 1


# ----------------------------------------------------------------------------- BIOS et Companion
def test_restart_to_firmware(monkeypatch):
    calls, codes = [], [203, 0]
    monkeypatch.setattr(repair.stream, "run_capture",
                        lambda args, timeout: calls.append(args) or SimpleNamespace(returncode=codes[len(calls) - 1]))
    repair.restart_to_firmware()
    assert len(calls) == 2 and calls[0][1:] == ["/r", "/fw", "/t", "0"]
    calls.clear(); codes[:] = [203, 203]
    with pytest.raises(RuntimeError, match="203"):
        repair.restart_to_firmware()


@pytest.mark.parametrize("answer, asked", [(QMessageBox.No, 0), (QMessageBox.Yes, 1)])
def test_firmware_button_asks_first(monkeypatch, answer, asked):
    from supcleaner.gui import health_page
    app = QApplication.instance() or QApplication([])
    done, texts = [], []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: texts.append(a[2]) or answer)
    monkeypatch.setattr(health_page.workers, "start", lambda o, fn, **k: done.append(fn))
    p = health_page.HealthPage(True)
    p.checks = [health.Check("Sécurité", "Démarrage sécurisé", "warn", "désactivé", fix="firmware")]
    p._fill(p.checks)
    p.tree.setCurrentItem(p.tree.topLevelItem(0).child(0))
    p.btn_fix.click()
    assert len(done) == asked and "clé de récupération" in texts[0]
    p.deleteLater(); app.processEvents()


@pytest.mark.parametrize("name, pkg, expected", [
    ("Microsoft 365 companion apps", "Microsoft.Office.Companions", True), ("x", "Microsoft.M365Companions", True),
    ("Microsoft 365 (Office)", "Microsoft.Office", False), ("Logitech Companion", "Logi.Companion", False)])
def test_retired_companion_apps(name, pkg, expected):
    assert sw.retired(sw.Upgrade(name, pkg, "1", "2", "winget")) is expected
