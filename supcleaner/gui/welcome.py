"""Avertissement affiché une seule fois, au premier lancement."""
from __future__ import annotations

from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QLabel, QVBoxLayout, QWidget

from supcleaner.core.config import Settings

TEXT = """
<p>SUpCleaner <b>supprime des fichiers</b> et <b>modifie des réglages de Windows</b>.
Rien ne se fait sans votre demande, mais quelques précautions évitent les mauvaises surprises :</p>
<ul>
<li><b>Dans Nettoyage, « Analyser » ne supprime rien</b> : l'analyse montre ce qui peut être libéré. Seul
« Nettoyer » supprime, après confirmation.</li>
<li><b>Créez un point de restauration</b> (page du même nom) avant une grosse modification. Il permet de
revenir en arrière pour Windows, mais ne sauvegarde pas vos documents.</li>
<li><b>Lisez ce qui est coché</b> : certaines règles effacent des mots de passe enregistrés, des cookies
ou un historique. Dans le doute, laissez la case vide.</li>
</ul>
<p>Logiciel gratuit, fourni sans garantie (licence MIT).</p>
"""


class WelcomeDialog(QDialog):
    def __init__(self, settings: Settings, parent: QWidget | None = None):
        super().__init__(parent)
        self.s = settings
        self.setWindowTitle("Avant de commencer")
        self.setMinimumWidth(660)
        lay = QVBoxLayout(self); lay.setContentsMargins(24, 20, 24, 16); lay.setSpacing(12)
        title = QLabel("Bienvenue dans SUpCleaner"); title.setObjectName("title"); lay.addWidget(title)
        text = QLabel(TEXT)
        text.setWordWrap(True); lay.addWidget(text)
        self.updates = QCheckBox("M'avertir quand une nouvelle version de SUpCleaner existe")
        self.updates.setChecked(settings.check_new_version); lay.addWidget(self.updates)
        self.rules = QCheckBox("Télécharger les règles de nettoyage communautaires (winapp2)")
        self.rules.setToolTip("Elles ajoutent des milliers de logiciels à la page Nettoyage. Aucune n'est cochée d'office.")
        self.rules.setChecked(settings.winapp2_auto); lay.addWidget(self.rules)
        note = QLabel("SUpCleaner interroge GitHub une fois par jour pour sa version et une fois par semaine pour les règles, "
                      "sans aucune donnée de ce PC (GitHub voit l'adresse IP, comme pour toute visite). Aucun programme "
                      "n'est installé sans votre clic. Modifiable dans Paramètres.")
        note.setWordWrap(True); note.setObjectName("muted"); lay.addWidget(note)
        box = QDialogButtonBox()
        ok = box.addButton("J'ai compris", QDialogButtonBox.AcceptRole); ok.setObjectName("primary")
        box.addButton("Quitter", QDialogButtonBox.RejectRole)
        box.accepted.connect(self.accept); box.rejected.connect(self.reject)
        lay.addWidget(box)

    def accept(self) -> None:
        self.s.check_new_version = self.updates.isChecked()
        self.s.winapp2_auto = self.rules.isChecked()
        self.s.welcomed = True
        self.s.save()
        super().accept()
