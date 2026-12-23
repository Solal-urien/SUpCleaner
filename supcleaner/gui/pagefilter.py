"""Champ de recherche commun : filtre les tableaux et les arbres de la page affichée.

Les lignes sont masquées, jamais retirées. Les actions des pages (supprimer, mettre à jour...) ne
portent que sur les lignes visibles : ce qui est masqué ne peut pas être supprimé par surprise.
Une page qui a son propre filtre (Nettoyage) fournit set_filter(texte) et garde ses règles.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, QTimer, Slot
from PySide6.QtWidgets import QTableWidget, QTreeWidget, QTreeWidgetItem, QWidget

from supcleaner.core import textsearch


class PageFilter(QObject):
    def __init__(self, page: QWidget):
        super().__init__(page)
        self.page, self.text = page, ""
        self.own = getattr(page, "set_filter", None)
        self.tables: list[QTableWidget] = []
        self.trees: list[QTreeWidget] = []
        self.supported = self.own is not None
        if self.own is not None or not getattr(page, "searchable", True):
            return
        self.tables = page.findChildren(QTableWidget)
        self.trees = page.findChildren(QTreeWidget)
        self.supported = bool(self.tables or self.trees)
        # Tableau rempli à nouveau ou trié : le filtre est réappliqué, une seule fois par rafale
        self.timer = QTimer(self); self.timer.setSingleShot(True); self.timer.setInterval(80)
        self.timer.timeout.connect(self.apply)
        for view in (*self.tables, *self.trees):
            m = view.model()
            for sig in (m.rowsInserted, m.rowsRemoved, m.layoutChanged, m.dataChanged, m.modelReset):
                sig.connect(self._later)

    @Slot()      # emplacement déclaré : Qt n'a pas à le retrouver par son nom pendant la fermeture
    def _later(self) -> None:
        if self.text:
            self.timer.start()

    def set(self, text: str) -> None:
        text = text.strip()
        if text == self.text:
            return
        self.text = text
        if self.own is not None:
            self.own(text)
        else:
            self.apply()

    @Slot()
    def apply(self) -> None:
        for t in self.tables:
            for r in range(t.rowCount()):
                t.setRowHidden(r, bool(self.text) and not self._row_matches(t, r))
        for tree in self.trees:
            for i in range(tree.topLevelItemCount()):
                self._visit(tree.topLevelItem(i), False)
        changed = getattr(self.page, "filter_changed", None)
        if changed is not None:
            changed()

    def _row_matches(self, t: QTableWidget, r: int) -> bool:
        cells = [t.item(r, c) for c in range(t.columnCount())]
        return textsearch.matches(self.text, *(s for it in cells if it is not None for s in (it.text(), it.toolTip())))

    def _visit(self, item: QTreeWidgetItem | None, inherited: bool) -> bool:
        """Garde une ligne si elle, un de ses parents ou un de ses enfants correspond."""
        if item is None:
            return False
        own = inherited or not self.text or textsearch.matches(
            self.text, *(s for c in range(item.columnCount()) for s in (item.text(c), item.toolTip(c))))
        kids = [self._visit(item.child(i), own) for i in range(item.childCount())]
        if self.text and not own and any(kids):
            item.setExpanded(True)
        visible = own or any(kids)
        item.setHidden(not visible)
        return visible
