"""Onglet Doublons (17)."""
from __future__ import annotations

import os
import threading
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QListWidget,
                               QMessageBox, QPushButton, QSpinBox, QSplitter, QTextBrowser, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from supcleaner import duplicates as dup
from supcleaner.pathdiff import path_diff_html
from supcleaner.core.history import History
from supcleaner.core.models import CleanReport, human_size
from supcleaner.core.sysbin import show_in_explorer
from supcleaner.gui import workers
from supcleaner.gui.common import cancel_button, page_header, size_color

ROLE = Qt.UserRole


class DuplicatesPage(QWidget):
    def __init__(self, history: History):
        super().__init__()
        self.history = history
        self.groups: list[dup.DupGroup] = []
        self.folder_mode = False
        self.cancel = threading.Event()
        lay = QVBoxLayout(self); lay.setContentsMargins(24, 20, 24, 16)
        lay.addWidget(page_header(
            "Doublons",
            "Fichiers au contenu strictement identique (même taille, même empreinte complète). Les fichiers de "
            "0 octet ne sont jamais considérés comme doublons, les fichiers OneDrive en ligne uniquement sont "
            "ignorés et au moins un exemplaire de chaque groupe est toujours gardé. Suppression = Corbeille."))

        top = QHBoxLayout()
        self.roots = QListWidget(); self.roots.setMaximumHeight(110)
        self.roots.addItems(dup.default_roots())
        top.addWidget(self.roots, 1)
        col = QVBoxLayout()
        b = QPushButton("Ajouter un dossier…"); b.clicked.connect(self._add_root); col.addWidget(b)
        b = QPushButton("Retirer"); b.clicked.connect(self._remove_root); col.addWidget(b)
        col.addStretch(); top.addLayout(col)
        lay.addLayout(top)

        opts = QHBoxLayout()
        self.mode = QComboBox(); self.mode.addItems(["Fichiers identiques", "Dossiers entiers identiques"])
        self.mode.setToolTip("Dossiers : même arborescence, mêmes noms et même contenu octet par octet ; "
                             "le nom du dossier copié peut différer (« Photos » / « Photos - Copie »).")
        opts.addWidget(self.mode)
        opts.addWidget(QLabel("Taille minimale :"))
        self.min_kb = QSpinBox(); self.min_kb.setRange(1, 10_000_000); self.min_kb.setValue(100)
        self.min_kb.setSuffix(" Ko"); opts.addWidget(self.min_kb)
        self.skip_dev = QCheckBox("Ignorer système et développement")
        self.skip_dev.setToolTip("Dossiers de Windows, AppData, .git, .venv, node_modules…")
        self.skip_dev.setChecked(True); opts.addWidget(self.skip_dev)
        opts.addStretch()
        self.btn_cancel = cancel_button(); self.btn_cancel.clicked.connect(self.cancel.set)
        self.btn = QPushButton("Analyser"); self.btn.setObjectName("primary"); self.btn.clicked.connect(self.start)
        opts.addWidget(self.btn_cancel); opts.addWidget(self.btn)
        lay.addLayout(opts)

        self.summary = QLabel(); self.summary.setObjectName("muted"); self.summary.setWordWrap(True)
        lay.addWidget(self.summary)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Élément", "Emplacement complet", "Taille", "Modifié le"])
        self.tree.header().setStretchLastSection(False)  # la place en trop va aux emplacements
        self.tree.header().setSectionResizeMode(1, QHeaderView.Stretch)
        self.tree.setTextElideMode(Qt.ElideMiddle)   # chemins longs : début et fin visibles
        self.tree.itemChanged.connect(self._changed)
        self.tree.currentItemChanged.connect(self._show_compare)
        self.compare = QTextBrowser()
        self.compare.setPlaceholderText("Cliquez sur un groupe : ses emplacements complets s'affichent ici, "
                                        "la partie qui diffère en couleur.")
        split = QSplitter(Qt.Vertical)
        split.addWidget(self.tree); split.addWidget(self.compare)
        split.setSizes([420, 120])
        lay.addWidget(split, 1)

        row = QHBoxLayout()
        row.addWidget(QLabel("Sélection automatique, garder :"))
        self.keep = QComboBox()
        self.keep.addItems(["le plus ancien", "le plus récent", "le chemin le plus court", "celui d'un dossier choisi…"])
        row.addWidget(self.keep)
        b = QPushButton("Appliquer"); b.clicked.connect(self._auto); row.addWidget(b)
        b = QPushButton("Tout désélectionner"); b.clicked.connect(lambda: self._set_all(False)); row.addWidget(b)
        row.addStretch()
        lay.addLayout(row)
        row = QHBoxLayout(); row.addStretch()        # deux lignes : la fenêtre tient sur un petit écran
        b = QPushButton("Ouvrir l'emplacement"); b.clicked.connect(self._open); row.addWidget(b)
        self.btn_del = QPushButton("Mettre à la Corbeille (99999, 999.9 Go)"); self.btn_del.setObjectName("danger")
        self.btn_del.setMinimumWidth(self.btn_del.sizeHint().width())   # largeur du texte le plus long, fixe
        self.btn_del.setText("Mettre à la Corbeille")
        self.btn_del.clicked.connect(self._delete); row.addWidget(self.btn_del)
        lay.addLayout(row)

    # ------------------------------------------------------------------
    def _add_root(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Dossier à examiner")
        if d:
            self.roots.addItem(d)

    def _remove_root(self) -> None:
        for it in self.roots.selectedItems():
            self.roots.takeItem(self.roots.row(it))

    def start(self) -> None:
        roots = [self.roots.item(i).text() for i in range(self.roots.count())]
        if not roots:
            QMessageBox.information(self, "Doublons", "Ajoutez au moins un dossier.")
            return
        self.cancel.clear()
        self.btn.setEnabled(False); self.btn_cancel.show(); self.tree.clear()
        self.summary.setText("Recherche en cours…")
        self.folder_mode = self.mode.currentIndex() == 1
        workers.start(self, dup.find_folders if self.folder_mode else dup.find, roots,
                      kwargs={"min_size": self.min_kb.value() * 1024, "skip_dev": self.skip_dev.isChecked(),
                              "cancel": self.cancel},
                      pass_progress=True, on_done=self._done, on_error=self._failed,
                      on_progress=self.summary.setText)

    def _failed(self, msg: str) -> None:
        self.btn.setEnabled(True); self.btn_cancel.hide()
        QMessageBox.critical(self, "Doublons", msg)

    def _done(self, res) -> None:
        self.groups, st = res
        self.btn.setEnabled(True); self.btn_cancel.hide()
        self._fill()
        wasted = sum(g.wasted for g in self.groups)
        parts = [f"{len(self.groups)} groupes de doublons, {human_size(wasted)} récupérables",
                 f"{st.scanned:,} fichiers examinés en {st.duration:.0f} s".replace(",", " "),
                 f"{human_size(st.hashed_bytes)} lus pour comparer"]
        if st.skipped_small:
            parts.append(f"{st.skipped_small:,} fichiers sous la taille minimale".replace(",", " "))
        if st.skipped_empty:
            parts.append(f"{st.skipped_empty} fichiers vides ignorés")
        if st.skipped_cloud:
            parts.append(f"{st.skipped_cloud} fichiers OneDrive en ligne ignorés")
        if st.hardlinks:
            parts.append(f"{st.hardlinks} liens physiques (pas des copies)")
        if st.cancelled:
            parts.insert(0, "Recherche interrompue")
        self.summary.setText(" · ".join(parts))

    def _fill(self) -> None:
        self.tree.blockSignals(True)
        self.tree.clear()
        for g in self.groups:
            if len(g.files) < 2:
                continue
            head = QTreeWidgetItem(self.tree)
            what = "du dossier" if self.folder_mode else "de"
            ref = min(g.files, key=lambda f: (len(f.path), f.path))   # souvent l'original
            head.setText(0, f"{len(g.files)} copies {what} « {os.path.basename(ref.path)} »")
            head.setText(2, f"{human_size(g.size)} × {len(g.files)}")
            head.setText(1, f"{human_size(g.wasted)} récupérables")
            if (color := size_color(g.wasted)) is not None:
                head.setForeground(1, color)
            head.setToolTip(0, f"Empreinte BLAKE2b : {g.digest}")
            head.setData(0, ROLE + 1, [f.path for f in g.files])
            if self.folder_mode:
                head.setText(3, f"{g.nfiles} fichiers par copie")
            f = head.font(0); f.setBold(True); head.setFont(0, f)
            head.setFirstColumnSpanned(False)
            for fr in sorted(g.files, key=lambda x: x.mtime):
                it = QTreeWidgetItem(head)
                it.setText(0, os.path.basename(fr.path))
                it.setText(1, fr.path)
                it.setText(2, human_size(fr.size))
                it.setText(3, f"{datetime.fromtimestamp(fr.mtime):%d/%m/%Y %H:%M}")
                it.setToolTip(1, fr.path)
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(0, Qt.Unchecked)
                it.setData(0, ROLE, fr.path)
            head.setExpanded(len(self.groups) <= 50)
        self.tree.blockSignals(False)
        for c in (0, 2, 3):
            self.tree.resizeColumnToContents(c)
        self._update_selection_label()

    def _show_compare(self, cur, _prev=None) -> None:
        if cur is None:
            return
        head = cur.parent() or cur
        paths = head.data(0, ROLE + 1) or []
        if paths:
            self.compare.setHtml(path_diff_html(paths))

    def _file_items(self):
        for i in range(self.tree.topLevelItemCount()):
            head = self.tree.topLevelItem(i)
            for j in range(head.childCount()):
                yield head, head.child(j)

    def _selected(self) -> set[str]:
        """Copies cochées et visibles : une ligne masquée par la recherche n'est jamais supprimée."""
        return {it.data(0, ROLE) for head, it in self._file_items()
                if it.checkState(0) == Qt.Checked and not it.isHidden() and not head.isHidden()}

    def filter_changed(self) -> None:
        self._update_selection_label()

    def _changed(self, item: QTreeWidgetItem, col: int) -> None:
        """Interdit de cocher tous les exemplaires d'un groupe."""
        head = item.parent()
        if head is None or col != 0:
            return
        if all(head.child(j).checkState(0) == Qt.Checked for j in range(head.childCount())):
            self.tree.blockSignals(True)
            item.setCheckState(0, Qt.Unchecked)
            self.tree.blockSignals(False)
            self.summary.setText("Au moins un exemplaire de chaque groupe doit être gardé.")
            return
        self._update_selection_label()

    def _update_selection_label(self) -> None:
        sel = self._selected()
        size = sum(f.size for g in self.groups for f in g.files if f.path in sel)
        self.btn_del.setText(f"Mettre à la Corbeille ({len(sel)}, {human_size(size)})"
                             if sel else "Mettre à la Corbeille")

    def _set_all(self, on: bool) -> None:
        self.tree.blockSignals(True)
        for _, it in self._file_items():
            it.setCheckState(0, Qt.Checked if on else Qt.Unchecked)
        self.tree.blockSignals(False)
        self._update_selection_label()

    def _auto(self) -> None:
        modes = ["oldest", "newest", "shortest", "dir"]
        mode = modes[self.keep.currentIndex()]
        prefer = ""
        if mode == "dir":
            prefer = QFileDialog.getExistingDirectory(self, "Garder les exemplaires situés dans…")
            if not prefer:
                return
        to_delete = {f.path for g in self.groups if len(g.files) > 1 for f in dup.auto_select(g, mode, prefer)}
        self.tree.blockSignals(True)
        for _, it in self._file_items():
            it.setCheckState(0, Qt.Checked if it.data(0, ROLE) in to_delete else Qt.Unchecked)
        self.tree.blockSignals(False)
        self._update_selection_label()

    def _open(self) -> None:
        it = self.tree.currentItem()
        if it is not None and it.data(0, ROLE):
            show_in_explorer(it.data(0, ROLE))

    def _delete(self) -> None:
        sel = self._selected()
        if not sel:
            return
        size = sum(f.size for g in self.groups for f in g.files if f.path in sel)
        if QMessageBox.question(self, "Doublons", f"Envoyer {len(sel)} fichier(s) à la Corbeille "
                                f"({human_size(size)}) ?\n\nChaque fichier est revérifié avant suppression ; "
                                "la place n'est libérée qu'une fois la Corbeille vidée.") != QMessageBox.Yes:
            return
        try:
            n, freed, errors = (dup.delete_folders if self.folder_mode else dup.delete)(self.groups, sel)
        except ValueError as e:
            QMessageBox.warning(self, "Doublons", str(e))
            return
        rep = CleanReport(simulated=False, files_deleted=n, bytes_freed=freed, errors=errors)
        self.history.add(rep, module="doublons (dossiers)" if self.folder_mode else "doublons")
        self._fill()
        msg = f"{n} doublon(s) envoyé(s) à la Corbeille ({human_size(freed)})."
        if errors:
            msg += f" {len(errors)} ignoré(s) : " + " ; ".join(errors[:2])
        self.summary.setText(msg)
