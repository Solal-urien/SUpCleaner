"""Taille de la fenêtre, largeur stable, place des boutons."""
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication

from supcleaner.core.config import Settings
from supcleaner.gui import french


@pytest.fixture
def window():
    from PySide6.QtWidgets import QApplication
    from supcleaner.gui.main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    w = MainWindow(False)
    yield w
    w.deleteLater()
    app.processEvents()


def width(page) -> int:
    page.layout().invalidate()
    page.layout().activate()
    return page.minimumSizeHint().width()


def test_a_running_task_never_widens_a_page(window):
    checked = 0
    for page in window._working_pages():
        name, before = type(page).__name__, width(page)
        if hasattr(page, "btn_cancel"):
            page.btn_cancel.show()
            assert width(page) == before, f"{name} : le bouton Annuler élargit la page"
            checked += 1
        for label in ("status", "summary"):
            if hasattr(page, label):
                getattr(page, label).setText("un message assez long " * 40)
                assert width(page) == before, f"{name} : {label} élargit la page"
    assert checked >= 6


def test_long_path_does_not_widen_the_disk_page(window):
    before = width(window.disk)
    window.disk.crumb.setText("C:\\" + "dossier_au_nom_interminable" * 20)
    assert width(window.disk) == before


def test_selection_does_not_widen_the_duplicates_page(window):
    page = window.dups
    before = width(page)
    page.btn_del.setText("Mettre à la Corbeille (12345, 123.4 Go)")
    assert width(page) == before


def test_update_button_says_what_it_does(window, monkeypatch, tmp_path):
    from supcleaner.core import updater
    window._announce("9.9.9")
    assert window.btn_version.text() == "Version 9.9.9 disponible"
    monkeypatch.setattr(updater, "app_folder", lambda: tmp_path)
    window._announce("9.9.9")
    assert window.btn_version.text() == "Mettre à jour (9.9.9)"


@pytest.fixture
def app():
    a = QApplication.instance() or QApplication([])
    assert french.install(a)
    return a


@pytest.fixture
def make_window(app):
    from supcleaner.gui.main_window import MainWindow
    made = []

    def make():
        made.append(MainWindow(False))
        return made[-1]
    yield make
    for w in made:
        w.deleteLater()
    app.processEvents()


def test_window_is_maximized_first_then_reopens_as_it_was_left(make_window):
    first = make_window()
    first.reveal()
    assert first.isMaximized()
    first.showNormal()
    first.close()
    assert Settings.load().window
    second = make_window()
    second.reveal()
    assert not second.isMaximized()
    second.setWindowState(Qt.WindowMaximized)
    second.close()
    third = make_window()
    third.reveal()
    assert third.isMaximized()
    third.close()


@pytest.mark.parametrize("saved", ["", "n'importe quoi", "é€", "AAAA"])
def test_unreadable_position_falls_back_to_maximized(make_window, saved):
    Settings(window=saved).save()
    w = make_window()
    w.reveal()
    assert w.isMaximized()
    w.close()


def test_update_button_is_at_the_top_left(make_window):
    w = make_window()
    w.reveal()
    w._announce("99.99.99")
    QApplication.processEvents()
    corner = w.btn_version.mapTo(w, QPoint(0, 0))
    assert w.btn_version.isVisible() and corner.x() < 20 and corner.y() < 40
    w.close()


@pytest.mark.parametrize("size", [9, 40])
def test_update_button_never_widens_the_menu(make_window, size):
    """La police change d'un PC à l'autre : on vérifie la mise en page, pas la largeur d'un texte."""
    w = make_window()
    w.reveal()
    w.btn_version.setStyleSheet(f"font-size: {size}pt")
    w._announce("99.99.99")
    for text in ("Mettre à jour (99.99.99)", "Téléchargement : 100 %", "Essai de la nouvelle version…",
                 "Terminer la mise à jour"):
        w.btn_version.setText(text)
        QApplication.processEvents()
        assert w.btn_version.width() == w.nav.width() - 16 and w.stack.mapTo(w, QPoint(0, 0)).x() == w.nav.width()
    w.close()


def test_linked_pages_share_one_menu_entry(window):
    """Le bilan ouvre une page, même rangée dans un onglet ; la recherche suit l'onglet affiché."""
    labels = [window.nav.item(i).text() for i in range(window.nav.count())]
    assert sum("Disque" in t for t in labels) == 1 and not any("Mode jeu" in t for t in labels)
    window._open(window.wipe)
    row = window.nav.currentRow()
    assert window._shown_page() is window.wipe and window.search.isHidden()
    window.show_page("disk")
    assert window._shown_page() is window.disk and window.nav.currentRow() == row and not window.search.isHidden()
    window.search.setText("vidéo")
    window.show_page("perf")
    assert window.search.text() == "" and window._shown_page() is window.perf
    window.show_page("disk")
    assert window.search.text() == "vidéo"
