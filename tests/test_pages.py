"""Comportement commun des pages."""
import pytest
from hypothesis import given, strategies as st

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


def test_columns_follow_their_content_and_fill_the_width(app):
    """« Type » prenait toute la place libre du Désinstalleur (1.5.0), et un vide restait à droite avant (1.4.0)."""
    from supcleaner.gui.common import SHORT, fill_row, make_table
    t = make_table(["Nom", "Éditeur", "Type"])
    t.show()
    for width, name in ((1300, "x" * 400), (1000, "court"), (900, "un nom de programme assez long"), (2000, "x" * 60)):
        t.setRowCount(1)
        fill_row(t, 0, [name, "éditeur", "Utilisateur"])
        t.fit()
        for w in (width, width + 300):                   # rempli, puis fenêtre agrandie
            t.resize(w, 400)
            app.processEvents()
            assert t.horizontalHeader().length() == t.viewport().width(), w
            assert t.columnWidth(2) >= t.sizeHintForColumn(2), "contenu coupé"
            if name != "court":
                assert t.columnWidth(2) <= SHORT, "colonne courte trop large"
    t.close()


def test_a_column_set_with_the_mouse_keeps_its_width(app):
    from supcleaner.gui.common import fill_row, make_table
    t = make_table(["Nom", "Type"])
    t.resize(900, 300)
    t.show()
    t.setRowCount(1)
    fill_row(t, 0, ["un nom de programme assez long " * 2, "Store"])
    t.fit()
    t.setColumnWidth(1, 130)                             # même effet que tirer le bord de la colonne
    t.resize(1200, 300)
    app.processEvents()
    assert t.columnWidth(1) == 130
    t.close()


@given(st.lists(st.integers(20, 3000), min_size=1, max_size=9), st.integers(0, 4000))
def test_shared_widths(natural, available):
    from supcleaner.gui.common import NARROWEST, share_width
    out = share_width(natural, available)
    assert len(out) == len(natural)
    assert all(w >= min(n, NARROWEST) for w, n in zip(out, natural))
    if sum(min(n, NARROWEST) for n in natural) <= available:
        assert sum(out) == available                     # ni vide à droite, ni défilement
    if sum(natural) <= available:
        assert all(w >= n for w, n in zip(out, natural))
