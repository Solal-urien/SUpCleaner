"""0.17.0 : boutons de Qt en français, taille de la fenêtre, bouton de mise à jour visible."""
import re

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QMessageBox

from supcleaner.core.config import Settings
from supcleaner.gui import french

ENGLISH = re.compile(r"\b(yes|no|cancel|close|save|open|apply|help|discard|abort|retry|ignore|reset|restore|"
                     r"defaults|all|don't)\b", re.I)


@pytest.fixture
def app():
    a = QApplication.instance() or QApplication([])
    assert french.install(a)
    return a


def test_every_standard_button_is_french(app):
    for kind in (QMessageBox, QDialogButtonBox):
        for button in kind.StandardButton:
            box = kind()
            made = box.addButton(button) if button.name not in ("NoButton", "FirstButton", "LastButton") else None
            if made is not None and made.text():
                text = made.text().replace("&", "")
                assert not ENGLISH.search(text), f"{button.name} : « {text} »"
            box.deleteLater()
    box = QMessageBox()
    texts = [box.addButton(b).text().replace("&", "") for b in (QMessageBox.Yes, QMessageBox.No, QMessageBox.Cancel)]
    assert texts == ["Oui", "Non", "Annuler"]
    box.deleteLater()


def test_missing_translation_is_reported(app, monkeypatch, tmp_path):
    monkeypatch.setattr(french, "_loaded", [])
    monkeypatch.setattr(french.QLibraryInfo, "path", lambda *_: str(tmp_path))
    assert french.install(app) is False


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
