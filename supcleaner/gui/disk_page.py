"""Onglet Analyse du disque (16)."""
from __future__ import annotations

import os
import threading
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
                               QPushButton, QSizePolicy, QSplitter, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from supcleaner import diskmap
from supcleaner.core import fs
from supcleaner.core.history import History
from supcleaner.core.models import CleanReport, human_size
from supcleaner.core.sysbin import show_in_explorer
from supcleaner.gui import workers
from supcleaner.gui.common import cancel_button, fill_row, make_table, page_header, selected_data, size_color
from supcleaner.gui.treemap import TreemapWidget

ROLE = Qt.UserRole
MAX_CHILDREN = 300


class SizeItem(QTreeWidgetItem):
    """Ligne de l'arbre triée par taille réelle."""

    def __lt__(self, other):
        col = self.treeWidget().sortColumn() if self.treeWidget() else 1
        if col in (1, 2, 3):
            a, b = self.data(1, ROLE + 1) or 0, other.data(1, ROLE + 1) or 0
            return a < b
        return self.text(col).lower() < other.text(col).lower()


class DiskPage(QWidget):
    def __init__(self, history: History):
        super().__init__()
        self.history = history
        self.rep: diskmap.DiskReport | None = None
        self.cancel = threading.Event()
        lay = QVBoxLayout(self); lay.setContentsMargins(24, 20, 24, 16)
        lay.addWidget(page_header(
            "Analyse du disque",
            "Ce qui occupe la place, par dossier et par type. Les jonctions ne sont pas suivies, les liens "
            "physiques de Windows ne sont comptés qu'une fois et les fichiers OneDrive « en ligne uniquement » "
            "sont mis à part (ils n'occupent pas le disque). Lancer en administrateur pour voir les dossiers système."))
        row = QHBoxLayout()
        self.where = QComboBox()
        home = os.environ.get("USERPROFILE", str(Path.home()))
        drive = os.environ.get("SystemDrive", "C:") + os.sep
        self.where.addItem(f"Disque système ({drive})", drive)
        self.where.addItem(f"Mon dossier utilisateur ({home})", home)
        self.where.addItem("Choisir un dossier…", "")
        self.where.activated.connect(self._where_changed)
        row.addWidget(QLabel("Analyser :")); row.addWidget(self.where, 1)
        self.btn = QPushButton("Analyser"); self.btn.setObjectName("primary"); self.btn.clicked.connect(self.start)
        self.btn_cancel = cancel_button(); self.btn_cancel.clicked.connect(self.cancel.set)
        row.addWidget(self.btn_cancel); row.addWidget(self.btn)
        lay.addLayout(row)
        self.summary = QLabel("Choisissez un emplacement puis lancez l'analyse."); self.summary.setObjectName("muted")
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)

        split = QSplitter(Qt.Horizontal)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Dossier", "Taille", "Part", "Fichiers"])
        self.tree.setSortingEnabled(True)
        self.tree.sortByColumn(1, Qt.DescendingOrder)
        h = self.tree.header()
        h.setStretchLastSection(False)                   # la place en trop va aux noms des dossiers
        h.setSectionResizeMode(QHeaderView.ResizeToContents)
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.itemExpanded.connect(self._expand)
        self.tree.itemDoubleClicked.connect(lambda it, _c: self._open_path(it.data(0, ROLE)))
        split.addWidget(self.tree)
        right = QTabWidget()
        carte = QWidget(); cl = QVBoxLayout(carte); cl.setContentsMargins(0, 4, 0, 0)
        crow = QHBoxLayout()
        self.btn_up = QPushButton("↑ Remonter"); self.btn_up.setEnabled(False)
        self.crumb = QLabel(); self.crumb.setObjectName("muted")
        self.crumb.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)     # un long chemin n'élargit pas la page
        crow.addWidget(self.btn_up); crow.addWidget(self.crumb, 1)
        cl.addLayout(crow)
        self.map = TreemapWidget()
        self.map.setToolTip("Clic : entrer dans le dossier · clic droit : remonter · double-clic : ouvrir")
        cl.addWidget(self.map, 1)
        hint = QLabel("Surface proportionnelle à la taille. Clic : entrer · clic droit : remonter · "
                      "double-clic : ouvrir dans l'Explorateur.")
        hint.setObjectName("muted"); cl.addWidget(hint)
        self.btn_up.clicked.connect(self.map.go_up)
        self.map.node_changed.connect(self._map_changed)
        self.map.open_requested.connect(lambda p: show_in_explorer(p, select=False) if os.path.isdir(p)
                                        else show_in_explorer(p))
        self.tree.currentItemChanged.connect(self._tree_to_map)
        right.addTab(carte, "Carte")
        self.t_cat = make_table(["Type", "Taille", "Part", "Fichiers"])
        self.t_big = make_table(["Taille", "Fichier", "Dossier", "Modifié le"])
        right.addTab(self.t_cat, "Par type")
        big = QWidget(); bl = QVBoxLayout(big); bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(self.t_big, 1)
        brow = QHBoxLayout(); brow.addStretch()
        b = QPushButton("Ouvrir l'emplacement"); b.clicked.connect(self._open_big); brow.addWidget(b)
        b = QPushButton("Envoyer à la Corbeille"); b.setObjectName("danger"); b.clicked.connect(self._delete_big)
        brow.addWidget(b)
        bl.addLayout(brow)
        right.addTab(big, "Plus gros fichiers")
        split.addWidget(right)
        split.setSizes([430, 620])
        lay.addWidget(split, 1)

    # ------------------------------------------------------------------
    def _where_changed(self, idx: int) -> None:
        if self.where.itemData(idx) == "":
            d = QFileDialog.getExistingDirectory(self, "Dossier à analyser")
            if d:
                self.where.insertItem(idx, d, d)
                self.where.setCurrentIndex(idx)
            else:
                self.where.setCurrentIndex(0)

    def start(self) -> None:
        root = self.where.currentData()
        if not root or not os.path.isdir(root):
            return
        self.cancel.clear()
        self.btn.setEnabled(False); self.btn_cancel.show()
        self.summary.setText("Analyse en cours…")
        workers.start(self, diskmap.analyze, root, kwargs={"cancel": self.cancel}, pass_progress=True,
                      on_done=self._done, on_error=self._failed, on_progress=self.summary.setText)

    def _failed(self, msg: str) -> None:
        self.btn.setEnabled(True); self.btn_cancel.hide()
        QMessageBox.critical(self, "Analyse du disque", msg)

    def _done(self, rep: diskmap.DiskReport) -> None:
        self.rep = rep
        self.btn.setEnabled(True); self.btn_cancel.hide()
        self._fill_tree(); self._fill_cats(); self._fill_big()
        parts = [f"{human_size(rep.total)} dans {rep.files:,} fichiers et {rep.dirs:,} dossiers".replace(",", " "),
                 f"{rep.duration:.0f} s"]
        if rep.cloud_files:
            parts.append(f"{rep.cloud_files} fichiers OneDrive en ligne uniquement ({human_size(rep.cloud_size)}, "
                         "hors disque)")
        if rep.hardlinks_merged:
            parts.append(f"{rep.hardlinks_merged:,} liens physiques comptés une seule fois".replace(",", " "))
        if rep.errors:
            parts.append(f"{rep.errors} éléments inaccessibles")
        if rep.cancelled:
            parts.insert(0, "Analyse interrompue")
        self.summary.setText(" · ".join(parts))

    # ------------------------------------------------------------------ arbre
    def _make_item(self, parent, node: diskmap.Node, total: int) -> QTreeWidgetItem:
        it = SizeItem(parent)
        it.setText(0, node.name)
        it.setText(1, human_size(node.size))
        it.setText(2, f"{100 * node.size / total:.1f} %" if total else "")
        it.setText(3, f"{node.files:,}".replace(",", " "))
        it.setData(0, ROLE, node.path)
        it.setData(1, ROLE + 1, node.size)
        it.setData(0, ROLE + 1, node)
        it.setToolTip(0, node.path)
        if node.children:
            it.setChildIndicatorPolicy(QTreeWidgetItem.ShowIndicator)
        return it

    def _fill_tree(self) -> None:
        self.tree.clear()
        rep = self.rep
        top = self._make_item(self.tree, rep.root, rep.total)
        top.setText(0, rep.root.path)
        top.setExpanded(True)
        self.map.set_root(rep.root)

    def _expand(self, item: QTreeWidgetItem) -> None:
        if item.childCount():
            return
        node: diskmap.Node = item.data(0, ROLE + 1)
        total = self.rep.total if self.rep else 0
        kids = node.sorted_children()
        for c in kids[:MAX_CHILDREN]:
            self._make_item(item, c, total)
        rest = sum(c.size for c in kids[MAX_CHILDREN:])
        if node.own_files:
            f = SizeItem(item)
            f.setText(0, f"(fichiers de ce dossier : {node.own_files})")
            f.setText(1, human_size(node.own_size)); f.setData(1, ROLE + 1, node.own_size)
            f.setData(0, ROLE, node.path)
            f.setText(2, f"{100 * node.own_size / total:.1f} %" if total else "")
        if rest:
            o = SizeItem(item)
            o.setText(0, f"({len(kids) - MAX_CHILDREN} autres dossiers)")
            o.setText(1, human_size(rest)); o.setData(1, ROLE + 1, rest)

    def _map_changed(self, node: diskmap.Node) -> None:
        self.btn_up.setEnabled(bool(self.map.path_stack))
        pct = f" ({100 * node.size / self.rep.total:.1f} % du total)" if self.rep and self.rep.total else ""
        self.crumb.setText(f"{node.path} : {human_size(node.size)}{pct}")
        self.crumb.setToolTip(node.path)

    def _tree_to_map(self, cur, _prev) -> None:
        if cur is None or not isinstance(cur.data(0, ROLE + 1), diskmap.Node):
            return
        chain = []
        it = cur
        while it is not None:
            n = it.data(0, ROLE + 1)
            if isinstance(n, diskmap.Node):
                chain.append(n)
            it = it.parent()
        self.map.show_path(list(reversed(chain)))

    def _open_path(self, path) -> None:
        if path and os.path.isdir(path):
            show_in_explorer(path, select=False)

    # ------------------------------------------------------------------ tableaux
    def _fill_cats(self) -> None:
        rep, t = self.rep, self.t_cat
        rows = sorted(rep.categories.items(), key=lambda kv: -kv[1][0])
        t.setSortingEnabled(False)
        t.setRowCount(len(rows))
        for r, (cat, (size, n)) in enumerate(rows):
            fill_row(t, r, [cat, (human_size(size), size),
                            (f"{100 * size / rep.total:.1f} %" if rep.total else "", size), (str(n), n)])
        t.setSortingEnabled(True)
        t.fit()

    def _fill_big(self) -> None:
        t = self.t_big
        t.setSortingEnabled(False)
        t.setRowCount(len(self.rep.biggest))
        for r, b in enumerate(self.rep.biggest):
            date = datetime.fromtimestamp(b.mtime)
            fill_row(t, r, [(human_size(b.size), b.size, size_color(b.size)), os.path.basename(b.path), os.path.dirname(b.path),
                            (f"{date:%d/%m/%Y}", b.mtime)], data=b)
        t.setSortingEnabled(True)
        t.fit()

    def _open_big(self) -> None:
        for b in selected_data(self.t_big)[:1]:
            show_in_explorer(b.path)

    def _delete_big(self) -> None:
        sel = selected_data(self.t_big)
        if not sel:
            return
        total = sum(b.size for b in sel)
        names = "\n".join(f"• {os.path.basename(b.path)} ({human_size(b.size)})" for b in sel[:10])
        if QMessageBox.question(self, "Corbeille", f"Envoyer à la Corbeille ({human_size(total)}) ?\n\n{names}\n\n"
                                "La place n'est libérée qu'une fois la Corbeille vidée.") != QMessageBox.Yes:
            return
        if self.rep is None:  # pas encore d'analyse
            return
        rep = CleanReport(simulated=False)
        for b in sel:
            try:
                fs.send_to_recycle_bin(Path(b.path))
                diskmap.remove_file(self.rep, b.path, b.size)
                rep.files_deleted += 1
                rep.bytes_freed += b.size
                rep.per_rule[os.path.basename(b.path)] = b.size
            except OSError as e:
                rep.errors.append(f"{b.path} : {e}")
        self.history.add(rep, module="analyse du disque")
        self._fill_big(); self._fill_cats(); self._fill_tree()
        msg = f"{rep.files_deleted} fichier(s) envoyé(s) à la Corbeille ({human_size(rep.bytes_freed)})."
        if rep.errors:
            msg += f" {len(rep.errors)} échec(s)."
        self.summary.setText(msg)
