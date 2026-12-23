"""(28) Onglet Historique : total libéré, graphique et liste des passages."""
from __future__ import annotations

import json
from datetime import date

from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from supcleaner.core.history import History
from supcleaner.core.models import human_size
from supcleaner.gui.history_chart import TimeChart, ToolChart, by_tool, over_time, tool_name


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
        self.tools, self.time = ToolChart(), TimeChart()
        charts = QHBoxLayout(); charts.setSpacing(40); charts.setContentsMargins(0, 12, 0, 12)
        charts.addWidget(self.tools, 2); charts.addWidget(self.time, 3)
        lay.addLayout(charts)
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
        self.tools.set_data("Par outil", by_tool(runs))
        self.time.set_data(*over_time(runs, date.today()))
        self.table.setRowCount(len(runs))
        for i, r in enumerate(runs):
            kind = "Simulation" if r["simulated"] and r["module"] == "cleaner" else tool_name(r["module"])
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
