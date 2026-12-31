"""Premier lancement : avertissement et choix de l'annonce des versions."""
import pytest

from supcleaner.core import newversion as nv
from supcleaner.core.config import Settings


@pytest.fixture
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_welcome_is_shown_once_and_choice_is_kept(app):
    from supcleaner.gui.welcome import WelcomeDialog
    s = Settings.load()
    assert s.check_new_version and not s.welcomed
    WelcomeDialog(s).reject()
    assert not Settings.load().welcomed           # refusé : affiché de nouveau la prochaine fois
    d = WelcomeDialog(s)
    d.updates.setChecked(False)
    d.rules.setChecked(False)
    d.accept()
    again = Settings.load()
    assert again.welcomed and not again.check_new_version and not again.winapp2_auto


def test_nothing_is_asked_when_disabled_and_banner_when_newer(app, monkeypatch):
    from supcleaner.gui import main_window, settings_page
    started = []
    monkeypatch.setattr(settings_page.workers, "start", lambda *a, **k: started.append(a[1]))
    Settings(welcomed=True, check_new_version=False, winapp2_auto=False).save()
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


def test_community_rules_are_updated_at_start_unless_refused(app, monkeypatch):
    from supcleaner.cleaning import engine
    from supcleaner.gui import main_window, settings_page
    started = []
    monkeypatch.setattr(settings_page.workers, "start", lambda *a, **k: started.append((a[1], k["on_done"])))
    Settings(welcomed=True, check_new_version=False).save()
    w = main_window.MainWindow(False)
    assert w.start() and [fn for fn, _ in started] == [engine.refresh_community]
    given = []
    monkeypatch.setattr(w.cleaner, "reload_rules", given.append)
    for rules in (None, []):                                 # inchangées, puis nouvelles
        started[0][1](rules)
    assert given == [[]]
    w.prefs.w2_on.setChecked(False)
    assert w.start() and len(started) == 1                   # règles masquées : rien à télécharger
    w.deleteLater()
    app.processEvents()
