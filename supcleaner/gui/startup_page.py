"""Onglet Démarrage (9)."""
from __future__ import annotations

import os
from supcleaner.core.sysbin import show_in_explorer

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QMessageBox,
                               QPushButton, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from supcleaner import startup as st
from supcleaner.startup import advice
from supcleaner.gui.fast_start import FastStartBar
from supcleaner.gui.common import (LazyPage, BAD, GOOD, MUTED, WARN, fill_row, make_table, page_header,
                                remember_selection, restore_selection, run_bg, selected_data, try_action)

SIG_COLOR = {"Valide": GOOD, "Non signé": WARN, "Invalide": BAD, "Non approuvé": BAD}


class StartupPage(LazyPage):
    def __init__(self, is_admin: bool):
        super().__init__()
        self.is_admin = is_admin
        self.items: list[st.StartupItem] = []
        lay = QVBoxLayout(self); lay.setContentsMargins(24, 20, 24, 16)
        lay.addWidget(page_header(
            "Démarrage",
            "Activer / Désactiver fonctionne comme le Gestionnaire des tâches de Windows (réversible). "
            "La colonne Signature est vérifiée par Windows : une entrée non signée mérite un coup d'œil."))

        opts = QHBoxLayout()
        self.ms_tasks = QCheckBox("Afficher les tâches Microsoft")
        self.win_svc = QCheckBox("Afficher les services Windows")
        for c in (self.ms_tasks, self.win_svc):
            c.toggled.connect(self.refresh); opts.addWidget(c)
        opts.addStretch()
        self.btn_refresh = QPushButton("Actualiser"); self.btn_refresh.clicked.connect(self.refresh)
        opts.addWidget(self.btn_refresh)
        lay.addLayout(opts)
        self.fast = FastStartBar(is_admin)
        lay.addWidget(self.fast)

        self.tabs = QTabWidget()
        self.t_prog = make_table(["État", "Programme", "Éditeur", "Signature", "Portée", "Entrée",
                                  "Commande", "Emplacement"])
        self.t_task = make_table(["État", "Nom", "Éditeur", "Signature", "Portée", "Commande", "Emplacement"])
        self.t_svc = make_table(["État", "Nom", "Éditeur", "Signature", "Démarrage", "Commande"])
        self.t_back = make_table(["Supprimé le", "Type", "Nom", "Commande"])
        self.tabs.addTab(self.t_prog, "Programmes")
        self.tabs.addTab(self.t_task, "Tâches planifiées")
        self.tabs.addTab(self.t_svc, "Services")
        self.tabs.addTab(self.t_back, "Éléments supprimés")
        self.tabs.currentChanged.connect(self._update_buttons)
        lay.addWidget(self.tabs, 1)

        self.status = QLabel(); self.status.setObjectName("muted"); self.status.setWordWrap(True)
        lay.addWidget(self.status)
        row = QHBoxLayout()
        self.btn_open = QPushButton("Ouvrir l'emplacement"); self.btn_open.clicked.connect(self._open)
        row.addWidget(self.btn_open)
        self.svc_mode = QComboBox()
        self.svc_mode.addItems(["Automatique", "Automatique (différé)", "Manuel", "Désactivé"])
        self.btn_advice = QPushButton("Services inutiles…")
        self.btn_advice.setToolTip("Services de Windows dont un PC personnel peut souvent se passer. Rien n'est changé sans "
                                   "votre accord.")
        self.btn_advice.clicked.connect(self._advise)
        self.btn_svc = QPushButton("Appliquer au service"); self.btn_svc.clicked.connect(self._apply_svc)
        self.btn_on = QPushButton("Activer"); self.btn_on.clicked.connect(lambda: self._toggle(True))
        self.btn_off = QPushButton("Désactiver"); self.btn_off.clicked.connect(lambda: self._toggle(False))
        self.btn_del = QPushButton("Supprimer"); self.btn_del.clicked.connect(self._delete)
        self.btn_restore = QPushButton("Restaurer"); self.btn_restore.clicked.connect(self._restore)
        row.addWidget(self.btn_advice); row.addStretch()
        for b in (self.svc_mode, self.btn_svc, self.btn_on, self.btn_off, self.btn_del, self.btn_restore):
            row.addWidget(b)
        lay.addLayout(row)
        self._update_buttons()


    # ------------------------------------------------------------------
    def refresh(self) -> None:
        self.btn_refresh.setEnabled(False)
        self.fast.refresh()
        self.status.setText("Lecture des éléments de démarrage et vérification des signatures…")
        run_bg(self, st.collect, self._loaded_items, self.ms_tasks.isChecked(), self.win_svc.isChecked(),
               on_error=self._failed)

    def _failed(self, msg: str) -> None:
        self.btn_refresh.setEnabled(True)
        self.status.setText(f"Erreur : {msg}")

    def _loaded_items(self, res) -> None:
        self.items, errors = res
        self.btn_refresh.setEnabled(True)
        self._fill()
        n_on = sum(1 for i in self.items if i.enabled and i.kind in (st.KIND_REG, st.KIND_FOLDER))
        msg = f"{n_on} programmes lancés au démarrage."
        if errors:
            msg += "  Sources illisibles : " + " ; ".join(errors)
        self.status.setText(msg)

    def _fill(self) -> None:
        groups: dict = {self.t_prog: [], self.t_task: [], self.t_svc: []}
        for i in self.items:
            t = {st.KIND_REG: self.t_prog, st.KIND_FOLDER: self.t_prog,
                 st.KIND_TASK: self.t_task, st.KIND_SERVICE: self.t_svc}[i.kind]
            groups[t].append(i)
        uid = lambda i: i.uid
        for t, items in groups.items():
            keep = remember_selection(t, uid)
            t.setSortingEnabled(False)
            t.setRowCount(len(items))
            for r, i in enumerate(items):
                state = ("Activé", 0, GOOD) if i.enabled else ("Désactivé", 1, MUTED)
                pub = i.company or i.signer or ""
                sig = (i.signed or ("Fichier absent" if i.missing else "?"), i.signed, SIG_COLOR.get(i.signed, MUTED))
                if t is self.t_svc:
                    cells = [state, i.name, pub, sig, i.scope, i.command]
                elif t is self.t_prog:
                    cells = [state, i.display, pub, sig, i.scope, i.name, i.command, i.location]
                else:
                    cells = [state, i.name, pub, sig, i.scope, i.command, i.location]
                fill_row(t, r, cells, data=i, color=None if i.enabled else MUTED)
            t.setSortingEnabled(True)
            restore_selection(t, keep, uid)
            t.fit()
        backs = st.backups()
        self.t_back.clearSelection()
        self.t_back.setSortingEnabled(False)
        self.t_back.setRowCount(len(backs))
        for r, b in enumerate(backs):
            fill_row(self.t_back, r, [b["date"].replace("T", " "), b["kind"], b["item"]["name"],
                                      b["item"]["command"]], data=r)
        self.t_back.fit()

    def _current_table(self):
        return [self.t_prog, self.t_task, self.t_svc, self.t_back][self.tabs.currentIndex()]

    def _update_buttons(self) -> None:
        idx = self.tabs.currentIndex()
        svc, back = idx == 2, idx == 3
        for b in (self.btn_on, self.btn_off):
            b.setVisible(not svc and not back)
        self.btn_del.setVisible(idx in (0, 1))
        self.svc_mode.setVisible(svc); self.btn_svc.setVisible(svc); self.btn_advice.setVisible(svc)
        self.btn_restore.setVisible(back)
        self.btn_open.setVisible(not back)

    def _selected(self) -> list[st.StartupItem]:
        items = selected_data(self._current_table())
        blocked = [i for i in items if i.admin and not self.is_admin]
        if blocked:
            QMessageBox.information(self, "Administrateur",
                                    "Ces éléments concernent tous les utilisateurs : relancez SUpCleaner en "
                                    "administrateur pour les modifier.")
            return [i for i in items if i not in blocked]
        return items

    def _toggle(self, on: bool) -> None:
        for i in self._selected():
            if not try_action(self, st.set_enabled, i, on):
                break
        self._fill()

    def _delete(self) -> None:
        items = self._selected()
        if not items:
            return
        names = "\n".join(f"• {i.display}" for i in items)
        if QMessageBox.question(self, "Supprimer", f"Supprimer du démarrage :\n{names}\n\n"
                                "Une sauvegarde est gardée (onglet « Éléments supprimés »).") != QMessageBox.Yes:
            return
        for i in items:
            if try_action(self, st.delete, i):
                self.items.remove(i)
        self._fill()

    def _apply_svc(self) -> None:
        mode = ["Auto", "AutoDelayed", "Manual", "Disabled"][self.svc_mode.currentIndex()]
        items = self._selected()
        if mode == "Disabled" and items and QMessageBox.question(
                self, "Désactiver", "Un service désactivé peut empêcher son logiciel de fonctionner. "
                "L'ancien réglage est mémorisé (onglet « Éléments supprimés » > Restaurer). Continuer ?") \
                != QMessageBox.Yes:
            return
        for i in items:
            if not try_action(self, st.set_service_mode, i, mode):
                break
        self.refresh()

    def _advise(self) -> None:
        self.btn_advice.setEnabled(False)
        self.status.setText("Lecture des services de Windows…")
        run_bg(self, advice.collect, self._show_advice, on_error=self._advice_failed)

    def _advice_failed(self, msg: str) -> None:
        self.btn_advice.setEnabled(True)
        self.status.setText(f"Erreur : {msg}")

    def _show_advice(self, found: list) -> None:
        self.btn_advice.setEnabled(True)
        self.status.setText("")
        dlg = AdviceDialog(self, found, self.is_admin)
        chosen = dlg.selected() if dlg.exec() else []
        if chosen:
            self.status.setText("Désactivation…")
            run_bg(self, advice.disable, lambda errors: self._advice_done(len(chosen), errors), chosen,
                   on_error=self._advice_failed)

    def _advice_done(self, total: int, errors: list[str]) -> None:
        text = (f"{total - len(errors)} service(s) désactivé(s), au plus tard au prochain redémarrage. Pour revenir en "
                "arrière : onglet « Éléments supprimés » > Restaurer.")
        if errors:
            QMessageBox.warning(self, "Services", text + "\n\nÉchecs :\n" + "\n".join(errors))
        else:
            QMessageBox.information(self, "Services", text)
        self.refresh()

    def _restore(self) -> None:
        for idx in sorted(selected_data(self.t_back), reverse=True):
            try_action(self, st.restore, idx)
        self.refresh()

    def _open(self) -> None:
        for i in selected_data(self._current_table())[:1]:
            path = i.file or i.exe
            if path and os.path.exists(path):
                show_in_explorer(path)
            else:
                QMessageBox.information(self, "Emplacement", "Fichier introuvable (programme désinstallé ?).")


