"""Éléments d'interface partagés par les pages."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
import threading

from PySide6.QtWidgets import (QAbstractItemView, QApplication, QLabel, QMessageBox,
                               QPushButton, QTableWidget, QTabWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from supcleaner.gui import workers

MUTED = QColor("#8a909b")
WARN = QColor("#e0a040")
BAD = QColor("#e06c6c")
GOOD = QColor("#5cb87a")

SIZE_HINT = "Couleur de la taille : rouge dès 1 Go, orange dès 100 Mo, vert en dessous."


def size_color(size: float) -> QColor | None:
    """Couleur d'une place à libérer : plus elle est grande, plus elle saute aux yeux. Rien à libérer : None."""
    if size <= 0:
        return None
    return BAD if size >= 1024 ** 3 else WARN if size >= 100 * 1024 ** 2 else GOOD


class SortItem(QTableWidgetItem):
    """Cellule triée selon une clé (ex. taille en octets) plutôt que le texte."""

    def __init__(self, text: str, key: Any = None):
        super().__init__(text)
        self.key = key if key is not None else text.lower()

    def __lt__(self, other):
        try:
            return self.key < other.key
        except (TypeError, AttributeError):
            return super().__lt__(other)


SHORT, NARROWEST = 140, 140      # pixels : colonne courte (« Type », « Taille »), et limite avant défilement horizontal


def share_width(natural: list[int], available: int) -> list[int]:
    """Largeur de chaque colonne, à partir de celle de son contenu et de la place disponible.

    Place en trop : les colonnes courtes gardent la largeur de leur contenu, les longues se partagent le reste
    (toutes, s'il n'y a aucune colonne longue).
    Place insuffisante : seules les plus larges sont réduites, toutes à la même limite.
    """
    spare = available - sum(natural)
    if spare >= 0:
        long = [i for i, w in enumerate(natural) if w > SHORT] or list(range(len(natural)))
        total, out = sum(natural[i] for i in long), list(natural)
        for i in long:
            out[i] += spare * natural[i] // max(1, total)
        out[long[-1]] += available - sum(out)            # pixels perdus dans les arrondis
        return out
    low, high = NARROWEST, max(NARROWEST, *natural)
    while low < high:                                    # plus grande limite qui tient dans la place disponible
        middle = (low + high + 1) // 2
        if sum(min(w, middle) for w in natural) <= available:
            low = middle
        else:
            high = middle - 1
    out = [min(w, low) for w in natural]
    rest = available - sum(out)
    if rest > 0:
        out[natural.index(max(natural))] += rest
    return out


class Table(QTableWidget):
    """Tableau dont les colonnes suivent leur contenu et remplissent la largeur, même quand la fenêtre change."""

    def __init__(self, rows: int, columns: int):
        super().__init__(rows, columns)
        self._natural: list[int] = []
        self._ours = False                               # largeur changée par nous, et non à la souris
        self.horizontalHeader().sectionResized.connect(self._resized)

    def fit(self) -> None:
        """À appeler après un remplissage : mesure le contenu, puis répartit."""
        self._ours = True
        self.resizeColumnsToContents()
        self._ours = False
        self._natural = [self.columnWidth(c) for c in range(self.columnCount())]
        self._share()

    def _share(self) -> None:
        if not self._natural:
            return
        self._ours = True
        for c, w in enumerate(share_width(self._natural, self.viewport().width())):
            self.setColumnWidth(c, w)
        self._ours = False

    def _resized(self, column: int, _old: int, new: int) -> None:
        if not self._ours and column < len(self._natural):
            self._natural[column] = new                  # réglée à la souris : gardée comme largeur du contenu

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._natural:
            self._share()
        else:
            self.fit()


def make_table(headers: list[str]) -> Table:
    t = Table(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().hide()
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setAlternatingRowColors(True)
    t.setSortingEnabled(True)
    t.setWordWrap(False)
    return t


def fill_row(t: QTableWidget, row: int, cells: list, data: Any = None,
             color: QColor | None = None) -> None:
    """cells : texte ou (texte, clé de tri) ou (texte, clé, couleur)."""
    for col, c in enumerate(cells):
        if isinstance(c, tuple):
            text, key = c[0], c[1]
            col_color = c[2] if len(c) > 2 else None
        else:
            text, key, col_color = str(c), None, None
        it = SortItem(text, key)
        it.setToolTip(text)
        if col == 0 and data is not None:
            it.setData(Qt.UserRole, data)
        if col_color is not None:
            it.setForeground(col_color)
        elif color is not None:
            it.setForeground(color)
        t.setItem(row, col, it)


def selected_data(t: QTableWidget) -> list:
    """Données des lignes sélectionnées ET visibles : une ligne masquée par la recherche ne compte pas."""
    rows = sorted({i.row() for i in t.selectedIndexes() if not t.isRowHidden(i.row())})
    return [t.item(r, 0).data(Qt.UserRole) for r in rows if t.item(r, 0)]


def check_cell(t: QTableWidget, row: int, data: Any, checked: bool = True, enabled: bool = True) -> None:
    """Case à cocher dans la première colonne."""
    box = QTableWidgetItem()
    box.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled if enabled else Qt.ItemIsUserCheckable)
    box.setCheckState(Qt.Checked if checked and enabled else Qt.Unchecked)
    box.setData(Qt.UserRole, data)
    t.setItem(row, 0, box)


