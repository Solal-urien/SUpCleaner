"""0.14.0 : avertissement au premier lancement et annonce des nouvelles versions."""
import io
import json
import urllib.error
import urllib.request
from datetime import datetime, timedelta

import pytest

from supcleaner import __version__
from supcleaner.core import newversion as nv
from supcleaner.core.config import Settings


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def answer(monkeypatch, body=None, error=None):
    calls = []

    def urlopen(req, timeout):
        calls.append(req)
        if error:
            raise error
        return io.BytesIO(json.dumps(body).encode())
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    return calls


def test_versions_are_compared_as_numbers():
    assert nv.parse("v0.10.0") > nv.parse("0.9.9")
    for bad in (None, "", "v1", "1.2.3-beta", "1.2.3/../x", "https://x", "1.2.\u0663"):
        assert nv.parse(bad) is None
    assert nv._newer(__version__) == "" and nv._newer("v0.1.0") == "" and nv._newer("v999.0.0") == "999.0.0"


def test_the_page_always_belongs_to_our_repository(monkeypatch):
    answer(monkeypatch, {"tag_name": "v999.1.2", "html_url": "https://pirate.example/"})
    assert nv.page(nv.check().newer) == "https://github.com/Solal-urien/SUpCleaner/releases/tag/v999.1.2"
    with pytest.raises(ValueError):
        nv.page("../../autre")


def test_no_published_version_is_not_an_error(monkeypatch):
    answer(monkeypatch, error=urllib.error.HTTPError(nv.API, 404, "Not Found", None, None))
    assert nv.check() == nv.Result("", False)


@pytest.mark.parametrize("body", [{}, [], {"tag_name": "nouvelle"}, {"tag_name": None}])
def test_unknown_answer_is_refused(monkeypatch, body):
    answer(monkeypatch, body)
    with pytest.raises(ValueError):
        nv.check()


def test_github_is_asked_once_a_day_and_learns_nothing(monkeypatch):
    calls = answer(monkeypatch, {"tag_name": "v999.0.0"})
    assert nv.daily().newer == nv.daily().newer == "999.0.0"
    assert len(calls) == 1 and calls[0].data is None and calls[0].full_url == nv.API
    assert calls[0].headers["User-agent"] == "SUpCleaner"
    for shift in (timedelta(days=2), timedelta(days=-2)):          # trop ancien, ou horloge changée
        nv._file().write_text(json.dumps({"date": (datetime.now() - shift).isoformat(), "version": ""}),
                              encoding="utf-8")
        nv.daily()
    assert len(calls) == 3


def test_offline_start_is_silent(monkeypatch):
    answer(monkeypatch, error=urllib.error.URLError("hors ligne"))
    assert nv.daily() == nv.Result()


def test_welcome_is_shown_once_and_choice_is_kept(app):
    from supcleaner.gui.welcome import WelcomeDialog
    s = Settings.load()
    assert s.check_new_version and not s.welcomed
    WelcomeDialog(s).reject()
    assert not Settings.load().welcomed           # refusé : affiché de nouveau la prochaine fois
    d = WelcomeDialog(s)
    d.updates.setChecked(False)
    d.accept()
    again = Settings.load()
    assert again.welcomed and not again.check_new_version


def test_nothing_is_asked_when_disabled_and_banner_when_newer(app, monkeypatch):
    from supcleaner.gui import main_window, settings_page
    started = []
    monkeypatch.setattr(settings_page.workers, "start", lambda *a, **k: started.append(a[1]))
    Settings(welcomed=True, check_new_version=False).save()
    w = main_window.MainWindow(False)
    assert w.start() and started == [] and w.btn_version.isHidden()
    w.prefs.upd.setChecked(True)
    assert w.start() and started == [nv.daily]
    w.prefs._version_done(nv.Result("999.0.0"))
    assert not w.btn_version.isHidden() and "999.0.0" in w.btn_version.text()
    opened = []
    monkeypatch.setattr(nv, "open_page", opened.append)
    w.btn_version.click()
    assert opened == ["999.0.0"]
    w.deleteLater()
    app.processEvents()


def test_refusing_the_warning_closes_the_application(app, monkeypatch):
    from supcleaner.gui import main_window
    monkeypatch.setattr(main_window.WelcomeDialog, "exec", lambda self: main_window.WelcomeDialog.Rejected)
    w = main_window.MainWindow(False)
    assert w.start() is False
    w.deleteLater()
    app.processEvents()
