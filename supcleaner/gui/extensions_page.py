"""Onglet Extensions des navigateurs (10)."""
from __future__ import annotations

import webbrowser

from PySide6.QtWidgets import (QApplication, QComboBox, QHBoxLayout, QLabel, QMessageBox, QPushButton,
                               QVBoxLayout)

from supcleaner import extensions as ex
from supcleaner.gui.common import (LazyPage, BAD, GOOD, MUTED, WARN, fill_row, make_table, page_header,
                                remember_selection, restore_selection, run_bg, selected_data)

RISK = {"élevé": (2, BAD), "moyen": (1, WARN), "faible": (0, GOOD)}


class ExtensionsPage(LazyPage):
    def __init__(self):
        super().__init__()
        self.exts: list[ex.Extension] = []
        lay = QVBoxLayout(self); lay.setContentsMargins(24, 20, 24, 16)
        lay.addWidget(page_header(
            "Extensions des navigateurs",
            "Inventaire de toutes les extensions, tous navigateurs et profils. Le niveau d'accès est estimé "
            "d'après les permissions déclarées : « élevé » ne veut pas dire malveillant (un bloqueur de pub "
            "a besoin de lire toutes les pages), mais une extension que vous ne reconnaissez pas avec un "
            "accès élevé est à retirer. Chrome et Edge interdisant toute modification extérieure, la "
            "désactivation se fait dans le navigateur : le bouton ouvre directement la bonne page."))
        row = QHBoxLayout()
        self.filter = QComboBox(); self.filter.addItems(["Toutes", "Accès élevé", "Hors Web Store", "Désactivées"])
        self.filter.currentIndexChanged.connect(self._fill)
        row.addWidget(QLabel("Afficher :")); row.addWidget(self.filter); row.addStretch()
        b = QPushButton("Actualiser"); b.clicked.connect(self.refresh); row.addWidget(b)
        lay.addLayout(row)
        self.table = make_table(["Navigateur", "Profil", "Extension", "Version", "État", "Source",
                                 "Accès", "Détail de l'accès", "Identifiant"])
        lay.addWidget(self.table, 1)
        self.status = QLabel(); self.status.setObjectName("muted"); self.status.setWordWrap(True)
        lay.addWidget(self.status)
        row = QHBoxLayout(); row.addStretch()
        for text, fn in (("Copier l'identifiant", self._copy), ("Voir sur le store", self._store),
                         ("Gérer dans le navigateur", self._manage)):
            b = QPushButton(text); b.clicked.connect(fn); row.addWidget(b)
        lay.addLayout(row)


    def refresh(self) -> None:
        self.status.setText("Lecture des extensions…")
        run_bg(self, ex.collect, self._done)

    def _done(self, exts) -> None:
        self.exts = exts
        self._fill()
        hi = sum(1 for e in exts if e.risk == "élevé" and e.enabled)
        self.status.setText(f"{len(exts)} extensions, dont {hi} actives avec un accès élevé.")

    def _fill(self) -> None:
        f = self.filter.currentIndex()
        rows = [e for e in self.exts if f == 0 or (f == 1 and e.risk == "élevé")
                or (f == 2 and not e.from_store) or (f == 3 and not e.enabled)]
        t = self.table
        key = lambda e: (e.browser, e.profile, e.id)
        keep = remember_selection(t, key)
        t.setSortingEnabled(False)
        t.setRowCount(len(rows))
        for r, e in enumerate(rows):
            src = "Non empaquetée (dev)" if e.unpacked else ("Store officiel" if e.from_store else "Hors store")
            rk, rc = RISK[e.risk]
            fill_row(t, r, [e.browser_name, e.profile, e.name, e.version,
                            ("Activée", 0, GOOD) if e.enabled else ("Désactivée", 1, MUTED),
                            (src, src, None if e.from_store else WARN),
                            (e.risk, rk, rc), ", ".join(e.risk_reasons), e.id],
                     data=e, color=None if e.enabled else MUTED)
        t.setSortingEnabled(True)
        restore_selection(t, keep, key)
        t.resizeColumnsToContents()

    def _sel(self):
        s = selected_data(self.table)
        if not s:
            QMessageBox.information(self, "Extensions", "Sélectionnez une extension.")
        return s[:1]

    def _copy(self) -> None:
        for e in self._sel():
            QApplication.clipboard().setText(e.id)

    def _store(self) -> None:
        for e in self._sel():
            url = ex.store_url(e)
            if url:
                webbrowser.open(url)
            else:
                QMessageBox.information(self, "Store", "Pas de fiche connue pour cette extension.")

    def _manage(self) -> None:
        for e in self._sel():
            try:
                ex.open_manage_page(e)
            except OSError as err:
                QMessageBox.warning(self, "Navigateur", f"Impossible d'ouvrir {e.browser_name} : {err}")
