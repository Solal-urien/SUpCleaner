"""Onglet Nettoyage : (1) (2) (3) (29)."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QApplication, QCheckBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
                               QMessageBox,
                               QPushButton, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from supcleaner.cleaning import engine
from supcleaner.cleaning.base import Context, Rule
from supcleaner.core.config import Settings
from supcleaner.core.history import History
from supcleaner.core import report as report_mod
from supcleaner.core import textsearch
from supcleaner.core.models import CleanReport, ScanEntry, human_size
from supcleaner.gui import workers
from supcleaner.gui.common import cancel_button

ROLE_RULE = Qt.UserRole


STEPS_HINT = ("1. Cochez les éléments, 2. cliquez sur « Analyser » pour voir ce qui serait supprimé, "
              "3. cliquez sur « Nettoyer » (disponible après l'analyse).")

class CleanerPage(QWidget):
    cleaned = Signal()  # pour rafraîchir l'historique

    def __init__(self, settings: Settings, history: History, is_admin: bool):
        super().__init__()
        self.settings, self.history, self.is_admin = settings, history, is_admin
        self.entries: dict[str, ScanEntry] = {}
        self.last_scan: list[ScanEntry] = []
        self.last_clean: CleanReport | None = None
        self.ctx: Context | None = None
        self.query = ""                 # recherche commune (champ en haut à droite de la fenêtre)
        self._load_rules()
        self._build()
        self._populate()

    def _load_rules(self) -> None:
        self.rules: list[Rule] = engine.all_rules(include_winapp2=self.settings.winapp2_enabled)
        self.rule_by_id = {r.id: r for r in self.rules}

    def reload_rules(self) -> None:
        """Après téléchargement de winapp2.ini ou changement de paramètre."""
        self.entries.clear(); self.last_scan = []
        self._load_rules()
        self._populate()
        self.set_filter(self.query)
        self._update_clean_button()
        self.summary.setText(f"{len(self.rules)} règles applicables sur ce PC. {STEPS_HINT}")

    # ------------------------------------------------------------------ UI
    def _build(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 16)
        title = QLabel("Nettoyage"); title.setObjectName("title")
        self.summary = QLabel(STEPS_HINT); self.summary.setObjectName("muted"); self.summary.setWordWrap(True)
        lay.addWidget(title); lay.addWidget(self.summary)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Élément", "Taille", "Nombre", "Remarque"])
        self.tree.setAlternatingRowColors(True)
        h = self.tree.header()
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        for i in (1, 2):
            h.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.Stretch)
        self.tree.itemChanged.connect(self._on_item_changed)
        lay.addWidget(self.tree, 1)

        self.status = QLabel(""); self.status.setObjectName("muted"); self.status.setWordWrap(True)
        lay.addWidget(self.status)

        row = QHBoxLayout()
        self.sim = QCheckBox("Mode simulation (rien n'est supprimé)")
        self.sim.setChecked(self.settings.simulation)
        self.sim.toggled.connect(self._on_sim)
        row.addWidget(self.sim)
        b_rec = QPushButton("Sélection recommandée")
        b_rec.setToolTip("Coche les règles sans risque ; décoche données personnelles, journaux et .NET")
        b_rec.clicked.connect(lambda: self.apply_selection(engine.recommended))
        b_none = QPushButton("Tout décocher")
        b_none.clicked.connect(lambda: self.apply_selection(lambda r: False))
        row.addWidget(b_rec); row.addWidget(b_none)
        row.addStretch()
        lay.addLayout(row)
        row = QHBoxLayout(); row.addStretch()        # deux lignes : la fenêtre tient sur un petit écran
        self.btn_report = QPushButton("Exporter le rapport"); self.btn_report.setEnabled(False)
        self.btn_report.setToolTip("Statistiques anonymisées de la dernière analyse (sans chemins ni noms de fichiers)")
        self.btn_report.clicked.connect(self.export_report)
        row.addWidget(self.btn_report)
        self.btn_cancel = cancel_button()
        self.btn_scan = QPushButton("Analyser")
        self.btn_clean = QPushButton()
        self._update_clean_button()
        self._on_sim(self.settings.simulation, save=False)
        self.btn_cancel.clicked.connect(self._cancel)
        self.btn_scan.clicked.connect(self.start_scan)
        self.btn_clean.clicked.connect(self.start_clean)
        for b in (self.btn_cancel, self.btn_scan, self.btn_clean):
            row.addWidget(b)
        lay.addLayout(row)

    def _populate(self) -> None:
        self.tree.blockSignals(True)
        self.tree.clear()
        sections: dict[str, QTreeWidgetItem] = {}
        groups: dict[tuple[str, str], QTreeWidgetItem] = {}
        for r in self.rules:
            sec = sections.get(r.section)
            if sec is None:
                sec = sections[r.section] = QTreeWidgetItem(self.tree, [r.section])
                sec.setFlags(sec.flags() | Qt.ItemIsAutoTristate | Qt.ItemIsUserCheckable)
                f = sec.font(0); f.setBold(True); sec.setFont(0, f)
                sec.setExpanded(r.origin != "winapp2")
            g = groups.get((r.section, r.group))
            if g is None:
                g = groups[(r.section, r.group)] = QTreeWidgetItem(sec, [r.group])
                g.setFlags(g.flags() | Qt.ItemIsAutoTristate | Qt.ItemIsUserCheckable)
                g.setExpanded(r.section in ("Windows", "Navigateurs"))
            it = QTreeWidgetItem(g, [r.name])
            it.setData(0, ROLE_RULE, r.id)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            checked = self.settings.is_rule_checked(r.id, r.default)
            it.setCheckState(0, Qt.Checked if checked else Qt.Unchecked)
            tips = []
            if r.warning:
                tips.append("⚠ " + r.warning)
                it.setText(3, "⚠ " + r.warning)
            if r.admin:
                tips.append("Nécessite les droits administrateur")
                if not self.is_admin:
                    it.setDisabled(True)
                    it.setText(3, "Droits administrateur requis")
            it.setToolTip(0, "\n".join(tips))
        self.tree.blockSignals(False)

    def set_filter(self, query: str) -> None:
        """Affiche seulement les règles qui correspondent (le nom d'un groupe ou d'une section suffit)."""
        self.query = query
        shown = 0

        def visit(item: QTreeWidgetItem | None, inherited: bool) -> bool:
            nonlocal shown
            if item is None:
                return False
            own = bool(query.strip()) and textsearch.matches(query, item.text(0), item.text(3))
            if item.data(0, ROLE_RULE):
                rule = self.rule_by_id[item.data(0, ROLE_RULE)]
                visible = not query.strip() or inherited or own or textsearch.matches(
                    query, rule.name, rule.group, rule.section, rule.warning or "")
                shown += visible
            else:
                kids = [visit(item.child(i), inherited or own) for i in range(item.childCount())]
                visible = any(kids)
                if query.strip() and visible:
                    item.setExpanded(True)
            item.setHidden(not visible)
            return visible

        for i in range(self.tree.topLevelItemCount()):
            visit(self.tree.topLevelItem(i), False)
        if query.strip():
            self.status.setText(f"{shown} règle(s) correspondent à « {query.strip()} ». Les règles masquées "
                                "gardent leur case cochée ou non.")
        else:
            self.status.setText("")

    def _cancel(self) -> None:
        if self.ctx is not None:
            self.ctx.cancel.set()

    def _rule_items(self):
        stack = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            it = stack.pop(0)  # ordre d'affichage
            if it.data(0, ROLE_RULE):
                yield it
            stack.extend(it.child(i) for i in range(it.childCount()))

    def apply_selection(self, choose) -> None:
        """Coche / décoche toutes les règles selon choose(rule) et mémorise le choix."""
        self.tree.blockSignals(True)
        for it in self._rule_items():
            r = self.rule_by_id[it.data(0, ROLE_RULE)]
            on = bool(choose(r))
            it.setCheckState(0, Qt.Checked if on else Qt.Unchecked)
            self.settings.set_rule_checked(r.id, on, r.default)
        self.tree.blockSignals(False)
        self.tree.viewport().update()
        self.settings.save()
        n = len(self.checked_rules())
        self.summary.setText(f"{n} règle(s) cochée(s). Lancez une analyse.")

    def checked_rules(self) -> list[Rule]:
        return [self.rule_by_id[it.data(0, ROLE_RULE)] for it in self._rule_items()
                if it.checkState(0) == Qt.Checked and not it.isDisabled()]

    def _on_item_changed(self, item: QTreeWidgetItem, col: int) -> None:
        rid = item.data(0, ROLE_RULE)
        if rid and col == 0:
            r = self.rule_by_id[rid]
            self.settings.set_rule_checked(rid, item.checkState(0) == Qt.Checked, r.default)
            self.settings.save()

    def _on_sim(self, on: bool, save: bool = True) -> None:
        self.btn_clean.setText("Simuler le nettoyage" if on else "Nettoyer")
        self.btn_clean.setObjectName("primary" if on else "danger")
        self.btn_clean.style().unpolish(self.btn_clean); self.btn_clean.style().polish(self.btn_clean)
        if save:
            self.settings.simulation = on
            self.settings.save()

    def _update_clean_button(self, busy: bool = False) -> None:
        """Le nettoyage porte sur la dernière analyse : sans analyse, le bouton dit pourquoi il est grisé."""
        ready = bool(self.entries)
        self.btn_clean.setEnabled(not busy and ready)
        self.btn_clean.setToolTip("" if ready else "Lancez d'abord « Analyser » : le nettoyage supprime "
                                  "exactement ce que l'analyse a trouvé.")

    def _busy(self, on: bool) -> None:
        self.btn_cancel.setVisible(on)
        self.btn_scan.setEnabled(not on); self.tree.setEnabled(not on)
        self._update_clean_button(busy=on)
        self.btn_report.setEnabled(not on and bool(self.last_scan))

    # ------------------------------------------------------------- Analyse
    def start_scan(self) -> None:
        rules = self.checked_rules()
        if not rules:
            self.summary.setText("Aucun élément coché.")
            return
        self.entries.clear()
        self.ctx = Context(self.settings, self.is_admin)
        self._busy(True)
        w = workers.start(self, engine.scan, rules, self.ctx, on_done=self._scan_done,
                          on_error=self._failed, on_progress=self.status.setText)
        self.ctx.progress = w.progress.emit

    def _scan_done(self, entries: list[ScanEntry]) -> None:
        self.entries = {e.rule_id: e for e in entries}
        self.last_scan = entries
        self.last_clean = None
        self.scan_stats = report_mod.collect_stats(entries)
        self.btn_report.setEnabled(True)
        for it in self._rule_items():
            e = self.entries.get(it.data(0, ROLE_RULE))
            if e is None:
                for c in (1, 2):
                    it.setText(c, "")
                continue
            it.setText(1, human_size(e.bytes) if e.bytes else "")
            it.setText(2, str(e.count) if e.count else "")
            if e.skipped_reason or e.note:
                it.setText(3, e.skipped_reason or e.note)
        self._sum_parents()
        total = sum(e.bytes for e in entries if not e.skipped_reason)
        n = sum(e.count for e in entries if not e.skipped_reason)
        self.summary.setText(f"{human_size(total)} récupérables, {n} éléments.")
        self.status.setText("Analyse annulée." if self.ctx.cancel.is_set()
                            else f"Analyse terminée. Cliquez sur « {self.btn_clean.text()} » pour continuer.")
        self._busy(False)
        self._offer_close_browsers(entries)

    def _sum_parents(self) -> None:
        """Totaux sur les lignes de groupe et de section (utile quand elles sont repliées)."""
        def walk(item: QTreeWidgetItem | None) -> tuple[int, int]:
            if item is None:
                return 0, 0
            rid = item.data(0, ROLE_RULE)
            if rid:
                e = self.entries.get(rid)
                return (e.bytes, e.count) if e and not e.skipped_reason else (0, 0)
            b = n = 0
            for i in range(item.childCount()):
                cb, cn = walk(item.child(i))
                b += cb; n += cn
            item.setText(1, human_size(b) if b else "")
            item.setText(2, str(n) if n else "")
            return b, n
        for i in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(i))

    def _offer_close_browsers(self, entries: list[ScanEntry]) -> None:
        blocked: dict[str, list[str]] = {}
        for e in entries:
            r = self.rule_by_id[e.rule_id]
            reason = e.skipped_reason
            if reason and r.processes and ("ouvert" in reason or "exécution" in reason):
                blocked.setdefault(r.group, r.processes)
        if not blocked:
            return
        names = ", ".join(blocked)
        res = QMessageBox.question(
            self, "Programmes ouverts",
            f"Certains éléments sont ignorés car ces programmes sont ouverts :\n{names}\n\n"
            "Les fermer maintenant puis relancer l'analyse ?\n"
            "Enregistrez d'abord votre travail en cours. Un programme qui pose une question "
            "(enregistrer un document...) est laissé ouvert.")
        if res == QMessageBox.Yes:
            procs = [p for ps in blocked.values() for p in ps]
            still = engine.close_processes(procs)
            if still:
                QMessageBox.warning(self, "Fermeture", "Toujours ouverts (ils attendent peut-être une réponse) : "
                                    + ", ".join(still))
            self.start_scan()

    # ----------------------------------------------------------- Nettoyage
    def start_clean(self) -> None:
        checked = {r.id for r in self.checked_rules()}
        entries = [e for rid, e in self.entries.items() if rid in checked]
        if not self.settings.simulation:
            confirmed = self._confirm_sensitive(entries)
            if confirmed is None:
                return
            entries = confirmed
            warns = [f"• {self.rule_by_id[e.rule_id].label} : "
                     f"{self.rule_by_id[e.rule_id].warning}"
                     for e in entries if self.rule_by_id[e.rule_id].warning and e.count
                     and not self.rule_by_id[e.rule_id].sensitive]
            total = sum(e.bytes for e in entries if not e.skipped_reason)
            msg = f"Supprimer définitivement {human_size(total)} ?"
            if self.settings.secure_passes:
                msg += f"\n\nSuppression sécurisée : {self.settings.secure_passes} passe(s) (plus lent)."
            if warns:
                msg += "\n\nAttention :\n" + "\n".join(warns)
            if QMessageBox.question(self, "Confirmer le nettoyage", msg) != QMessageBox.Yes:
                return
        self.ctx = Context(self.settings, self.is_admin)
        self._busy(True)
        w = workers.start(self, engine.clean, self.rules, entries, self.ctx, self.history,
                          on_done=self._clean_done, on_error=self._failed, on_progress=self.status.setText)
        self.ctx.progress = w.progress.emit

    def _clean_done(self, rep: CleanReport) -> None:
        self._busy(False)
        self.last_clean = rep
        verb = "seraient libérés" if rep.simulated else "libérés"
        self.summary.setText(
            f"{human_size(rep.bytes_freed)} {verb} : {rep.files_deleted} fichiers, "
            f"{rep.items_deleted} autres éléments, en {rep.duration_s:.1f} s.")
        self.status.setText(f"{len(rep.errors)} fichier(s) ignoré(s) (verrouillés ou protégés)."
                            if rep.errors else "Terminé sans erreur.")
        if rep.errors:
            self.status.setToolTip("\n".join(rep.errors[:40]))
        self.entries.clear()
        self._update_clean_button()
        self.status.setText(self.status.text() + " Relancez une analyse avant un nouveau nettoyage.")
        for it in self._rule_items():
            if not it.text(3).startswith("⚠") and not it.isDisabled():
                it.setText(3, "")
            it.setText(1, ""); it.setText(2, "")
            p = it.parent()
            while p is not None:
                p.setText(1, ""); p.setText(2, ""); p = p.parent()
        self.cleaned.emit()

    def _confirm_sensitive(self, entries: list[ScanEntry]) -> list[ScanEntry] | None:
        """Règles sensibles cochées : les garder, les retirer, ou annuler. None = annuler."""
        sens = [e for e in entries if self.rule_by_id[e.rule_id].sensitive and e.count and not e.skipped_reason]
        if not sens:
            return entries
        lines = "\n".join(f"• {self.rule_by_id[e.rule_id].label} : {self.rule_by_id[e.rule_id].sensitive}"
                          for e in sens[:15])
        more = f"\n… et {len(sens) - 15} autres." if len(sens) > 15 else ""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Règles sensibles cochées")
        box.setText(f"{len(sens)} règle(s) cochée(s) touchent des données personnelles ou des journaux "
                    "de Windows :")
        box.setInformativeText(lines + more)
        b_skip = box.addButton("Les décocher et continuer", QMessageBox.AcceptRole)
        b_all = box.addButton("Tout nettoyer quand même", QMessageBox.DestructiveRole)
        box.addButton("Annuler", QMessageBox.RejectRole)
        box.setDefaultButton(b_skip)
        box.exec()
        clicked = box.clickedButton()
        if clicked is b_all:
            return entries
        if clicked is b_skip:
            ids = {e.rule_id for e in sens}
            for it in self._rule_items():
                if it.data(0, ROLE_RULE) in ids:
                    it.setCheckState(0, Qt.Unchecked)
            return [e for e in entries if e.rule_id not in ids]
        return None

    # ------------------------------------------------------------- Rapport
    def export_report(self) -> None:
        if not self.last_scan:
            return
        text = report_mod.build(self.last_scan, self.rule_by_id, self.settings, self.is_admin,
                                self.last_clean, stats=self.scan_stats)
        from datetime import datetime
        from pathlib import Path
        default = Path.home() / "Documents" / f"SUpCleaner-rapport-{datetime.now():%Y%m%d-%H%M}.md"
        path, _ = QFileDialog.getSaveFileName(self, "Exporter le rapport", str(default),
                                              "Markdown (*.md);;Texte (*.txt)")
        QApplication.clipboard().setText(text)
        if path:
            Path(path).write_text(text, encoding="utf-8")
            self.status.setText(f"Rapport enregistré ({Path(path).name}) et copié dans le presse-papiers.")
        else:
            self.status.setText("Rapport copié dans le presse-papiers.")

    def _failed(self, msg: str) -> None:
        self._busy(False)
        QMessageBox.critical(self, "Erreur", msg)