def checked_data(t: QTableWidget) -> list:
    """Données des lignes cochées ET visibles (voir selected_data)."""
    items = [t.item(r, 0) for r in range(t.rowCount()) if not t.isRowHidden(r)]
    return [it.data(Qt.UserRole) for it in items if it is not None and it.checkState() == Qt.Checked]


def remember_selection(t: QTableWidget, key: Callable[[Any], Any]) -> set:
    return {key(d) for d in selected_data(t) if d is not None}


def restore_selection(t: QTableWidget, keys: set, key: Callable[[Any], Any]) -> None:
    """Re-sélectionne les mêmes éléments après reconstruction / tri du tableau."""
    from PySide6.QtCore import QItemSelectionModel
    t.clearSelection()
    if not keys:
        return
    sm = t.selectionModel()
    for r in range(t.rowCount()):
        it = t.item(r, 0)
        if it is not None and key(it.data(Qt.UserRole)) in keys:
            sm.select(t.model().index(r, 0),
                      QItemSelectionModel.Select | QItemSelectionModel.Rows)


def page_header(title: str, subtitle: str = "") -> QWidget:
    w = QWidget(); v = QVBoxLayout(w); v.setContentsMargins(0, 0, 0, 0)
    t = QLabel(title); t.setObjectName("title"); v.addWidget(t)
    if subtitle:
        s = QLabel(subtitle); s.setObjectName("muted"); s.setWordWrap(True); v.addWidget(s)
    return w


class TabbedPage(QWidget):
    """Une entrée du menu qui réunit plusieurs pages liées, chacune dans un onglet."""

    def __init__(self, title: str, pages: list[tuple[str, QWidget]]):
        super().__init__()
        lay = QVBoxLayout(self); lay.setContentsMargins(24, 20, 24, 16)
        lay.addWidget(page_header(title))
        self.tabs = QTabWidget(); lay.addWidget(self.tabs, 1)
        for name, page in pages:
            inner = page.layout()
            if inner is not None:
                inner.setContentsMargins(8, 12, 8, 4)
            own_title = page.findChild(QLabel, "title")
            if own_title is not None:
                own_title.hide()                         # déjà écrit sur l'onglet
            self.tabs.addTab(page, name)


@contextmanager
def wait_cursor():
    QApplication.setOverrideCursor(Qt.WaitCursor)
    try:
        yield
    finally:
        QApplication.restoreOverrideCursor()


def run_bg(owner: QWidget, fn: Callable, on_done: Callable, *args, on_error: Callable | None = None) -> None:
    """Arrière-plan ; on_done et on_error s'exécutent toujours dans le fil principal."""
    workers.start(owner, fn, *args, on_done=on_done,
                  on_error=on_error or (lambda msg: QMessageBox.critical(owner, "Erreur", msg)))


def try_action(owner: QWidget, fn: Callable, *args) -> bool:
    try:
        with wait_cursor():
            fn(*args)
        return True
    except Exception as e:
        QMessageBox.critical(owner, "Action impossible", str(e))
        return False


class LazyPage(QWidget):
    """Page qui charge seule ses données, à sa première ouverture (lectures PowerShell lentes).

    Règle commune : une page qui n'a rien à demander se remplit seule (bouton « Actualiser » pour
    relire) ; une page où il faut d'abord choisir quoi examiner attend le bouton « Analyser ».
    """

    def __init__(self):
        super().__init__()
        self._loaded = False
        self.cancel = threading.Event()

    def showEvent(self, ev):
        super().showEvent(ev)
        if not self._loaded:
            self._loaded = True
            self.refresh()

    def refresh(self) -> None:  # redéfinie par chaque page
        raise NotImplementedError


def cancel_button() -> QPushButton:
    """Bouton « Annuler », visible seulement pendant une tâche. Sa place reste réservée quand il est
    caché : sans cela, son apparition élargissait la page, donc toute la fenêtre."""
    b = QPushButton("Annuler")
    keep = b.sizePolicy()
    keep.setRetainSizeWhenHidden(True)
    b.setSizePolicy(keep)
    b.hide()
    return b