class AdviceDialog(QDialog):
    """Services proposés à la désactivation. Ceux qui servent encore sur certains PC ne sont pas cochés d'office."""

    def __init__(self, parent, found: list[tuple[advice.Advice, st.StartupItem]], is_admin: bool):
        super().__init__(parent)
        self.setWindowTitle("Services inutiles")
        self.resize(1080, 430)
        v = QVBoxLayout(self)
        lab = QLabel("Un service est un programme que Windows lance en arrière-plan. Un PC personnel peut souvent se passer "
                     "de ceux-ci ; le gain est faible, car la plupart ne démarrent qu'à la demande. Certains ne sont pas "
                     "cochés. Gardez ceux de Xbox si vous jouez avec un compte Xbox, le Game Pass ou une manette Xbox, la "
                     "télémétrie si ce PC est inscrit à Windows Insider, et la gestion par une entreprise si ce PC est "
                     "géré par votre employeur ou votre école. "
                     "L'ancien réglage est mémorisé et peut être restauré.")
        lab.setWordWrap(True); v.addWidget(lab)
        self.tree = QTreeWidget(); self.tree.setRootIsDecorated(False)
        self.tree.setHeaderLabels(["Service", "À quoi il sert", "Ce que vous perdez", "Réglage actuel"])
        for a, item in found:
            off = item.start_mode == "Disabled"
            it = QTreeWidgetItem([a.name, a.about, a.lost, item.scope])
            it.setToolTip(0, f"{item.name} ({a.service})")
            it.setData(0, Qt.UserRole, (a, item))
            it.setCheckState(0, Qt.Unchecked if off or a.optional else Qt.Checked)
            if off:                                      # déjà fait : rien à cocher
                it.setFlags(Qt.ItemIsSelectable)
                for c in range(4):
                    it.setForeground(c, MUTED)
            self.tree.addTopLevelItem(it)
        v.addWidget(self.tree, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.btn_ok = bb.button(QDialogButtonBox.Ok)
        self.is_admin = is_admin
        if not is_admin:
            self.btn_ok.setToolTip("Nécessite les droits administrateur")
        self.tree.itemChanged.connect(self._update)
        self._update()
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        for c in range(self.tree.columnCount()):
            self.tree.resizeColumnToContents(c)
        self.tree.setColumnWidth(0, self.tree.columnWidth(0) + 12)       # Qt compte mal la place de la case à cocher

    def _update(self, *_: object) -> None:
        n = len(self.selected())
        self.btn_ok.setText(f"Désactiver ({n})" if n else "Désactiver")
        self.btn_ok.setEnabled(bool(n) and self.is_admin)

    def selected(self) -> list[tuple[advice.Advice, st.StartupItem]]:
        items = [it for i in range(self.tree.topLevelItemCount()) if (it := self.tree.topLevelItem(i)) is not None]
        return [it.data(0, Qt.UserRole) for it in items if it.checkState(0) == Qt.Checked]
