"""Boutons de Qt en français."""
import re

import pytest
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QMessageBox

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
