"""Textes propres à Qt en français : « Oui », « Non », « Annuler », menus des champs de texte…

Qt affiche ses boutons standard en anglais tant qu'on ne charge pas sa traduction (un fichier .qm
fourni avec PySide6). Les textes de SUpCleaner, eux, sont écrits directement en français.
"""
from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QLibraryInfo, QLocale, QTranslator

_loaded: list[QTranslator] = []          # Qt ne garde pas l'objet : sans référence, la traduction disparaît


def install(app: QCoreApplication) -> bool:
    """Charge la traduction ; False si le fichier manque (vérifié par l'autotest de l'exécutable)."""
    QLocale.setDefault(QLocale(QLocale.French, QLocale.France))
    if not _loaded:
        t = QTranslator()
        if not t.load("qtbase_fr", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
            return False
        app.installTranslator(t)
        _loaded.append(t)
    return True
