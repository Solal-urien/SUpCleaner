"""Carte en boîtes cliquables de l'analyse du disque."""
from __future__ import annotations

import colorsys

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QToolTip, QWidget

from supcleaner.core.models import human_size
from supcleaner.diskmap import Node
from supcleaner.treemap_layout import squarify

HEADER = 16        # bandeau du nom dans les boîtes assez grandes
MIN_NEST_W, MIN_NEST_H = 70, 46
MAX_BOXES = 400    # au-delà, les plus petits sont regroupés


class FilesBox:
    """Pseudo-élément : les fichiers posés directement dans un dossier."""

    def __init__(self, node: Node):
        self.node = node
        self.name = f"(fichiers : {node.own_files})"
        self.size = node.own_size
        self.path = node.path


def _items(node: Node) -> list:
    kids = [c for c in node.sorted_children() if c.size > 0]
    items: list = kids[:MAX_BOXES]
    if node.own_size > 0:
        items.append(FilesBox(node))
    return sorted(items, key=lambda it: -it.size)


class TreemapWidget(QWidget):
    node_changed = Signal(object)    # Node affiché
    open_requested = Signal(str)     # double-clic : ouvrir dans l'Explorateur

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setMinimumSize(300, 220)
        self.node: Node | None = None
        self.path_stack: list[Node] = []      # pour « Remonter »
        self._hits: list[tuple[QRectF, object]] = []

    # ------------------------------------------------------------------ navigation
    def set_root(self, node: Node) -> None:
        self.path_stack = []
        self.set_node(node, push=False)

    def set_node(self, node: Node, push: bool = True) -> None:
        if push and self.node is not None and node is not self.node:
            self.path_stack.append(self.node)
        self.node = node
        self.update()
        self.node_changed.emit(node)

    def show_path(self, chain: list[Node]) -> None:
        """Affiche le dernier dossier d'une chaîne racine -> ... -> dossier."""
        if not chain:
            return
        self.path_stack = chain[:-1]
        self.node = chain[-1]
        self.update()
        self.node_changed.emit(self.node)

    def go_up(self) -> None:
        if self.path_stack:
            self.node = self.path_stack.pop()
            self.update()
            self.node_changed.emit(self.node)

    # ------------------------------------------------------------------ dessin
    @staticmethod
    def _color(index: int, depth: int) -> QColor:
        hue = (index * 0.618033988749895) % 1.0
        light = 0.42 + 0.10 * depth
        r, g, b = colorsys.hls_to_rgb(hue, min(light, 0.7), 0.55)
        return QColor(int(r * 255), int(g * 255), int(b * 255))

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, False)
        p.fillRect(self.rect(), QColor("#16181d"))
        self._hits = []
        if self.node is None or self.node.size <= 0:
            p.setPen(QColor("#8a909b"))
            p.drawText(self.rect(), Qt.AlignCenter, "Lancez une analyse pour afficher la carte.")
            return
        items = _items(self.node)
        rects = squarify([it.size for it in items], 2, 2, self.width() - 4, self.height() - 4)
        font = QFont(self.font()); font.setPointSize(8)
        p.setFont(font)
        for idx, (it, (x, y, w, h)) in enumerate(zip(items, rects)):
            self._draw_box(p, it, QRectF(x, y, w, h), idx, 0)

    def _draw_box(self, p: QPainter, it, r: QRectF, idx: int, depth: int) -> None:
        if r.width() < 2 or r.height() < 2:
            return
        color = self._color(idx, depth) if not isinstance(it, FilesBox) else QColor("#4b5160")
        p.fillRect(r, color)
        p.setPen(QPen(QColor("#16181d"), 1))
        p.drawRect(r)
        self._hits.append((r, it))
        label = f"{it.name}  {human_size(it.size)}"
        nest = (depth == 0 and isinstance(it, Node) and it.children
                and r.width() >= MIN_NEST_W and r.height() >= MIN_NEST_H)
        if r.width() > 50 and r.height() > 14:
            p.setPen(QColor("#ffffff"))
            text_r = r.adjusted(3, 1, -3, 0)
            text_r.setHeight(HEADER if nest else r.height())
            flags = Qt.AlignLeft | (Qt.AlignTop if nest else Qt.AlignVCenter)
            p.drawText(text_r, flags, p.fontMetrics().elidedText(label, Qt.ElideRight, int(text_r.width())))
        if nest:
            inner = r.adjusted(2, HEADER, -2, -2)
            sub = _items(it)
            rects = squarify([s.size for s in sub], inner.x(), inner.y(), inner.width(), inner.height())
            for s, (x, y, w, h) in zip(sub, rects):
                self._draw_box(p, s, QRectF(x, y, w, h), idx, depth + 1)

    # ------------------------------------------------------------------ souris
    def _hit(self, pos: QPointF):
        for r, it in reversed(self._hits):  # le plus profond d'abord
            if r.contains(pos):
                return it
        return None

    def mouseMoveEvent(self, ev) -> None:
        it = self._hit(ev.position())
        if it is not None:
            pct = 100 * it.size / self.node.size if self.node and self.node.size else 0
            QToolTip.showText(ev.globalPosition().toPoint(),
                              f"{it.path}\n{human_size(it.size)} ({pct:.1f} % de ce dossier)", self)

    def mousePressEvent(self, ev) -> None:
        if ev.button() == Qt.RightButton:
            self.go_up()
            return
        it = self._hit(ev.position())
        if isinstance(it, Node) and it.children and self.node is not None:
            # clic dans une sous-boîte : on descend de deux niveaux d'un coup
            if it not in self.node.children.values():
                parent = next((c for c in self.node.children.values() if it in c.children.values()), None)
                if parent is not None:
                    self.path_stack.append(self.node)
                    self.node = parent
            self.set_node(it)

    def mouseDoubleClickEvent(self, ev) -> None:
        it = self._hit(ev.position())
        if it is not None:
            self.open_requested.emit(it.path)
