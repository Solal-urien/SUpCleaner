"""0.12.0 : recherche commune, onglets unifiés, pilotes facultatifs, désinstalleur disparu, exécutable."""
import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from supcleaner import health, uninstaller as un  # noqa: E402
from supcleaner.core import registry, shortcut  # noqa: E402
from supcleaner.gui import common  # noqa: E402
from supcleaner.gui.pagefilter import PageFilter  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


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


def test_optional_drivers_inform_without_changing_the_score():
    class U:
        title = "Pilote audio"
    ok = health.Check("Sécurité", "x", "ok", "")
    c = health.optional_drivers_check([U()])
    assert c.level == "info" and "Pilote audio" in c.value and c.fix == "drivers"
    assert health.score([ok, c]) == 100


# ------------------------------------------------------------------ désinstalleur disparu
@pytest.fixture
def ghost(monkeypatch, tmp_path):
    fake = registry.FakeRegistry()
    monkeypatch.setattr(registry, "REG", fake)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path)); monkeypatch.setenv("OUTILS", str(tmp_path))
    fake.put("HKLM", un.UNINSTALL + r"\Fantome", {"DisplayName": "Fantome"})
    return un.Program("Fantome", hive="HKLM", key="Fantome", uninstall=f'"{tmp_path / "absent.exe"}" /S')


def test_missing_uninstaller_is_detected_and_its_entry_offered(ghost, tmp_path):
    assert un.uninstaller_missing(ghost)
    left = [l for l in un.find_leftovers(ghost, []) if l.kind == "Registre" and l.path.endswith("Fantome")]
    assert left and not left[0].preselected
    un.remove_leftover(left[0])
    assert not un.still_installed(ghost)
    assert list((tmp_path / "SUpCleaner" / "backups" / "registry").glob("*.reg"))


def test_existing_or_windows_uninstallers_are_not_missing(ghost, tmp_path):
    (tmp_path / "u.exe").write_bytes(b"x")
    ghost.uninstall = f"%OUTILS%{os.sep}u.exe /S"                   # variable développée
    assert not un.uninstaller_missing(ghost)
    ghost.uninstall = "MsiExec.exe /X{0000}"                        # trouvé par Windows
    assert not un.uninstaller_missing(ghost)


# ------------------------------------------------------------------ exécutable
def test_shortcut_target_from_the_executable(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "executable", str(tmp_path / "SUpCleaner.exe"))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert shortcut.target() == (str(tmp_path / "SUpCleaner.exe"), "--admin", str(tmp_path))
    monkeypatch.setattr(sys, "frozen", False)
    assert shortcut.target()[1] == "-m supcleaner --admin"


def test_every_data_file_is_in_the_pyinstaller_recipe():
    spec = (ROOT / "SUpCleaner.spec").read_text(encoding="utf-8")
    assets = ROOT / "supcleaner" / "assets"        # copié en entier par la recette
    kinds = {p.suffix for p in (ROOT / "supcleaner").rglob("*") if p.is_file() and p.parent != assets} - {".py", ".pyc"}
    assert kinds <= {".yaml", ".svg", ".ico", ".png"}, f"type de fichier absent de SUpCleaner.spec : {kinds}"
    assert '"*.yaml"' in spec and '"*.svg"' in spec and '"assets" / "*"' in spec


def test_version_shown_by_windows():
    sys.path.insert(0, str(ROOT / "tools"))
    import build_exe
    assert "(0, 12, 0, 0)" in build_exe.version_text("0.12.0")


def test_no_qt_message_crash_without_console(monkeypatch):
    from supcleaner.core import log as logmod
    from PySide6.QtCore import qInstallMessageHandler, qWarning
    logmod.install_qt_handler()
    monkeypatch.setattr(sys, "stderr", None)
    try:
        qWarning("essai")
    finally:
        qInstallMessageHandler(None)
