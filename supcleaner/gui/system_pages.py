"""Pages de la phase 4 : points de restauration, matériel, optimisation et effacement des disques."""
from __future__ import annotations

import subprocess  # nosec B404

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPlainTextEdit,
                               QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from supcleaner.core.models import human_size
from supcleaner.core.sysbin import DFRGUI, RSTRUI
from supcleaner.gui import workers
from supcleaner.gui.common import cancel_button, BAD, GOOD, MUTED, WARN, LazyPage, fill_row, make_table, page_header, selected_data
from supcleaner.system import disks, hardware, restore, wipe

LEVEL = {"ok": GOOD, "warn": WARN, "bad": BAD}


def _open_tool(path: str) -> None:
    # Sécurité (B603) : outil de Windows appelé par chemin complet, sans argument
    subprocess.Popen([path])  # nosec B603




# ------------------------------------------------------------------ Points de restauration
class RestorePage(LazyPage):
    def __init__(self, is_admin: bool):
        super().__init__()
        self.is_admin = is_admin
        self.points: list[restore.RestorePoint] = []
        lay = QVBoxLayout(self); lay.setContentsMargins(24, 20, 24, 16)
        lay.addWidget(page_header(
            "Points de restauration",
            "Un point de restauration est un instantané des fichiers système, des pilotes et du registre. "
            "Il permet de revenir en arrière si une installation ou un réglage pose problème (vos documents "
            "ne sont ni sauvegardés ni modifiés). Bon réflexe : en créer un avant une grosse modification. "
            "Le plus récent est toujours conservé."))
        row = QHBoxLayout()
        self.prot = QLabel(); row.addWidget(self.prot, 1)
        self.btn_enable = QPushButton("Activer la protection"); self.btn_enable.hide()
        self.btn_enable.clicked.connect(self._enable); row.addWidget(self.btn_enable)
        lay.addLayout(row)
        self.table = make_table(["N°", "Date", "Description", "Type"])
        lay.addWidget(self.table, 1)
        self.status = QLabel(); self.status.setObjectName("muted"); self.status.setWordWrap(True)
        lay.addWidget(self.status)
        row = QHBoxLayout()
        b = QPushButton("Actualiser"); b.clicked.connect(self.refresh); row.addWidget(b)
        b = QPushButton("Ouvrir la restauration du système")
        b.setToolTip("Fenêtre de Windows pour revenir à un point de restauration")
        b.clicked.connect(lambda: _open_tool(RSTRUI)); row.addWidget(b)
        row.addStretch()
        self.btn_del = QPushButton("Supprimer la sélection"); self.btn_del.clicked.connect(self._delete)
        self.btn_new = QPushButton("Créer un point de restauration"); self.btn_new.setObjectName("primary")
        self.btn_new.clicked.connect(self._create)
        row.addWidget(self.btn_del); row.addWidget(self.btn_new)
        lay.addLayout(row)
        if not is_admin:
            for btn in (self.btn_del, self.btn_new, self.btn_enable):
                btn.setEnabled(False); btn.setToolTip("Nécessite les droits administrateur")

    def refresh(self) -> None:
        if not self.is_admin:       # Windows ne donne ni l'état ni la liste : ne pas afficher « désactivée »
            self.prot.setText("Protection du système : non lue")
            self.status.setText("Relancez SUpCleaner en administrateur (bouton en bas de la fenêtre) pour lire "
                                "les points de restauration.")
            return
        self.status.setText("Lecture des points de restauration…")
        workers.start(self, lambda: (restore.status(), restore.list_points()),
                      on_done=self._loaded_points, on_error=self._error)

    def _loaded_points(self, res) -> None:
        (protected, letter), self.points = res
        self.prot.setText(f"Protection du système sur {letter}: " + ("activée" if protected else "désactivée"))
        self.prot.setStyleSheet(f"color: {(GOOD if protected else WARN).name()}")
        self.btn_enable.setVisible(not protected)
        self._letter = letter
        t = self.table
        t.setSortingEnabled(False); t.setRowCount(len(self.points))
        newest = max((p.seq for p in self.points), default=None)
        for r, p in enumerate(self.points):
            date = p.created.strftime("%d/%m/%Y %H:%M") if p.created else "?"
            desc = p.description + ("  (le plus récent, conservé)" if p.seq == newest else "")
            fill_row(t, r, [(str(p.seq), p.seq), (date, p.created.timestamp() if p.created else 0), desc, p.kind],
                     data=p.seq)
        t.setSortingEnabled(True); t.sortItems(0, Qt.DescendingOrder)
        t.fit()
        self.status.setText(f"{len(self.points)} point(s) de restauration." if self.points
                            else "Aucun point de restauration.")

    def _error(self, msg: str) -> None:
        self.status.setText(f"Erreur : {msg}")

    def _enable(self) -> None:
        workers.start(self, restore.enable, getattr(self, "_letter", "C"),
                      on_done=lambda _: self.refresh(), on_error=self._error)

    def _create(self) -> None:
        self.btn_new.setEnabled(False)
        self.status.setText("Création du point de restauration (souvent 30 s à 2 min)…")

        def done(p: restore.RestorePoint) -> None:
            self.btn_new.setEnabled(True)
            self.refresh()
            QMessageBox.information(self, "Point de restauration", f"Point n° {p.seq} créé.")

        def fail(msg: str) -> None:
            self.btn_new.setEnabled(True)
            self._error(msg)
        workers.start(self, restore.create, "Créé par SUpCleaner", on_done=done, on_error=fail)

    def _delete(self) -> None:
        seqs = [s for s in selected_data(self.table) if s is not None]
        newest = max((p.seq for p in self.points), default=None)
        seqs = [s for s in seqs if s != newest]
        if not seqs:
            self.status.setText("Sélectionnez un ou plusieurs points (le plus récent ne peut pas être supprimé).")
            return
        if QMessageBox.question(self, "Supprimer", f"Supprimer {len(seqs)} point(s) de restauration ? "
                                "Il ne sera plus possible d'y revenir.") != QMessageBox.Yes:
            return
        def done(d: list[int]) -> None:
            self.refresh()
            self.status.setText(f"{len(d)} point(s) supprimé(s).")
        workers.start(self, restore.delete, seqs, self.points, on_done=done, on_error=self._error)


