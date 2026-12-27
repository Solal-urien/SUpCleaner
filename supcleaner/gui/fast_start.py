"""Démarrage rapide : question et changement, communs aux pages Démarrage et Bilan de santé."""
from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QLabel, QMessageBox, QPushButton, QWidget

from supcleaner import health
from supcleaner.system import faststart


def ask_and_set(owner: QWidget, on: bool) -> faststart.FastStart | None:
    """Renvoie le nouvel état, ou None si rien n'a changé."""
    text = ("Activer le démarrage rapide ?\n\nL'allumage sera plus rapide, mais « Arrêter » ne fermera plus "
            "complètement Windows : cliquez sur « Redémarrer » au moins une fois par semaine." if on else
            "Désactiver le démarrage rapide ?\n\n« Arrêter » fermera complètement Windows. L'allumage sera un peu "
            "plus long. La veille prolongée n'est pas modifiée.")
    if QMessageBox.question(owner, "Démarrage rapide", text) != QMessageBox.Yes:
        return None
    try:
        return faststart.set_enabled(on)
    except (OSError, RuntimeError) as e:
        QMessageBox.warning(owner, "Démarrage rapide", f"Changement impossible : {e}")
        return None


class FastStartBar(QWidget):
    """Ligne « Démarrage rapide de Windows : activé [Désactiver] »."""

    def __init__(self, is_admin: bool):
        super().__init__()
        self.is_admin = is_admin
        row = QHBoxLayout(self); row.setContentsMargins(0, 0, 0, 0)
        self.label = QLabel(); self.button = QPushButton()
        self.button.clicked.connect(self._toggle)
        row.addWidget(self.label); row.addWidget(self.button); row.addStretch()
        self.refresh()

    def refresh(self) -> None:
        check = health.fast_check(faststart.status())
        self.on = check.fix == "fast_off"
        self.label.setText(f"Démarrage rapide de Windows : <b>{check.value}</b>")
        self.setToolTip(check.about)
        self.button.setText("Désactiver le démarrage rapide" if self.on else "Activer le démarrage rapide")
        self.button.setVisible(bool(check.fix))
        self.button.setEnabled(self.is_admin)
        self.button.setToolTip("" if self.is_admin else "Nécessite les droits administrateur")

    def _toggle(self) -> None:
        if ask_and_set(self, not self.on) is not None:
            self.refresh()
