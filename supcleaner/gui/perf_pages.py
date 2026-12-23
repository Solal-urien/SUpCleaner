"""Pages de la phase 5 : mise en veille des programmes et mode jeu."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (QCheckBox, QHBoxLayout, QLabel, QMessageBox, QPushButton,
                               QVBoxLayout)

from supcleaner.core.models import human_size
from supcleaner.gui import workers
from supcleaner.gui.common import (GOOD, MUTED, WARN, LazyPage, check_cell, checked_data, fill_row, make_table,
                                page_header, selected_data)
from supcleaner.perf import gamemode as gm
from supcleaner.perf import optimizer as opt




# ------------------------------------------------------------------ Mise en veille des programmes
class PerformancePage(LazyPage):
    def __init__(self, is_admin: bool):
        super().__init__()
        self.is_admin = is_admin
        self.groups: list[opt.AppGroup] = []
        lay = QVBoxLayout(self); lay.setContentsMargins(24, 20, 24, 16)
        lay.addWidget(page_header(
            "Mise en veille des programmes",
            "Beaucoup de programmes tournent en permanence en arrière-plan (mises à jour, synchronisation, "
            "assistants) même quand on ne s'en sert pas. Mettre un programme en veille coupe tout ce qu'il "
            "lance tout seul : entrées de démarrage, tâches planifiées, services, processus sans fenêtre. "
            "Il reste installé et s'ouvre normalement si vous le lancez vous-même. « Réveiller » remet "
            "exactement l'état d'avant."))
        self.table = make_table(["Programme", "Éditeur", "État", "Au démarrage", "En arrière-plan",
                                 "Mémoire", "Processeur", "Remarque"], stretch_col=7)
        lay.addWidget(self.table, 1)
        self.status = QLabel(); self.status.setObjectName("muted"); self.status.setWordWrap(True)
        lay.addWidget(self.status)
        row = QHBoxLayout()
        b = QPushButton("Actualiser"); b.clicked.connect(self.refresh); row.addWidget(b)
        row.addStretch()
        self.btn_wake = QPushButton("Réveiller"); self.btn_wake.clicked.connect(self._wake)
        self.btn_sleep = QPushButton("Mettre en veille"); self.btn_sleep.setObjectName("primary")
        self.btn_sleep.clicked.connect(self._sleep)
        row.addWidget(self.btn_wake); row.addWidget(self.btn_sleep)
        lay.addLayout(row)
        if not is_admin:
            for btn in (self.btn_sleep, self.btn_wake):
                btn.setEnabled(False); btn.setToolTip("Nécessite les droits administrateur (services, tâches)")

    def refresh(self) -> None:
        self.status.setText("Recherche des programmes actifs en arrière-plan (quelques secondes)…")
        workers.start(self, opt.collect, on_done=self._fill,
                      on_error=lambda m: self.status.setText(f"Erreur : {m}"))

    def _fill(self, groups: list[opt.AppGroup]) -> None:
        self.groups = groups
        t = self.table
        t.setSortingEnabled(False); t.setRowCount(len(groups))
        for r, g in enumerate(groups):
            state = ("En veille", 0, MUTED) if g.sleeping else ("Actif", 1, GOOD)
            kinds = sorted({i.kind for i in g.items})
            note = "⚠ Matériel ou sécurité : peut couper une fonction (son, pavé tactile, touches, antivirus)" \
                if g.caution else ("Fenêtre ouverte : sera laissée ouverte" if g.foreground else "")
            fill_row(t, r, [g.name, g.publisher, state,
                            (f"{len(g.items)} ({', '.join(kinds)})" if g.items else "", len(g.items)),
                            (f"{len(g.procs)} processus" if g.procs else "", len(g.procs)),
                            (human_size(g.ram) if g.ram else "", g.ram),
                            (f"{g.cpu:.1f} %" if g.procs else "", g.cpu),
                            (note, note, WARN if g.caution else None)],
                     data=g.key, color=MUTED if g.sleeping else None)
        t.setSortingEnabled(True); t.sortItems(5, Qt.DescendingOrder); t.resizeColumnsToContents()
        n = sum(1 for g in groups if g.sleeping)
        total = sum(g.ram for g in groups if not g.sleeping)
        self.status.setText(f"{len(groups)} programme(s) ; {n} en veille. Mémoire utilisée en arrière-plan par "
                            f"les programmes actifs : {human_size(total)}.")

    def _selected(self) -> list[opt.AppGroup]:
        keys = set(selected_data(self.table))
        return [g for g in self.groups if g.key in keys]

    def _sleep(self) -> None:
        sel = [g for g in self._selected() if not g.sleeping or g.items or g.procs]
        if not sel:
            self.status.setText("Sélectionnez un ou plusieurs programmes.")
            return
        caution = [g.name for g in sel if g.caution]
        msg = ("Mettre en veille : " + ", ".join(g.name for g in sel) + " ?\n\nLeurs éléments de démarrage, "
               "tâches et services seront désactivés et leurs processus d'arrière-plan fermés. Tout est noté "
               "pour pouvoir les réveiller.")
        only_procs = [g.name for g in sel if not g.items]
        if only_procs:
            msg += ("\n\n" + ", ".join(only_procs) + " : rien ne le lance au démarrage depuis ce programme ; "
                    "ses processus seront seulement fermés et pourront revenir (lancés par Windows ou par "
                    "un autre programme).")
        if caution:
            msg += ("\n\n⚠ " + ", ".join(caution) + " : composant matériel ou de sécurité. La veille peut couper "
                    "le son, le pavé tactile, des touches de fonction ou la protection antivirus.")
        if QMessageBox.question(self, "Mise en veille", msg) != QMessageBox.Yes:
            return
        self.status.setText("Mise en veille…")

        def run():
            return [e for g in sel for e in opt.sleep(g)]
        workers.start(self, run, on_done=self._after, on_error=lambda m: self.status.setText(f"Erreur : {m}"))

    def _wake(self) -> None:
        sel = [g for g in self._selected() if g.sleeping]
        if not sel:
            self.status.setText("Sélectionnez un programme « En veille ».")
            return
        self.status.setText("Réveil…")

        def run():
            return [e for g in sel for e in opt.wake(g.key)]
        workers.start(self, run, on_done=self._after, on_error=lambda m: self.status.setText(f"Erreur : {m}"))

    def _after(self, errors: list[str]) -> None:
        self.refresh()
        if errors:
            QMessageBox.warning(self, "Terminé avec des erreurs", "\n".join(errors[:20]))


# ------------------------------------------------------------------ Mode jeu
class GameModePage(LazyPage):
    def __init__(self):
        super().__init__()
        self.procs = []
        lay = QVBoxLayout(self); lay.setContentsMargins(24, 20, 24, 16)
        lay.addWidget(page_header(
            "Mode jeu",
            "Pendant une partie, suspend les programmes d'arrière-plan cochés : ils sont figés (plus de "
            "processeur, de disque ni de réseau) et reprennent exactement où ils en étaient à la fin. "
            "Passe aussi en mode d'alimentation « Performances élevées » s'il existe. Les programmes "
            "conseillés (mises à jour, synchronisation) sont cochés d'office ; les lanceurs de jeux, "
            "Discord et la musique ne le sont jamais. Fermer SUpCleaner arrête le mode jeu."))
        self.info = QLabel(); self.info.setWordWrap(True); lay.addWidget(self.info)
        self.table = make_table(["", "Processus", "Fenêtre", "Mémoire", "Processeur", "Remarque"], stretch_col=5)
        lay.addWidget(self.table, 1)
        self.status = QLabel(); self.status.setObjectName("muted"); self.status.setWordWrap(True)
        lay.addWidget(self.status)
        row = QHBoxLayout()
        b = QPushButton("Actualiser"); b.clicked.connect(self.refresh); row.addWidget(b)
        b = QPushButton("Réglages de jeu de Windows")
        b.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("ms-settings:gaming-gamemode"))); row.addWidget(b)
        self.chk_power = QCheckBox("Changer le mode d'alimentation"); self.chk_power.setChecked(True)
        row.addWidget(self.chk_power)
        row.addStretch()
        self.btn = QPushButton(); self.btn.clicked.connect(self._toggle); row.addWidget(self.btn)
        lay.addLayout(row)
        self._update_button()

    def _update_button(self) -> None:
        on = gm.is_active()
        self.btn.setText("Arrêter le mode jeu" if on else "Activer le mode jeu")
        self.btn.setObjectName("danger" if on else "primary")
        self.btn.style().unpolish(self.btn); self.btn.style().polish(self.btn)
        self.table.setEnabled(not on)

    def refresh(self) -> None:
        self.status.setText("Lecture des processus…")
        from supcleaner.perf.processes import list_user_processes

        def run():
            return list_user_processes(), gm.windows_game_mode()
        workers.start(self, run, on_done=self._fill, on_error=lambda m: self.status.setText(f"Erreur : {m}"))

    def _fill(self, res) -> None:
        procs, win_gm = res
        self.procs = sorted(procs, key=lambda p: (not gm.suggested(p), p.has_window, -p.rss))
        state = gm.load_state()
        t = self.table
        t.setSortingEnabled(False); t.setRowCount(len(self.procs))
        for r, p in enumerate(self.procs):
            ok, why = gm.can_suspend(p)
            fill_row(t, r, ["", p.name, "oui" if p.has_window else "", (human_size(p.rss), p.rss),
                            (f"{p.cpu:.1f} %", p.cpu), (why or os.path.dirname(p.exe), why)],
                     data=p, color=MUTED if not ok else None)
            check_cell(t, r, p, checked=gm.suggested(p), enabled=ok)
        t.setSortingEnabled(True); t.resizeColumnsToContents()
        parts = ["Mode Jeu de Windows : " + {True: "activé ✅", False: "désactivé (à activer dans les réglages)",
                                             None: "état inconnu"}[win_gm]]
        if state:
            parts.append(f"Mode jeu SUpCleaner actif depuis {state.get('at', '?')[11:16]} : "
                         f"{len(state.get('procs', []))} processus suspendu(s).")
        self.info.setText(" ".join(parts))
        n = len(checked_data(self.table))
        self.status.setText(f"{len(self.procs)} processus de programmes installés ; {n} coché(s).")
        self._update_button()

    def _toggle(self) -> None:
        if gm.is_active():
            errors = gm.stop()
            self.status.setText("Mode jeu arrêté : programmes repris" + (f" ({len(errors)} erreur(s))." if errors else "."))
            self.refresh()
            return
        chosen = checked_data(self.table)
        errors, power = gm.start(chosen, use_power_plan=self.chk_power.isChecked())
        self.status.setText(f"Mode jeu actif : {len(chosen) - len(errors)} processus suspendu(s). {power}"
                            + (f" Erreurs : {'; '.join(errors[:3])}" if errors else ""))
        self._update_button()
