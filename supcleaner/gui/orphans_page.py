"""Page « Restes de logiciels » : tous les restes trouvés d'un coup, sans connaître le nom du logiciel."""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout

from supcleaner import orphans as orp
from supcleaner.core.history import History
from supcleaner.core.models import CleanReport, human_size
from supcleaner.core.sysbin import show_in_explorer
from supcleaner.gui import workers
from supcleaner.gui.common import BAD, GOOD, WARN, LazyPage, fill_row, make_table, page_header, selected_data

LEVEL = {"élevée": (0, GOOD), "moyenne": (1, WARN), "faible": (2, BAD)}


class OrphansPage(LazyPage):
    def __init__(self, history: History):
        super().__init__()
        self.history = history
        self.found: list[orp.Orphan] = []
        lay = QVBoxLayout(self); lay.setContentsMargins(24, 20, 24, 16)
        lay.addWidget(page_header(
            "Restes de logiciels",
            "Recherche, sans avoir à connaître leur nom, les dossiers laissés par des logiciels désinstallés "
            "(Program Files, ProgramData, AppData) et les raccourcis qui pointent vers un fichier disparu. "
            "Un dossier n'est proposé que si aucun programme installé ne le revendique et que rien ne "
            "l'utilise (processus, service, démarrage, PATH). Les dossiers de Windows et des fabricants de "
            "matériel ne sont jamais proposés. Confiance élevée : très probablement un vrai reste ; faible : "
            "sert peut-être encore (récent, ou modules audio). Suppression = Corbeille : gardez-la pleine quelques "
            "jours, le temps de vérifier que vos logiciels s'ouvrent."))
        self.table = make_table(["Confiance", "Type", "Nom", "Emplacement", "Taille", "Fichiers", "Modifié le",
                                 "Raison"], stretch_col=7)
        self.table.itemDoubleClicked.connect(lambda *_: self._open())
        lay.addWidget(self.table, 1)
        self.status = QLabel(); self.status.setObjectName("muted")
        self.status.setWordWrap(True); lay.addWidget(self.status)
        row = QHBoxLayout()
        self.btn_scan = QPushButton("Actualiser")
        self.btn_scan.clicked.connect(self.refresh); row.addWidget(self.btn_scan)
        b = QPushButton("Ouvrir l'emplacement"); b.clicked.connect(self._open); row.addWidget(b)
        row.addStretch()
        b = QPushButton("Sélectionner la confiance élevée"); b.clicked.connect(self._select_high); row.addWidget(b)
        self.btn_del = QPushButton("Envoyer la sélection à la Corbeille"); self.btn_del.setObjectName("danger")
        self.btn_del.clicked.connect(self._delete); row.addWidget(self.btn_del)
        lay.addLayout(row)

    def refresh(self) -> None:
        self.btn_scan.setEnabled(False)
        self.status.setText("Recherche en cours : programmes installés, processus, services, puis dossiers (une à deux minutes)…")

        def done(found):
            self.btn_scan.setEnabled(True)
            self._fill(found)

        def fail(msg):
            self.btn_scan.setEnabled(True)
            self.status.setText(f"Erreur : {msg}")
        workers.start(self, orp.scan, on_done=done, on_error=fail)

    def _fill(self, found: list[orp.Orphan]) -> None:
        self.found = found
        t = self.table
        t.setSortingEnabled(False); t.setRowCount(len(found))
        for r, o in enumerate(found):
            rank, color = LEVEL.get(o.confidence, (3, None))
            mod = datetime.fromtimestamp(o.modified).strftime("%d/%m/%Y") if o.modified else ""
            fill_row(t, r, [(o.confidence, rank, color), o.kind, o.name, o.base,
                            (human_size(o.size) if o.kind == "Dossier" else "", o.size),
                            (str(o.files) if o.kind == "Dossier" else "", o.files), (mod, o.modified), o.reason],
                     data=o.path)
            t.item(r, 2).setToolTip(o.path)
        t.setSortingEnabled(True); t.sortItems(0, Qt.AscendingOrder); t.resizeColumnsToContents()
        total = sum(o.size for o in found)
        hi = [o for o in found if o.confidence == "élevée"]
        self.status.setText(f"{len(found)} reste(s) possible(s), {human_size(total)} ; dont {len(hi)} en confiance "
                            f"élevée ({human_size(sum(o.size for o in hi))}). Double-clic : ouvrir l'emplacement."
                            if found else "Aucun reste trouvé.")

    def _selected(self) -> list[orp.Orphan]:
        paths = set(selected_data(self.table))
        return [o for o in self.found if o.path in paths]

    def _select_high(self) -> None:
        from PySide6.QtCore import QItemSelectionModel
        t = self.table
        t.clearSelection()
        sm = t.selectionModel()
        for r in range(t.rowCount()):
            if t.item(r, 0).text() == "élevée" and not t.isRowHidden(r):
                sm.select(t.model().index(r, 0), QItemSelectionModel.Select | QItemSelectionModel.Rows)

    def _open(self) -> None:
        sel = self._selected()
        if sel:
            show_in_explorer(sel[0].path, select=True)

    def _delete(self) -> None:
        sel = self._selected()
        if not sel:
            self.status.setText("Sélectionnez un ou plusieurs restes.")
            return
        risky = [o.name for o in sel if o.confidence != "élevée"]
        msg = (f"Envoyer {len(sel)} élément(s) à la Corbeille ({human_size(sum(o.size for o in sel))}) ?\n\n"
               + "\n".join(f"• {o.name} ({o.base})" for o in sel[:15]) + ("\n…" if len(sel) > 15 else ""))
        if risky:
            msg += ("\n\n⚠ Confiance moyenne ou faible : " + ", ".join(risky[:8])
                    + ". Vérifiez avec « Ouvrir l'emplacement » si vous avez un doute ; la Corbeille permet "
                      "de revenir en arrière.")
        if QMessageBox.question(self, "Restes de logiciels", msg) != QMessageBox.Yes:
            return
        rep = CleanReport(simulated=False)
        removed: set[str] = set()
        for o in sel:
            try:
                rep.bytes_freed += orp.remove(o)
                rep.items_deleted += 1
                removed.add(o.path)
                key = f"Restes › {o.kind}"
                rep.per_rule[key] = rep.per_rule.get(key, 0) + o.size
            except Exception as e:
                rep.errors.append(f"{o.name} : {e}")
        self.history.add(rep, module="restes")
        self._fill([o for o in self.found if o.path not in removed])
        self.status.setText(f"{rep.items_deleted} élément(s) envoyé(s) à la Corbeille, {human_size(rep.bytes_freed)}."
                            + (f" Échecs : {'; '.join(rep.errors[:3])}" if rep.errors else ""))
