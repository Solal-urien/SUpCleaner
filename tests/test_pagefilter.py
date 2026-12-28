"""Recherche dans une page (Ctrl+F) : une ligne masquée n'est jamais traitée."""
import pytest

from supcleaner.gui import common
from supcleaner.gui.pagefilter import PageFilter

QtWidgets = pytest.importorskip("PySide6.QtWidgets")


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def page(app):
    w = QtWidgets.QWidget()
    lay = QtWidgets.QVBoxLayout(w)
    w.table = common.make_table(["", "Nom"])
    lay.addWidget(w.table)
    return w


def fill(t, names):
    t.setSortingEnabled(False); t.setRowCount(len(names))
    for r, n in enumerate(names):
        common.fill_row(t, r, ["", n], data=n)
        common.check_cell(t, r, n)


def test_hidden_rows_are_never_acted_on(page):
    f = PageFilter(page)
    fill(page.table, ["Éditeur", "Lecteur", "Jeu"])
    f.set("EDITEUR")                                    # ni accents ni majuscules
    assert common.checked_data(page.table) == ["Éditeur"]
    page.table.selectAll()
    assert common.selected_data(page.table) == ["Éditeur"]
    f.set("")
    assert len(common.checked_data(page.table)) == 3


def test_filter_is_applied_again_when_the_table_is_refilled(page, app):
    f = PageFilter(page)
    f.set("jeu")
    fill(page.table, ["Jeu", "Lecteur"])
    from PySide6.QtTest import QTest
    QTest.qWait(200)
    assert common.checked_data(page.table) == ["Jeu"]


def test_tree_filter_keeps_parents_and_children(app):
    w = QtWidgets.QWidget()
    lay = QtWidgets.QVBoxLayout(w)
    tree = QtWidgets.QTreeWidget(); lay.addWidget(tree)
    a = QtWidgets.QTreeWidgetItem(tree, ["Disque"]); a1 = QtWidgets.QTreeWidgetItem(a, ["Température"])
    a2 = QtWidgets.QTreeWidgetItem(a, ["Usure"]); b = QtWidgets.QTreeWidgetItem(tree, ["Batterie"])
    f = PageFilter(w)
    f.set("temperature")
    assert not a.isHidden() and not a1.isHidden() and a2.isHidden() and b.isHidden()
    f.set("disque")
    assert not a1.isHidden() and not a2.isHidden()


def test_hidden_duplicate_is_not_deleted(app, monkeypatch, tmp_path):
    from supcleaner import duplicates as dup
    from supcleaner.core.history import History
    from supcleaner.gui.duplicates_page import DuplicatesPage
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "data")); (tmp_path / "data").mkdir()
    for n in ("photo_a", "photo_b", "texte_a", "texte_b"):
        (tmp_path / n).write_bytes(n[:5].encode() * 1000)
    p = DuplicatesPage(History())
    p.groups, _ = dup.find([str(tmp_path)])
    p._fill(); p._auto()
    assert len(p._selected()) == 2
    PageFilter(p).set("photo_")
    assert len(p._selected()) == 1 and "photo_" in next(iter(p._selected()))
