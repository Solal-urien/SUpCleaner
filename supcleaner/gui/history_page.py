"""(28) Onglet Historique : total libéré, graphique et liste des passages."""
from __future__ import annotations

import json

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from supcleaner.core.history import History
from supcleaner.core.models import human_size
from supcleaner.gui.theme import ACCENT


class BarChart(QWidget):
    """Mini graphique en barres des derniers nettoyages réels."""

    def __init__(self):
        super().__init__()
        self.values: list[tuple[str, int]] = []
        self.setMinimumHeight(140)

    def set_values(self, values: list[tuple[str, int]]) -> None:
        self.values = values
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        if not self.values:
            p.setPen(QColor("#9aa0ab"))
            p.drawText(self.rect(), Qt.AlignCenter, "Aucun nettoyage réel pour l'instant")
            return
        top = max(v for _, v in self.values) or 1
        n = len(self.values)
        gap = 6
        bw = min(60, max(4, (w - gap * (n + 1)) / n))
        label_h = 18
        for i, (label, v) in enumerate(self.values):
            bh = (h - label_h - 20) * v / top
            x = gap + i * (bw + gap)
            p.setBrush(QColor(ACCENT)); p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRectF(x, h - label_h - bh, bw, bh), 3, 3)
            p.setPen(QColor("#9aa0ab"))
            p.drawText(QRectF(x - 10, h - label_h, bw + 20, label_h), Qt.AlignCenter, label)
            if bw > 40:
                p.drawText(QRectF(x - 10, h - label_h - bh - 18, bw + 20, 16), Qt.AlignCenter, human_size(v))


class HistoryPage(QWidget):
    def __init__(self, history: History):
        super().__init__()
        self.history = history
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 16)
        t = QLabel("Historique"); t.setObjectName("title")
        lay.addWidget(t)
        self.total = QLabel(); self.total.setObjectName("big")
        sub = QLabel("libérés au total (hors simulations)"); sub.setObjectName("muted")
        lay.addWidget(self.total); lay.addWidget(sub)
        self.chart = BarChart()
        lay.addWidget(self.chart)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Date", "Type", "Libéré", "Fichiers", "Autres", "Erreurs"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.cellDoubleClicked.connect(self._details)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout(); row.addStretch()
        clear = QPushButton("Effacer l'historique"); clear.clicked.connect(self._clear)
        row.addWidget(clear); lay.addLayout(row)
        self.refresh()

    def refresh(self) -> None:
        runs = self.history.all()
        self._runs = runs
        self.total.setText(human_size(self.history.total_freed()))
        real = [r for r in runs if not r["simulated"]][:20][::-1]
        self.chart.set_values([(f'{r["ts"][8:10]}/{r["ts"][5:7]}', r["bytes"]) for r in real])
        self.table.setRowCount(len(runs))
        for i, r in enumerate(runs):
            kind = ("Simulation" if r["simulated"] else "Nettoyage") if r["module"] == "cleaner" \
                else r["module"].capitalize()
            vals = [r["ts"].replace("T", " "), kind,
                    human_size(r["bytes"]), str(r["files"]), str(r["items"]), str(r["errors"])]
            for j, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if r["simulated"]:
                    it.setForeground(QColor("#9aa0ab"))
                self.table.setItem(i, j, it)

    def _details(self, row: int, _col: int) -> None:
        d = json.loads(self._runs[row]["details"] or "{}")
        lines = [f"{k} : {human_size(v)}" for k, v in sorted(d.get("per_rule", {}).items(), key=lambda kv: -kv[1])]
        if d.get("errors"):
            lines += ["", "Éléments ignorés :"] + d["errors"][:30]
        QMessageBox.information(self, "Détail", "\n".join(lines) or "Aucun détail.")

    def _clear(self) -> None:
        if QMessageBox.question(self, "Historique", "Effacer tout l'historique ?") == QMessageBox.Yes:
            self.history.clear()
            self.refresh()
