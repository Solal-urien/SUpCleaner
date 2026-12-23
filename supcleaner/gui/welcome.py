"""Avertissement affiché une seule fois, au premier lancement."""
from __future__ import annotations

from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QLabel, QVBoxLayout, QWidget

from supcleaner.core.config import Settings

TEXT = """
<p>SUpCleaner <b>supprime des fichiers</b> et <b>modifie des réglages de Windows</b>.
Rien ne se fait sans votre demande, mais quelques précautions évitent les mauvaises surprises :</p>
<ul>
<li>{simulation}</li>
<li><b>Créez un point de restauration</b> (page du même nom) avant une grosse modification. Il permet de
revenir en arrière pour Windows, mais ne sauvegarde pas vos documents.</li>
<li><b>Lisez ce qui est coché</b> : certaines règles effacent des mots de passe enregistrés, des cookies
ou un historique. Dans le doute, laissez la case vide.</li>
</ul>
<p>Logiciel gratuit, fourni sans garantie (licence MIT).</p>
"""
SIM_ON = ("<b>Le mode simulation est activé</b> : un nettoyage montre ce qui serait supprimé, sans rien effacer. "
          "Il ne concerne que la page Nettoyage.")
SIM_OFF = "<b>Le mode simulation est désactivé</b> : un nettoyage efface réellement les fichiers."


class WelcomeDialog(QDialog):
    def __init__(self, settings: Settings, parent: QWidget | None = None):
        super().__init__(parent)
        self.s = settings
        self.setWindowTitle("Avant de commencer")
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self); lay.setContentsMargins(24, 20, 24, 16); lay.setSpacing(12)
        title = QLabel("Bienvenue dans SUpCleaner"); title.setObjectName("title"); lay.addWidget(title)
        text = QLabel(TEXT.format(simulation=SIM_ON if settings.simulation else SIM_OFF))
        text.setWordWrap(True); lay.addWidget(text)
        self.updates = QCheckBox("M'avertir quand une nouvelle version de SUpCleaner existe")
        self.updates.setChecked(settings.check_new_version); lay.addWidget(self.updates)
        note = QLabel("Une question par jour à GitHub, sans aucune donnée de ce PC (GitHub voit l'adresse IP, comme "
                      "pour toute visite). Rien n'est installé sans votre clic. Modifiable dans Paramètres.")
        note.setWordWrap(True); note.setObjectName("muted"); lay.addWidget(note)
        box = QDialogButtonBox()
        ok = box.addButton("J'ai compris", QDialogButtonBox.AcceptRole); ok.setObjectName("primary")
        box.addButton("Quitter", QDialogButtonBox.RejectRole)
        box.accepted.connect(self.accept); box.rejected.connect(self.reject)
        lay.addWidget(box)

    def accept(self) -> None:
        self.s.check_new_version = self.updates.isChecked()
        self.s.welcomed = True
        self.s.save()
        super().accept()
