"""Onglet Nettoyage : (1) (2) (3) (29), suppression sécurisée (20)."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QComboBox, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from supcleaner.cleaning import engine
from supcleaner.cleaning.base import Context, Rule
from supcleaner.cleaning.browsers import BrowserRule, installed
from supcleaner.core.config import Settings
from supcleaner.core.history import History
from supcleaner.core import report as report_mod
from supcleaner.core import textsearch
from supcleaner.core.models import CleanReport, ScanEntry, human_size
from supcleaner.gui import workers
from supcleaner.gui.common import SIZE_HINT, cancel_button, size_color

ROLE_RULE = Qt.UserRole


STEPS_HINT = ("L'analyse mesure tous les éléments, cochés ou non ; seuls les éléments cochés seront supprimés, à l'étape 3. "
              + SIZE_HINT)

# Nombre d'écritures sur chaque fichier avant de le supprimer (0 : suppression simple)
PASSES = {0: "Suppression normale (rapide)", 1: "Sécurisée, 1 passe", 3: "Sécurisée, 3 passes", 7: "Sécurisée, 7 passes"}
PASSES_HINT = ("Une passe réécrit tout le contenu du fichier avant de le supprimer, pour qu'un logiciel de récupération ne le "
               "retrouve pas.\nUtile sur un disque dur, où une passe suffit. Sur un SSD, le résultat n'est pas garanti et "
               "chaque passe use le disque.")


class CleanerPage(QWidget):
    cleaned = Signal()  # pour rafraîchir l'historique

    def __init__(self, settings: Settings, history: History, is_admin: bool):
        super().__init__()
        self.settings, self.history, self.is_admin = settings, history, is_admin
        self.entries: dict[str, ScanEntry] = {}
        self.last_scan: list[ScanEntry] = []        # dernière analyse complète, reprise par le rapport de diagnostic
        self.scan_stats: dict = {}
        self.last_clean: CleanReport | None = None
        self.ctx: Context | None = None
        self.query = ""                 # recherche commune (champ en haut à droite de la fenêtre)
        self._refresh_sizes = QTimer(self); self._refresh_sizes.setSingleShot(True); self._refresh_sizes.setInterval(0)
        self._refresh_sizes.timeout.connect(self._show_sizes)
        self._load_rules()
        self._build()
        self._populate()

    def _load_rules(self, rules: list[Rule] | None = None) -> None:
        self.rules: list[Rule] = engine.all_rules(include_winapp2=self.settings.winapp2_enabled) if rules is None else rules
        self.rule_by_id = {r.id: r for r in self.rules}

    def offer_rules(self, rules: list[Rule]) -> None:
        """Règles mises à jour en arrière-plan : jamais pendant ou après une analyse, dont le résultat serait perdu."""
        if self.settings.winapp2_enabled and not self.entries and not workers.running(self):
            self.reload_rules(rules)

    def reload_rules(self, rules: list[Rule] | None = None) -> None:
        """Après téléchargement de winapp2.ini ou changement de paramètre."""
        self.entries.clear(); self.last_scan = []
        self._load_rules(rules)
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
        self.tree.headerItem().setToolTip(1, SIZE_HINT)
        self.tree.setAlternatingRowColors(True)
        h = self.tree.header()
        h.setSectionResizeMode(0, QHeaderView.Stretch)
        for i in (1, 2):
            h.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.Stretch)
        self.tree.itemChanged.connect(self._on_item_changed)
        lay.addWidget(self.tree, 1)

        self.status = QLabel(""); self.status.setObjectName("muted"); self.status.setWordWrap(True)
        line = QHBoxLayout(); line.addWidget(self.status, 1)
        self.btn_cancel = cancel_button(); self.btn_cancel.clicked.connect(self._cancel)
        line.addWidget(self.btn_cancel)
        lay.addLayout(line)

        # Trois étapes, de gauche à droite ; la troisième s'active quand l'analyse a trouvé quelque chose
        steps = QHBoxLayout(); steps.setSpacing(12)

        def step(title: str, *buttons: QWidget) -> None:
            box = QGroupBox(title); inner = QHBoxLayout(box); inner.setContentsMargins(4, 4, 4, 0)
            for b in buttons:
                inner.addWidget(b)
            steps.addWidget(box, len(buttons))

        b_rec = QPushButton("Sélection recommandée")
        b_rec.setToolTip("Coche les règles sans risque ; décoche données personnelles, journaux et .NET")
        b_rec.clicked.connect(lambda: self.apply_selection(engine.recommended))
        b_none = QPushButton("Tout décocher")
        b_none.clicked.connect(lambda: self.apply_selection(lambda r: False))
        self.btn_scan = QPushButton("Analyser")
        self.btn_scan.setToolTip("Mesure la place que prend chaque élément, coché ou non. Ne supprime rien.")
        self.btn_scan.clicked.connect(self.start_scan)
        step("1. Analyser (ne supprime rien)", self.btn_scan)
        step("2. Choisir", b_rec, b_none)
        self.btn_clean = QPushButton()
        self.btn_clean.clicked.connect(self.start_clean)
        self.passes = QComboBox()
        for n, text in PASSES.items():
            self.passes.addItem(text, n)
        self.passes.setToolTip(PASSES_HINT)
        self.passes.setCurrentIndex(max(0, self.passes.findData(self.settings.secure_passes)))
        self.passes.currentIndexChanged.connect(self._set_passes)
        step("3. Nettoyer (supprime)", self.passes, self.btn_clean)
        lay.addLayout(steps)
        self._update_clean_button()

    def _set_passes(self, _index: int) -> None:
        self.settings.secure_passes = self.passes.currentData()
        self.settings.save()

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
                if isinstance(r, BrowserRule) and not installed(r.browser):
                    g.setText(0, f"{r.group} (désinstallé, données restantes)")
                    g.setToolTip(0, "Ce navigateur n'est plus sur le PC, mais ses favoris, mots de passe et réglages y sont "
                                    "encore. Le réinstaller permettrait de les retrouver.")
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
        self.summary.setText(f"{n} règle(s) cochée(s).")
        self._update_clean_button()
        if self.entries:
            self._show_sizes()

    def checked_rules(self) -> list[Rule]:
        return [self.rule_by_id[it.data(0, ROLE_RULE)] for it in self._rule_items()
                if it.checkState(0) == Qt.Checked and not it.isDisabled()]

    def _on_item_changed(self, item: QTreeWidgetItem, col: int) -> None:
        rid = item.data(0, ROLE_RULE)
        if rid and col == 0:
            r = self.rule_by_id[rid]
            self.settings.set_rule_checked(rid, item.checkState(0) == Qt.Checked, r.default)
            self.settings.save()
            self._update_clean_button()
            if self.entries and not self._refresh_sizes.isActive():
                self._refresh_sizes.start()          # une seule fois quand un groupe coche toutes ses règles

    def _to_clean(self) -> list[ScanEntry]:
        """Résultats de l'analyse dont la case est cochée ; les fichiers communs vont d'abord à ces règles."""
        checked = {r.id for r in self.checked_rules()}
        engine.allot(list(self.entries.values()), checked)
        return [e for rid, e in self.entries.items() if rid in checked and e.count and not e.skipped_reason]

    def _update_clean_button(self, busy: bool = False) -> None:
        """Le bouton annonce la place libérée par les cases cochées, et dit pourquoi il est grisé."""
        entries = self._to_clean()
        total = sum(e.bytes for e in entries)
        self.btn_clean.setText(f"Nettoyer ({human_size(total)})" if total else "Nettoyer")
        self.btn_clean.setEnabled(not busy and bool(entries))
        self.btn_clean.setToolTip("Demande une confirmation" if entries else
                                  "Rien à nettoyer parmi les cases cochées" if self.entries else
                                  "Lancez d'abord l'analyse : le nettoyage supprime exactement ce qu'elle a trouvé")
        # Couleur sur l'étape suivante : analyser d'abord, puis nettoyer
        for b, name in ((self.btn_scan, "" if entries else "primary"), (self.btn_clean, "danger" if entries else "")):
            if b.objectName() != name:
                b.setObjectName(name)
                b.style().unpolish(b); b.style().polish(b)
        new = [r for r in self.checked_rules() if r.id not in self.entries] if self.entries and not busy else []
        if new:
            self.status.setText(f"{len(new)} élément(s) coché(s) sans avoir été analysé(s) (analyse interrompue) : "
                                "relancez l'analyse pour les inclure.")

    def _busy(self, on: bool) -> None:
        self.btn_cancel.setVisible(on)
        self.btn_scan.setEnabled(not on); self.tree.setEnabled(not on); self.passes.setEnabled(not on)
        self._update_clean_button(busy=on)

    # ------------------------------------------------------------- Analyse
    def start_scan(self) -> None:
        """Analyse tout ce qui peut l'être, coché ou non. Les cases ne servent qu'au nettoyage."""
        rules = [self.rule_by_id[it.data(0, ROLE_RULE)] for it in self._rule_items() if not it.isDisabled()]
        self.entries.clear()
        self.ctx = Context(self.settings, self.is_admin)
        self._busy(True)
        w = workers.start(self, engine.scan, rules, self.ctx, on_done=self._scan_done,
                          on_error=self._failed, on_progress=self.status.setText)
        self.ctx.progress = w.progress.emit

    def _scan_done(self, entries: list[ScanEntry]) -> None:
        self.entries = {e.rule_id: e for e in entries}
        cancelled = self.ctx.cancel.is_set()
        self.last_scan = [] if cancelled else entries
        self.last_clean = None
        self.scan_stats = report_mod.collect_stats(self.last_scan)
        for it in self._rule_items():
            e = self.entries.get(it.data(0, ROLE_RULE))
            if e is not None and (e.skipped_reason or e.note):
                it.setText(3, e.skipped_reason or e.note)
        self.status.setText("Analyse annulée." if cancelled else
                            "Analyse terminée, rien n'a été supprimé. Cochez ce que vous voulez supprimer, puis "
                            "cliquez sur « Nettoyer ».")
        self._busy(False)
        self._show_sizes()
        self._offer_close_browsers(entries)

    def _show_sizes(self) -> None:
        """Taille et nombre de chaque ligne, et leurs totaux sur les groupes et les sections."""
        def walk(item: QTreeWidgetItem | None) -> tuple[int, int]:
            if item is None:
                return 0, 0
            b = n = 0
            rid = item.data(0, ROLE_RULE)
            if rid:
                e = self.entries.get(rid)
                if e is not None and not e.skipped_reason:
                    b, n = e.bytes, e.count
            for i in range(item.childCount()):
                cb, cn = walk(item.child(i))
                b += cb; n += cn
            item.setText(1, human_size(b) if b else "")
            item.setText(2, str(n) if n else "")
            item.setData(1, Qt.ForegroundRole, size_color(b))
            return b, n
        total = [walk(self.tree.topLevelItem(i)) for i in range(self.tree.topLevelItemCount())]
        if self.entries:
            chosen = self._to_clean()
            self.summary.setText(f"{human_size(sum(b for b, _ in total))} récupérables au total, dont "
                                 f"{human_size(sum(e.bytes for e in chosen))} dans les éléments cochés. {SIZE_HINT}")

    def _offer_close_browsers(self, entries: list[ScanEntry]) -> None:
        """Seulement pour les règles cochées : inutile de fermer un navigateur que l'on ne nettoie pas."""
        blocked: dict[str, list[str]] = {}
        checked = {r.id for r in self.checked_rules()}
        for e in entries:
            if e.rule_id not in checked:
                continue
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
        entries = self._confirm_sensitive(self._to_clean())
        if not entries or not self._confirm(entries):
            return
        self.ctx = Context(self.settings, self.is_admin)
        self._busy(True)
        w = workers.start(self, engine.clean, self.rules, entries, self.ctx, self.history,
                          on_done=self._clean_done, on_error=self._failed, on_progress=self.status.setText)
        self.ctx.progress = w.progress.emit

    def _confirm(self, entries: list[ScanEntry]) -> bool:
        """Dernière question avant suppression : les plus gros éléments, et « Annuler » par défaut."""
        big = sorted(entries, key=lambda e: -e.bytes)
        lines = [f"• {self.rule_by_id[e.rule_id].label} : {human_size(e.bytes) if e.bytes else f'{e.count} élément(s)'}"
                 for e in big[:10]]
        if len(big) > 10:
            lines.append(f"… et {len(big) - 10} autre(s) règle(s), {human_size(sum(e.bytes for e in big[10:]))}")
        warns = [f"⚠ {self.rule_by_id[e.rule_id].label} : {self.rule_by_id[e.rule_id].warning}" for e in entries
                 if self.rule_by_id[e.rule_id].warning and not self.rule_by_id[e.rule_id].sensitive]
        if self.settings.secure_passes:
            warns.append(f"Suppression sécurisée : {self.settings.secure_passes} passe(s). Plus lent, et sans garantie sur un SSD.")
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Confirmer le nettoyage")
        box.setText(f"Supprimer définitivement {human_size(sum(e.bytes for e in entries))} ?\n"
                    "Ces fichiers ne passent pas par la Corbeille.")
        box.setInformativeText("\n".join(lines) + ("\n\n" + "\n".join(warns) if warns else ""))
        yes = box.addButton("Nettoyer", QMessageBox.DestructiveRole)
        box.setDefaultButton(box.addButton("Annuler", QMessageBox.RejectRole))
        box.exec()
        return box.clickedButton() is yes

    def _clean_done(self, rep: CleanReport) -> None:
        self._busy(False)
        self.last_clean = rep
        self.summary.setText(
            f"{human_size(rep.bytes_freed)} libérés : {rep.files_deleted} fichiers, "
            f"{rep.items_deleted} autres éléments, en {rep.duration_s:.1f} s.")
        self.status.setText(f"{len(rep.errors)} fichier(s) ignoré(s) (verrouillés ou protégés)."
                            if rep.errors else "Terminé." if rep.notes else "Terminé sans erreur.")
        if rep.errors:
            self.status.setToolTip("\n".join(rep.errors[:40]))
        self.entries.clear()
        self._update_clean_button()
        self.status.setText(self.status.text() + "".join(f" ⚠ {n}" for n in rep.notes)
                            + " Relancez une analyse avant un nouveau nettoyage.")
        for it in self._rule_items():
            if not it.text(3).startswith("⚠") and not it.isDisabled():
                it.setText(3, "")
        self._show_sizes()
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

    def _failed(self, msg: str) -> None:
        self._busy(False)
        QMessageBox.critical(self, "Erreur", msg)
