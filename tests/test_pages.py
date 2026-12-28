"""Comportement commun des pages."""
import pytest

from supcleaner.gui import common

QtWidgets = pytest.importorskip("PySide6.QtWidgets")


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_pages_without_a_choice_load_by_themselves(app):
    """Règle commune : seules les pages où l'on choisit quoi examiner attendent un clic."""
    from supcleaner.gui import (cleaner_page, disk_page, duplicates_page, extensions_page, orphans_page, perf_pages,
                              startup_page, system_pages, uninstall_page, updates_pages)
    for cls in (startup_page.StartupPage, extensions_page.ExtensionsPage, uninstall_page.UninstallPage,
                orphans_page.OrphansPage, perf_pages.PerformancePage, perf_pages.GameModePage,
                updates_pages.SoftwarePage, updates_pages.DriversPage, system_pages.RestorePage,
                system_pages.HardwarePage):
        assert issubclass(cls, common.LazyPage), cls
    for cls in (cleaner_page.CleanerPage, disk_page.DiskPage, duplicates_page.DuplicatesPage):
        assert not issubclass(cls, common.LazyPage), cls


def test_table_checkboxes_are_styled_like_the_others():
    from supcleaner.gui import theme
    assert "QTableWidget::indicator:unchecked" in theme.stylesheet("dark")


def test_last_column_always_reaches_the_right_edge(app):
    """Qt laissait parfois un vide à droite après un nouveau remplissage (page Désinstalleur, 1.4.0)."""
    from supcleaner.gui.common import fill_row, fit_columns, make_table
    t = make_table(["Nom", "Éditeur", "Type"])
    t.show()
    for width, name in ((1300, "x" * 400), (1000, "court"), (900, "court"), (2000, "x" * 60)):
        t.resize(width, 400)
        t.setRowCount(1)
        fill_row(t, 0, [name, "éditeur", "Store"])
        fit_columns(t, {0: 380})
        app.processEvents()
        assert t.columnWidth(0) <= 380 and t.horizontalHeader().length() == t.viewport().width(), width
    t.close()
