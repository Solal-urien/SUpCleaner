"""Page « Confidentialité » : réglages de Windows à couper ou à rétablir."""
from __future__ import annotations

import html

from PySide6.QtCore import QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout

from supcleaner import privacy
from supcleaner.gui import workers
from supcleaner.gui.common import (fit_columns, BAD, GOOD, MUTED, WARN, LazyPage, fill_row, make_table, page_header,
                                   remember_selection, restore_selection, selected_data)

COLOR = {privacy.CUT: GOOD, privacy.OPEN: WARN, privacy.NONE: MUTED, privacy.UNKNOWN: MUTED}
HINT = "Sélectionnez un réglage pour savoir à quoi il sert et ce qui change."


class PrivacyPage(LazyPage):
    open_page = Signal(str)
    reverted = Signal(int)           # nombre de réglages réactivés, affiché dans le menu

    def __init__(self, is_admin: bool):
        super().__init__()
        self.is_admin = is_admin
        self.states: list[privacy.State] = []
        lay = QVBoxLayout(self); lay.setContentsMargins(24, 20, 24, 16)
        lay.addWidget(page_header(
            "Confidentialité",
            "Ce que Windows envoie à Microsoft ou affiche comme recommandations. SUpCleaner note la valeur d'origine "
            "avant chaque changement : « Rétablir » la remet exactement. Rien n'est coupé d'office, et le bilan de "
            "santé n'en tient pas compte : c'est un choix personnel."))
        self.table = make_table(["Réglage", "Famille", "État", "Portée", "Modifié par SUpCleaner"], stretch_col=0)
        self.table.itemSelectionChanged.connect(self._explain)
        lay.addWidget(self.table, 1)
        self.detail = QLabel(HINT)
        self.detail.setWordWrap(True); self.detail.setMinimumHeight(76); self.detail.setTextFormat(Qt.RichText)
        self.detail.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.detail.setStyleSheet("padding: 8px; border: 1px solid #3a3f4a; border-radius: 6px;")
        lay.addWidget(self.detail)
        self.status = QLabel(); self.status.setObjectName("muted"); self.status.setWordWrap(True)
        lay.addWidget(self.status)
        row = QHBoxLayout()
        b = QPushButton("Actualiser"); b.clicked.connect(self.refresh); row.addWidget(b)
        self.btn_windows = QPushButton("Ouvrir dans Paramètres"); self.btn_windows.clicked.connect(self._open)
        row.addWidget(self.btn_windows)
        row.addStretch()
        self.btn_restore = QPushButton("Rétablir"); self.btn_restore.clicked.connect(self._restore)
        self.btn_cut = QPushButton("Couper"); self.btn_cut.setObjectName("primary")
        self.btn_cut.clicked.connect(self._cut)
        row.addWidget(self.btn_restore); row.addWidget(self.btn_cut)
        lay.addLayout(row)
        self._explain()

    # ----------------------------------------------------------------- affichage
    def refresh(self) -> None:
        self.status.setText("Lecture des réglages…")
        workers.start(self, privacy.collect, on_done=self._fill,
                      on_error=lambda m: self.status.setText(f"Erreur : {m}"))

    def _fill(self, states: list[privacy.State]) -> None:
        self.states = states
        t = self.table
        keep = remember_selection(t, str)
        t.setSortingEnabled(False); t.setRowCount(len(states))
        for r, st in enumerate(states):
            scope = "" if not st.setting.changeable else "Tout le PC" if st.setting.hive == "HKLM" else "Votre compte"
            fill_row(t, r, [st.setting.label, st.setting.family,
                            (st.text, st.level, BAD if st.reverted else COLOR[st.level]), scope, "oui" if st.ours else ""],
                     data=st.setting.id)
        t.setSortingEnabled(True); fit_columns(t)
        restore_selection(t, keep, str)
        n = sum(st.level == privacy.CUT for st in states)
        self.status.setText(f"{n} réglage(s) coupé(s), {sum(st.level == privacy.OPEN for st in states)} actif(s).")
        back = [st.setting.label for st in states if st.reverted]
        if back:
            self.status.setText(f"⚠ {len(back)} réglage(s) coupé(s) puis réactivé(s), par une mise à jour de Windows ou "
                                f"dans Paramètres : {', '.join(back)}. « Couper » les coupe de nouveau ; « Rétablir » "
                                "les laisse actifs et arrête l'alerte.")
        self.reverted.emit(len(back))
        self._explain()

    def _selected(self) -> list[privacy.State]:
        ids = set(selected_data(self.table))
        return [st for st in self.states if st.setting.id in ids]

    def _cuttable(self) -> list[privacy.State]:
        return [st for st in self._selected() if st.setting.changeable
                and st.level in (privacy.OPEN, privacy.UNKNOWN) and self._allowed(st)]

    def _allowed(self, st: privacy.State) -> bool:
        return self.is_admin or not st.setting.needs_admin

    def _explain(self) -> None:
        sel = self._selected()
        one = sel[0] if len(sel) == 1 else None
        self.btn_cut.setEnabled(bool(self._cuttable()))
        self.btn_restore.setEnabled(any(st.ours and self._allowed(st) for st in sel))
        copilot = one is not None and one.setting.id == privacy.COPILOT
        self.btn_windows.setText("Ouvrir le désinstalleur" if copilot else "Ouvrir dans Paramètres")
        self.btn_windows.setEnabled(one is not None and (copilot or bool(one.setting.uri)))
        if one is None:
            self.detail.setText(f"{len(sel)} réglages sélectionnés." if sel else HINT)
            return
        text = f"<b>{html.escape(one.setting.label)}</b> : {html.escape(one.setting.about)}"
        if one.setting.warning:
            text += f"<br><span style='color:{WARN.name()}'>⚠ {html.escape(one.setting.warning)}</span>"
        if not self._allowed(one):
            text += "<br><i>Nécessite les droits administrateur.</i>"
        self.detail.setText(text)

    # ----------------------------------------------------------------- actions
    def _open(self) -> None:
        sel = self._selected()
        if len(sel) != 1:
            return
        if sel[0].setting.id == privacy.COPILOT:
            self.open_page.emit("store_apps")
        elif sel[0].setting.uri:
            QDesktopServices.openUrl(QUrl(sel[0].setting.uri))

    def _cut(self) -> None:
        chosen = [st.setting for st in self._cuttable()]
        if not chosen:
            return
        msg = "Couper :\n" + "\n".join(f"  • {s.label}" for s in chosen) \
            + "\n\nLes valeurs d'origine sont notées pour pouvoir revenir en arrière."
        for s in chosen:
            if s.warning:
                msg += f"\n\n⚠ {s.label} : {s.warning}"
        if QMessageBox.question(self, "Confidentialité", msg) == QMessageBox.Yes:
            self._run(privacy.cut, chosen)

    def _restore(self) -> None:
        self._run(privacy.restore, [st.setting for st in self._selected() if st.ours and self._allowed(st)])

    def _run(self, fn, chosen: list[privacy.Setting]) -> None:
        self.btn_cut.setEnabled(False); self.btn_restore.setEnabled(False)
        self.status.setText("Modification…")
        workers.start(self, privacy.apply, fn, chosen, on_done=self._after,
                      on_error=lambda m: self.status.setText(f"Erreur : {m}"))

    def _after(self, errors: list[str]) -> None:
        self.refresh()
        if errors:
            QMessageBox.warning(self, "Terminé avec des erreurs", "\n".join(errors))
        else:
            QMessageBox.information(self, "Confidentialité", "C'est fait. Certains réglages ne sont visibles "
                                    "qu'après avoir fermé puis rouvert la session Windows.")
