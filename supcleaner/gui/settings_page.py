"""Onglet Paramètres : suppression sécurisée (20), cookies à conserver (4), thème."""
from __future__ import annotations

import threading

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QPushButton, QSpinBox,
                               QVBoxLayout, QWidget)

from supcleaner.cleaning import engine, winapp2
from supcleaner.cleaning.browsers import cookie_domains, normalize_domain
from supcleaner.gui import workers
from supcleaner import __version__
from supcleaner.core import newversion, taskbar
from supcleaner.core.log import log
from supcleaner.core.config import Settings
from supcleaner.core.paths import data_dir

BY_HAND = ("Faites-le à la main : clic droit sur l'icône de SUpCleaner dans la barre des tâches, puis « Épingler à la "
           "barre des tâches ».")
PIN_WAIT_S = 120                 # temps laissé pour répondre à la question de Windows


class SettingsPage(QWidget):
    theme_changed = Signal(str)
    rules_changed = Signal()
    rules_updated = Signal(object)   # règles relues après la mise à jour automatique de winapp2
    new_version = Signal(str)        # numéro de la version à annoncer

    def __init__(self, settings: Settings, is_admin: bool = False):
        super().__init__()
        self.s = settings
        self.is_admin = is_admin
        self.cancel = threading.Event()      # interrompt le téléchargement d'une mise à jour à la fermeture
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 16)
        t = QLabel("Paramètres"); t.setObjectName("title"); lay.addWidget(t)

        # --- Général
        g = QGroupBox("Général"); f = QFormLayout(g)
        self.theme = QComboBox(); self.theme.addItems(["Sombre", "Clair"])
        self.theme.setCurrentIndex(0 if self.s.theme == "dark" else 1)
        self.theme.currentIndexChanged.connect(self._theme)
        f.addRow("Thème", self.theme)
        self.age = QSpinBox(); self.age.setRange(0, 720); self.age.setSuffix(" h")
        self.age.setValue(self.s.temp_min_age_hours)
        self.age.valueChanged.connect(lambda v: self._set("temp_min_age_hours", v))
        f.addRow("Ignorer les fichiers temporaires plus récents que", self.age)
        lay.addWidget(g)

        # --- Nouvelles versions
        g = QGroupBox("Nouvelles versions de SUpCleaner"); v = QVBoxLayout(g)
        self.upd = QCheckBox("Vérifier au démarrage, une fois par jour au plus")
        self.upd.setToolTip("Question posée à GitHub, sans aucune donnée de ce PC. Rien n'est installé sans votre clic.")
        self.upd.setChecked(self.s.check_new_version)
        self.upd.toggled.connect(lambda on: self._set("check_new_version", on))
        v.addWidget(self.upd)
        row = QHBoxLayout()
        self.upd_status = QLabel(f"Version installée : {__version__}"); self.upd_status.setObjectName("muted")
        self.upd_btn = QPushButton("Vérifier maintenant"); self.upd_btn.clicked.connect(self._version_check)
        row.addWidget(self.upd_status, 1); row.addWidget(self.upd_btn)
        v.addLayout(row)
        lay.addWidget(g)

        # --- Suppression sécurisée
        g = QGroupBox("Suppression sécurisée"); f = QFormLayout(g)
        self.passes = QComboBox()
        self.passes_values = [0, 1, 3, 7]
        self.passes.addItems(["Normale (rapide)", "1 passe", "3 passes (DoD)", "7 passes"])
        self.passes.setCurrentIndex(self.passes_values.index(self.s.secure_passes)
                                    if self.s.secure_passes in self.passes_values else 0)
        self.passes.currentIndexChanged.connect(lambda i: self._set("secure_passes", self.passes_values[i]))
        f.addRow("Mode", self.passes)
        note = QLabel("Sur un SSD, l'écrasement n'est pas garanti (le contrôleur répartit les écritures) "
                      "et use inutilement le disque. Utile surtout sur disque dur ou clé USB.")
        note.setWordWrap(True); note.setObjectName("muted")
        f.addRow(note)
        lay.addWidget(g)

        # --- winapp2.ini
        g = QGroupBox("Règles communautaires winapp2.ini"); v = QVBoxLayout(g)
        self.w2_on = QCheckBox("Afficher les règles winapp2 dans l'onglet Nettoyage (décochées par défaut)")
        self.w2_on.setChecked(self.s.winapp2_enabled)
        self.w2_on.toggled.connect(self._w2_toggle)
        v.addWidget(self.w2_on)
        self.w2_auto = QCheckBox("Les télécharger et les mettre à jour au démarrage, une fois par semaine au plus")
        self.w2_auto.setToolTip("Fichier lu sur GitHub, sans aucune donnée de ce PC. Il est contrôlé avant de remplacer "
                                "l'ancien, et une règle ne peut supprimer ni programme de Windows ni document personnel.")
        self.w2_auto.setChecked(self.s.winapp2_auto)
        self.w2_auto.toggled.connect(lambda on: self._set("winapp2_auto", on))
        v.addWidget(self.w2_auto)
        row = QHBoxLayout()
        self.w2_status = QLabel(); self.w2_status.setObjectName("muted")
        self.w2_btn = QPushButton("Mettre à jour maintenant")
        self.w2_btn.clicked.connect(self._w2_download)
        row.addWidget(self.w2_status, 1); row.addWidget(self.w2_btn)
        v.addLayout(row)
        credit = QLabel('Règles <a href="https://github.com/MoscaDotTo/Winapp2">Winapp2</a> '
                        "© projet Winapp2 et contributeurs, licence CC BY-SA 4.0.")
        credit.setOpenExternalLinks(True); credit.setObjectName("muted")
        v.addWidget(credit)
        self._w2_refresh()
        lay.addWidget(g)

        # --- Cookies à conserver
        g = QGroupBox("Sites où rester connecté"); v = QVBoxLayout(g)
        hint = QLabel("Un cookie garde votre connexion à un site. Le nettoyage des cookies n'est pas coché d'office ; si vous le "
                      "cochez, il vous déconnecte de tous les sites, sauf ceux de cette liste et leurs sous-domaines.")
        hint.setWordWrap(True); hint.setObjectName("muted"); v.addWidget(hint)
        self.wl = QListWidget(); self.wl.addItems(sorted(self.s.cookie_whitelist))
        v.addWidget(self.wl, 1)
        row = QHBoxLayout()
        b_add = QPushButton("Ajouter…"); b_add.clicked.connect(self._add_domain)
        b_pick = QPushButton("Choisir parmi mes cookies…"); b_pick.clicked.connect(self._pick)
        b_del = QPushButton("Retirer"); b_del.clicked.connect(self._remove)
        for b in (b_add, b_pick, b_del):
            row.addWidget(b)
        row.addStretch(); v.addLayout(row)
        lay.addWidget(g, 1)

        # --- Outils
        g = QGroupBox("Outils"); v = QVBoxLayout(g)
        row = QHBoxLayout()
        self.btn_diag = QPushButton("Rapport de diagnostic…")
        self.btn_diag.setToolTip("Analyse complète du nettoyage, état de tous les modules, tests automatiques et erreurs "
                                 "récentes (anonymisé). Ne supprime rien.")
        self.btn_diag.clicked.connect(self._diagnostic)
        b_desk = QPushButton("Créer un raccourci sur le Bureau")
        b_desk.clicked.connect(lambda: self._shortcut("Desktop"))
        b_menu = QPushButton("Ajouter au menu Démarrer")
        b_menu.clicked.connect(lambda: self._shortcut("Programs"))
        self.btn_pin = QPushButton("Ajouter à la barre des tâches")
        self.btn_pin.setToolTip("Windows vous demandera de confirmer")
        self.btn_pin.clicked.connect(self._pin)
        self._pin_request: taskbar.PinRequest | None = None
        self._pin_timer = QTimer(self); self._pin_timer.setInterval(500)
        self._pin_timer.timeout.connect(self._pin_poll)
        for b in (b_desk, b_menu, self.btn_pin):
            row.addWidget(b)
        row.addStretch(); row.addWidget(self.btn_diag); v.addLayout(row)
        self.tools_status = QLabel(); self.tools_status.setObjectName("muted"); self.tools_status.setWordWrap(True)
        v.addWidget(self.tools_status)
        lay.insertWidget(1, g)  # en tête de page, juste sous le titre

        info = QLabel(f"Données de l'application : {data_dir()}\n"
                      "Règles personnalisées : custom_rules.yaml dans ce dossier.")
        info.setObjectName("muted"); info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(info)

    # ---------------------------------------------------------------------
    def check_at_start(self) -> None:
        """Appelé après l'avertissement du premier lancement, où ces questions à GitHub peuvent être refusées."""
        self.w2_auto.setChecked(self.s.winapp2_auto)
        if self.s.winapp2_auto and self.s.winapp2_enabled:
            workers.start(self, engine.refresh_community, on_done=self._w2_updated, show_busy=False)
        self.upd.setChecked(self.s.check_new_version)
        if self.s.check_new_version:
            workers.start(self, newversion.daily, on_done=self._version_found, show_busy=False)

    def _version_found(self, res: newversion.Result) -> None:
        if res.newer:
            self.upd_status.setText(f"Version installée : {__version__}. Version {res.newer} disponible : "
                                    "bouton bleu en haut à gauche.")
            self.new_version.emit(res.newer)

    def _version_check(self) -> None:
        self.upd_btn.setEnabled(False)
        self.upd_status.setText("Vérification en cours…")
        workers.start(self, newversion.check, on_done=self._version_done, on_error=self._version_failed)

    def _version_done(self, res: newversion.Result) -> None:
        self.upd_btn.setEnabled(True)
        self.upd_status.setText(f"Version installée : {__version__}. " + (
            "C'est la plus récente." if res.published else "Aucune version n'est encore publiée sur GitHub."))
        self._version_found(res)

    def _version_failed(self, _msg: str) -> None:
        self.upd_btn.setEnabled(True)
        self.upd_status.setText("Vérification impossible : GitHub ne répond pas. Contrôlez la connexion Internet.")

    def _w2_refresh(self) -> None:
        v = winapp2.version()
        self.w2_status.setText(f"Version installée : {v}" if v else "Pas encore téléchargé.")

    def _w2_toggle(self, on: bool) -> None:
        self._set("winapp2_enabled", on)
        self.rules_changed.emit()

    def _w2_updated(self, rules: list | None) -> None:
        self._w2_refresh()
        if rules is not None:
            self.rules_updated.emit(rules)

    def _w2_download(self) -> None:
        self.w2_btn.setEnabled(False)
        self.w2_status.setText("Téléchargement en cours…")
        workers.start(self, winapp2.download, on_done=self._w2_done, on_error=self._w2_failed)

    def _w2_done(self, res) -> None:
        version, n = res
        self.w2_btn.setEnabled(True)
        self._w2_refresh()
        self.w2_status.setText(self.w2_status.text() + f" ({n} entrées)")
        self.rules_changed.emit()

    def _w2_failed(self, msg: str) -> None:
        self.w2_btn.setEnabled(True)
        self.w2_status.setText(f"Échec du téléchargement : {msg}")

    def _shortcut(self, where: str) -> None:
        from supcleaner.core import shortcut
        try:
            shortcut.create(where)
            self.tools_status.setText("Raccourci créé : il lance SUpCleaner en administrateur, avec son icône.")
        except Exception as e:
            self.tools_status.setText(f"Échec de la création du raccourci : {e}")

    # ----------------------------------------------------------------- barre des tâches
    def _pin(self) -> None:
        """Windows exige un raccourci dans le menu Démarrer : on le crée (ou le met à jour) d'abord."""
        from supcleaner.core import shortcut
        self.btn_pin.setEnabled(False)
        self.tools_status.setText("Préparation du raccourci…")
        # Petite pause ensuite : Windows met un instant à remarquer le nouveau raccourci
        workers.start(self, shortcut.create, "Programs", on_done=lambda _: QTimer.singleShot(1500, self._pin_ask),
                      on_error=self._pin_failed)

    def _pin_ask(self) -> None:
        try:
            self._pin_request = taskbar.PinRequest()
        except (taskbar.Unavailable, OSError, AttributeError) as e:
            self._pin_failed(str(e))
            return
        self.tools_status.setText("Répondez à la question de Windows, en bas de l'écran.")
        self._pin_left = PIN_WAIT_S * 1000 // self._pin_timer.interval()
        self._pin_timer.start()

    def _pin_poll(self) -> None:
        if self._pin_request is None:
            return
        self._pin_left -= 1
        try:
            answer = self._pin_request.poll()
        except OSError as e:
            self._pin_failed(str(e))
            return
        if answer is None and self._pin_left > 0:
            return
        self._pin_end("SUpCleaner est dans la barre des tâches. ✅" if answer else
                      f"SUpCleaner n'a pas été épinglé. {BY_HAND}")

    def _pin_failed(self, msg: str) -> None:
        log.info("Épinglage à la barre des tâches : %s", msg)
        self._pin_end(f"Windows n'a pas permis l'ajout automatique. {BY_HAND}")

    def _pin_end(self, text: str) -> None:
        self._pin_timer.stop()
        if self._pin_request is not None:
            self._pin_request.close()
            self._pin_request = None
        self.btn_pin.setEnabled(True)
        self.tools_status.setText(text)

    def _diagnostic(self) -> None:
        from supcleaner.core import diagnostic
        self.btn_diag.setEnabled(False)
        self.tools_status.setText("Diagnostic en cours (analyse du nettoyage, puis de chaque module : une à deux minutes)…")
        cleaner = getattr(self, "cleaner_page", None)
        workers.start(self, diagnostic.build, self.is_admin, self.s, cleaner, pass_progress=True,
                      on_progress=self.tools_status.setText, on_done=self._diag_done, on_error=self._diag_failed)

    def _diag_done(self, text: str) -> None:
        from datetime import datetime
        from pathlib import Path
        from PySide6.QtWidgets import QApplication, QFileDialog
        self.btn_diag.setEnabled(True)
        QApplication.clipboard().setText(text)
        default = Path.home() / "Documents" / f"SUpCleaner-diagnostic-{datetime.now():%Y%m%d-%H%M}.md"
        path, _ = QFileDialog.getSaveFileName(self, "Enregistrer le diagnostic", str(default), "Markdown (*.md)")
        if path:
            Path(path).write_text(text, encoding="utf-8")
            self.tools_status.setText(f"Diagnostic enregistré ({Path(path).name}) et copié dans le presse-papiers.")
        else:
            self.tools_status.setText("Diagnostic copié dans le presse-papiers.")

    def _diag_failed(self, msg: str) -> None:
        self.btn_diag.setEnabled(True)
        self.tools_status.setText(f"Échec du diagnostic : {msg}")

    def _set(self, key, value) -> None:
        setattr(self.s, key, value)
        self.s.save()

    def _theme(self, i: int) -> None:
        self._set("theme", "dark" if i == 0 else "light")
        self.theme_changed.emit(self.s.theme)

    def _save_wl(self) -> None:
        self.s.cookie_whitelist = sorted({self.wl.item(i).text() for i in range(self.wl.count())})
        self.wl.clear(); self.wl.addItems(self.s.cookie_whitelist)
        self.s.save()

    def _add_domain(self) -> None:
        text, ok = QInputDialog.getText(self, "Ajouter un domaine", "Domaine (ex. : impots.gouv.fr)")
        if ok and normalize_domain(text):
            self.wl.addItem(normalize_domain(text))
            self._save_wl()

    def _remove(self) -> None:
        for it in self.wl.selectedItems():
            self.wl.takeItem(self.wl.row(it))
        self._save_wl()

    def _pick(self) -> None:
        dlg = CookiePicker(self, set(self.s.cookie_whitelist))
        if dlg.exec():
            for d in dlg.selected():
                self.wl.addItem(d)
            self._save_wl()


class CookiePicker(QDialog):
    """Liste les domaines présents dans les cookies de tous les navigateurs."""

    def __init__(self, parent, already: set[str]):
        super().__init__(parent)
        self.setWindowTitle("Domaines présents dans vos cookies")
        self.resize(460, 520)
        v = QVBoxLayout(self)
        self.filter = QLineEdit(); self.filter.setPlaceholderText("Filtrer…")
        v.addWidget(self.filter)
        self.list = QListWidget(); v.addWidget(self.list, 1)
        for dom, n in cookie_domains().items():
            if dom in already:
                continue
            it = QListWidgetItem(f"{dom}  ({n})")
            it.setData(Qt.UserRole, dom)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked)
            self.list.addItem(it)
        if not self.list.count():
            self.list.addItem("Aucun cookie trouvé.")
        self.filter.textChanged.connect(self._filter)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def _filter(self, txt: str) -> None:
        for i in range(self.list.count()):
            it = self.list.item(i)
            it.setHidden(txt.lower() not in it.text().lower())

    def selected(self) -> list[str]:
        return [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())
                if self.list.item(i).data(Qt.UserRole) and self.list.item(i).checkState() == Qt.Checked]