# ------------------------------------------------------------------ Matériel
class HardwarePage(LazyPage):
    def __init__(self):
        super().__init__()
        self.rows: list[hardware.Row] = []
        lay = QVBoxLayout(self); lay.setContentsMargins(24, 20, 24, 16)
        lay.addWidget(page_header(
            "Matériel",
            "Inventaire lu dans Windows (WMI) et état des disques d'après leurs compteurs SMART "
            "(l'autodiagnostic intégré au disque). En vert : bon ; en orange : à surveiller ; en rouge : "
            "à traiter. Cliquez sur une ligne : le cadre du bas rappelle à quoi sert l'élément."))
        self.tree = QTreeWidget(); self.tree.setHeaderLabels(["Élément", "Valeur"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.tree.header().setStretchLastSection(True)
        self.tree.currentItemChanged.connect(self._explain)
        lay.addWidget(self.tree, 1)
        # Panneau d'explication : à quoi sert l'élément sélectionné (et conseil s'il y en a un)
        self.detail = QLabel("Cliquez sur une ligne pour savoir à quoi sert l'élément.")
        self.detail.setWordWrap(True); self.detail.setMinimumHeight(54)
        self.detail.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.detail.setStyleSheet("padding: 8px; border: 1px solid #3a3f4a; border-radius: 6px;")
        lay.addWidget(self.detail)
        self.status = QLabel(); self.status.setObjectName("muted"); self.status.setWordWrap(True)
        lay.addWidget(self.status)
        row = QHBoxLayout(); row.addStretch()
        b = QPushButton("Copier en texte"); b.clicked.connect(self._copy); row.addWidget(b)
        b = QPushButton("Actualiser"); b.clicked.connect(self.refresh); row.addWidget(b)
        lay.addLayout(row)

    def refresh(self) -> None:
        self.status.setText("Lecture du matériel (quelques secondes)…")
        workers.start(self, hardware.collect, on_done=self._fill,
                      on_error=lambda m: self.status.setText(f"Erreur : {m}"))

    def _fill(self, rows: list[hardware.Row]) -> None:
        self.rows = rows
        self.tree.clear()
        sections: dict[str, QTreeWidgetItem] = {}
        for r in rows:
            sec = sections.get(r.section)
            if sec is None:
                sec = sections[r.section] = QTreeWidgetItem(self.tree, [r.section])
                f = sec.font(0); f.setBold(True); sec.setFont(0, f)
            it = QTreeWidgetItem(sec, [r.label, r.value])
            it.setData(0, Qt.UserRole, r)
            if r.level:
                it.setForeground(1, LEVEL[r.level])
            expl = r.about + (f"\n⚠ {r.hint}" if r.hint else "")
            for c in (0, 1):
                it.setToolTip(c, expl)
        self.tree.expandAll()
        n = sum(1 for r in rows if r.level in ("warn", "bad"))
        self.status.setText("Tout est au vert." if n == 0 else f"{n} point(s) à surveiller (en couleur).")

    def _explain(self, item: QTreeWidgetItem | None, _prev=None) -> None:
        r = item.data(0, Qt.UserRole) if item is not None else None
        if not isinstance(r, hardware.Row):
            return
        import html
        text = f"<b>{html.escape(r.label)}</b> : {html.escape(r.about)}"
        if r.hint:
            color = LEVEL.get(r.level or "", WARN).name()
            text += f"<br><span style='color:{color}'>⚠ {html.escape(r.hint)}</span>"
        self.detail.setText(text)

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(
            "\n".join(f"{r.section} | {r.label} : {r.value}" for r in self.rows))
        self.status.setText("Copié dans le presse-papiers.")


# ------------------------------------------------------------------ Volumes (base commune)
class _VolumesPage(LazyPage):
    searchable = False      # quelques lecteurs au plus : pas de champ de recherche
    columns = ["Lecteur", "Nom", "Type", "Système de fichiers", "Taille", "Libre"]

    def _build_table(self, lay: QVBoxLayout, extra: list[str]) -> None:
        self.vols: list[disks.Volume] = []
        self.table = make_table(self.columns + extra)
        self.table.setSelectionMode(self.table.SelectionMode.SingleSelection)
        lay.addWidget(self.table, 1)

    def _vol_cells(self, v: disks.Volume) -> list:
        return [(f"{v.letter}:" + (" (Windows)" if v.system else ""), v.letter), v.label or "", v.kind, v.fs,
                (human_size(v.size), v.size), (human_size(v.free), v.free)]

    def _after_fill(self) -> None:
        """Tri par lettre et sélection du disque de Windows par défaut."""
        t = self.table
        t.setSortingEnabled(True); t.sortItems(0, Qt.AscendingOrder); t.fit()
        for r in range(t.rowCount()):
            it = t.item(r, 0)
            if it is not None and it.data(Qt.UserRole).system:
                t.selectRow(r)
                return
        if t.rowCount():
            t.selectRow(0)

    def selected_volume(self) -> disks.Volume | None:
        sel = selected_data(self.table)
        return sel[0] if sel else None

    def _start_busy(self, on: bool) -> None:
        self.btn_cancel.setVisible(on)
        self.btn_go.setEnabled(not on)


# ------------------------------------------------------------------ Optimisation des disques
class OptimizePage(_VolumesPage):
    def __init__(self, is_admin: bool):
        super().__init__()
        lay = QVBoxLayout(self); lay.setContentsMargins(24, 20, 24, 16)
        lay.addWidget(page_header(
            "Optimisation des disques",
            "Disque dur (HDD) : les fichiers peuvent être éparpillés en morceaux sur le plateau ; la "
            "défragmentation les regroupe pour que la tête de lecture saute moins. SSD : sans pièce "
            "mobile, la défragmentation n'apporte rien et l'use ; il a besoin de TRIM, qui lui signale "
            "les blocs libérés pour qu'il les efface à l'avance et garde des écritures rapides. "
            "L'outil officiel de Windows (Optimize-Volume) choisit seul la bonne opération."))
        self.info = QLabel(); self.info.setWordWrap(True); lay.addWidget(self.info)
        self._build_table(lay, ["Opération"])
        self.table.itemSelectionChanged.connect(self._update_go)
        self.reason = QLabel(); self.reason.setObjectName("muted"); self.reason.setWordWrap(True)
        self.reason.hide(); lay.addWidget(self.reason)
        self.log = QPlainTextEdit(); self.log.setReadOnly(True); self.log.setMaximumHeight(140)
        lay.addWidget(self.log)
        row = QHBoxLayout()
        b = QPushButton("Actualiser"); b.clicked.connect(self.refresh); row.addWidget(b)
        b = QPushButton("Ouvrir « Optimiser les lecteurs »"); b.clicked.connect(lambda: _open_tool(DFRGUI))
        row.addWidget(b); row.addStretch()
        self.btn_cancel = cancel_button()
        self.btn_cancel.clicked.connect(self.cancel.set); row.addWidget(self.btn_cancel)
        self.btn_go = QPushButton("Optimiser le lecteur sélectionné"); self.btn_go.setObjectName("primary")
        self.btn_go.clicked.connect(self._optimize); row.addWidget(self.btn_go)
        lay.addLayout(row)
        if not is_admin:
            self.btn_go.setEnabled(False); self.btn_go.setToolTip("Nécessite les droits administrateur")
        self.is_admin = is_admin
        self.busy = False

    def _start_busy(self, on: bool) -> None:
        self.busy = on
        super()._start_busy(on)
        self._update_go()

    def _update_go(self) -> None:
        """Bouton actif seulement si Windows sait optimiser le lecteur choisi ; sinon, la raison est affichée."""
        v = self.selected_volume()
        reason = disks.unsupported_reason(v) if v else ""
        self.reason.setText(reason); self.reason.setVisible(bool(reason))
        self.btn_go.setEnabled(self.is_admin and not self.busy and v is not None and not reason)

    def refresh(self) -> None:
        self.info.setText("Lecture des lecteurs…")
        workers.start(self, lambda: (disks.volumes(), disks.trim_enabled(), disks.schedule()),
                      on_done=self._fill, on_error=lambda m: self.info.setText(f"Erreur : {m}"))

    def _fill(self, res) -> None:
        self.vols, trim, sched = res
        t = self.table; t.setSortingEnabled(False); t.setRowCount(len(self.vols))
        for r, v in enumerate(self.vols):
            fill_row(t, r, self._vol_cells(v) + [disks.action_for(v)], data=v)
        self._after_fill()
        parts = []
        if trim is True:
            parts.append("✅ TRIM est actif dans Windows.")
        elif trim is False:
            parts.append("⚠ TRIM est désactivé : les SSD ralentissent avec le temps. Pour le réactiver : "
                         "fsutil behavior set DisableDeleteNotify 0 (en administrateur).")
        else:
            parts.append("État de TRIM inconnu (lancez SUpCleaner en administrateur).")
        if sched is not None:
            last = sched.last.strftime("%d/%m/%Y") if sched.last else "jamais"
            parts.append(("✅ Optimisation automatique de Windows activée" if sched.enabled
                          else "⚠ Optimisation automatique de Windows désactivée")
                         + f" (dernière exécution : {last}).")
        self.info.setText(" ".join(parts))

    def _optimize(self) -> None:
        v = self.selected_volume()
        if v is None:
            return
        self.cancel.clear(); self.log.clear(); self._start_busy(True)
        self.log.appendPlainText(f"Optimisation de {v.letter}: ({disks.action_for(v)})…")

        def run(progress):
            return disks.optimize(v.letter, progress, self.cancel)

        def done(code: int) -> None:
            self._start_busy(False)
            self.log.appendPlainText("Annulé." if code == -1 else "Terminé." if code == 0
                                     else "Rien n'a été modifié : Windows ne prend pas en charge "
                                          "l'optimisation de ce lecteur." if code == disks.NOT_SUPPORTED
                                     else f"Terminé avec le code {code}.")
            self.refresh()

        def fail(m: str) -> None:
            self._start_busy(False)
            self.log.appendPlainText(f"Erreur : {m}")
        workers.start(self, run, pass_progress=True, on_progress=self._log_text, on_done=done, on_error=fail)

    def _log_text(self, text: str) -> None:
        text = text.strip()
        if text:
            self.log.appendPlainText(text)


# ------------------------------------------------------------------ Effacement de l'espace libre
class WipePage(_VolumesPage):
    def __init__(self, is_admin: bool):
        super().__init__()
        lay = QVBoxLayout(self); lay.setContentsMargins(24, 20, 24, 16)
        lay.addWidget(page_header(
            "Effacement de l'espace libre",
            "Supprimer un fichier libère sa place sans effacer son contenu : un logiciel de récupération "
            "peut le retrouver. L'effacement de l'espace libre (outil officiel « cipher /w ») écrit trois "
            "passes (nombre fixé par Windows) dans toute la place libre, ce qui rend irrécupérables les fichiers déjà supprimés. "
            "Vos fichiers existants ne sont pas touchés. Utile avant de donner ou vendre un disque dur. "
            "Sur un SSD, c'est déconseillé : TRIM s'en charge déjà et l'effacement use le disque."))
        self._build_table(lay, ["Remarque"])
        self.status = QLabel(); self.status.setObjectName("muted"); self.status.setWordWrap(True)
        lay.addWidget(self.status)
        row = QHBoxLayout()
        b = QPushButton("Actualiser"); b.clicked.connect(self.refresh); row.addWidget(b)
        row.addStretch()
        self.btn_cancel = cancel_button()
        self.btn_cancel.clicked.connect(self.cancel.set); row.addWidget(self.btn_cancel)
        self.btn_go = QPushButton("Effacer l'espace libre du lecteur sélectionné"); self.btn_go.setObjectName("danger")
        self.btn_go.clicked.connect(self._wipe); row.addWidget(self.btn_go)
        lay.addLayout(row)
        if not is_admin:
            self.btn_go.setEnabled(False); self.btn_go.setToolTip("Nécessite les droits administrateur")

    _next_msg = ""

    def refresh(self) -> None:
        self.status.setText("Lecture des lecteurs…")
        workers.start(self, disks.volumes, on_done=self._fill,
                      on_error=lambda m: self.status.setText(f"Erreur : {m}"))

    def _fill(self, vols: list[disks.Volume]) -> None:
        self.vols = vols
        t = self.table; t.setSortingEnabled(False); t.setRowCount(len(vols))
        for r, v in enumerate(vols):
            note = "Déconseillé (SSD)" if v.media == "SSD" else ("Type inconnu" if not v.media else "")
            fill_row(t, r, self._vol_cells(v) + [note], data=v, color=MUTED if v.media == "SSD" else None)
        self._after_fill()
        sel = self.selected_volume()
        if sel is not None and sel.media == "SSD":   # par défaut, pas le SSD : effacement déconseillé
            others = [r for r in range(t.rowCount()) if t.item(r, 0).data(Qt.UserRole).media != "SSD"]
            if others:
                t.selectRow(others[0])
            else:
                t.clearSelection()
        self.status.setText(self._next_msg or f"{len(vols)} lecteur(s).")
        self._next_msg = ""

    def _wipe(self) -> None:
        v = self.selected_volume()
        if v is None:
            self.status.setText("Sélectionnez un lecteur.")
            return
        warn = wipe.warning_for(v)
        msg = (f"Effacer l'espace libre de {v.letter}: ({human_size(v.free)} libres) ?\n\n"
               "Trois passes d'écriture sur toute la place libre : comptez plusieurs minutes sur un SSD, "
               "plusieurs heures sur un grand disque dur. Le disque sera presque plein pendant l'opération ; "
               "évitez de l'utiliser en même temps. Vos fichiers existants ne sont pas touchés.")
        if warn:
            msg += "\n\n⚠ " + warn
        box = QMessageBox(QMessageBox.Warning, "Effacement de l'espace libre", msg, parent=self)
        go = box.addButton("Effacer quand même" if warn else "Effacer", QMessageBox.DestructiveRole)
        box.addButton("Annuler", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is not go:
            return
        self.cancel.clear(); self._start_busy(True)

        def run(progress):
            return wipe.wipe_free_space(v, progress, self.cancel)

        def done(code: int) -> None:
            self._start_busy(False)
            self._next_msg = ("Annulé ; le fichier de remplissage temporaire a été supprimé." if code == -1
                              else f"Effacement de {v.letter}: terminé." if code == 0
                              else f"cipher a renvoyé le code {code}.")
            self.refresh()

        def fail(m: str) -> None:
            self._start_busy(False)
            self.status.setText(f"Erreur : {m}")
        workers.start(self, run, pass_progress=True, on_progress=self.status.setText, on_done=done, on_error=fail)
