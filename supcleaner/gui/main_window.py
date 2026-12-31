"""Fenêtre principale : navigation latérale + pages."""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QByteArray, Qt, Slot
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QScrollArea, QLineEdit, QListWidget, QListWidgetItem,
                               QMainWindow, QMessageBox, QProgressBar, QPushButton, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)

from supcleaner import APP_NAME, __version__, privacy
from supcleaner.core import newversion, updater
from supcleaner.core.admin import relaunch_as_admin
from supcleaner.core.config import Settings
from supcleaner.core.history import History
from supcleaner.gui.common import LazyPage, TabbedPage
from supcleaner.gui.pagefilter import PageFilter
from supcleaner.gui.cleaner_page import CleanerPage
from supcleaner.gui.disk_page import DiskPage
from supcleaner.gui.duplicates_page import DuplicatesPage
from supcleaner.gui.extensions_page import ExtensionsPage
from supcleaner.gui.health_page import HealthPage
from supcleaner.gui.startup_page import StartupPage
from supcleaner.gui.orphans_page import OrphansPage
from supcleaner.gui.updates_pages import DriversPage, SoftwarePage
from supcleaner.gui.perf_pages import GameModePage, PerformancePage
from supcleaner.gui.privacy_page import PrivacyPage
from supcleaner.gui.system_pages import HardwarePage, OptimizePage, RestorePage, WipePage
from supcleaner.gui.uninstall_page import UninstallPage
from supcleaner.gui.history_page import HistoryPage
from supcleaner.gui.settings_page import SettingsPage
from supcleaner.gui import theme, workers
from supcleaner.gui.welcome import WelcomeDialog
from supcleaner.gui.workers import activity, busy, running, wait_all
from supcleaner.uninstaller import Program

PRIVACY = "🕵  Confidentialité"


class MainWindow(QMainWindow):
    def __init__(self, is_admin: bool):
        super().__init__()
        self.settings = Settings.load()
        self.history = History()
        self.setWindowTitle(f"{APP_NAME} {__version__}" + ("  [Administrateur]" if is_admin else ""))
        self.resize(1100, 720)

        central = QWidget(); h = QHBoxLayout(central)
        h.setContentsMargins(0, 0, 0, 0); h.setSpacing(0)
        self.nav = QListWidget(); self.nav.setObjectName("nav"); self.nav.setFixedWidth(250)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.stack = QStackedWidget()
        # Barre commune : défile tant que la page affichée travaille. Sa place reste réservée quand elle
        # est cachée, pour que la page ne saute pas à chaque lecture.
        self.busy_bar = QProgressBar(); self.busy_bar.setRange(0, 0); self.busy_bar.setTextVisible(False)
        self.busy_bar.setFixedHeight(8)
        keep = self.busy_bar.sizePolicy(); keep.setRetainSizeWhenHidden(True); self.busy_bar.setSizePolicy(keep)
        self.busy_bar.hide()
        body = QVBoxLayout(); body.setContentsMargins(0, 0, 0, 8); body.setSpacing(0)
        line = QHBoxLayout(); line.setContentsMargins(24, 0, 24, 0); line.addWidget(self.busy_bar)
        body.addWidget(self.stack, 1); body.addLayout(line)
        # Mise à jour : en haut à gauche, visible quelle que soit la taille de la fenêtre
        self.btn_version = QPushButton(); self.btn_version.setObjectName("primary"); self.btn_version.hide()
        self.btn_version.clicked.connect(self._update)
        # Largeur imposée par le menu, jamais par le texte : une grande police ne pousse pas la fenêtre
        self.btn_version.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        side = QVBoxLayout(); side.setSpacing(0)
        top = QVBoxLayout(); top.setContentsMargins(8, 8, 8, 0); top.addWidget(self.btn_version)
        side.addLayout(top); side.addWidget(self.nav, 1)
        h.addLayout(side); h.addLayout(body, 1)
        self.setCentralWidget(central)

        self.cleaner = CleanerPage(self.settings, self.history, is_admin)
        self.hist = HistoryPage(self.history)
        self.prefs = SettingsPage(self.settings, is_admin)
        self.prefs.cleaner_page = self.cleaner
        self.cleaner.cleaned.connect(self.hist.refresh)
        self.prefs.theme_changed.connect(lambda t: theme.apply(QApplication.instance(), t))
        self.prefs.rules_changed.connect(lambda: self.cleaner.reload_rules())
        self.prefs.rules_updated.connect(self.cleaner.offer_rules)

        self.startup = StartupPage(is_admin)
        self.extensions = ExtensionsPage()
        self.uninstall = UninstallPage(self.history, is_admin)
        self.uninstall.changed.connect(self.hist.refresh)
        self.disk = DiskPage(self.history)
        self.dups = DuplicatesPage(self.history)
        self.health = HealthPage(is_admin)
        self._add("🩺  Bilan de santé", self.health)
        self._add("🧹  Nettoyage", self.cleaner)
        self.privacy = PrivacyPage(is_admin)
        self._add(PRIVACY, self.privacy)
        self._privacy_item = self.nav.item(self.nav.count() - 1)
        self.privacy.reverted.connect(self._show_reverted)
        try:
            self._show_reverted(len(privacy.reverted()))
        except (OSError, RuntimeError):
            pass                     # la page Confidentialité affichera l'erreur
        self._add("🚀  Démarrage et services", self.startup)
        self._add("🧩  Extensions", self.extensions)
        self._add("📦  Désinstalleur", self.uninstall)
        self.orphans = OrphansPage(self.history)
        self._add("🗂  Restes de logiciels", self.orphans)
        self.optimize = OptimizePage(is_admin)
        self.wipe = WipePage(is_admin)
        self._add("💽  Disque", TabbedPage("Disque", [
            ("Espace occupé", self.disk), ("Optimisation", self.optimize), ("Effacement de l'espace libre", self.wipe)]))
        self._add("👯  Doublons", self.dups)
        self.perf = PerformancePage(is_admin)
        self.game = GameModePage()
        self._add("💤  Performances", TabbedPage("Performances", [
            ("Mise en veille des programmes", self.perf), ("Mode jeu", self.game)]))
        self.software = SoftwarePage(is_admin)
        self.software.uninstall_asked.connect(self._show_program)
        self.drivers = DriversPage(is_admin)
        self._add("⬆  Mises à jour des logiciels", self.software)
        self._add("🔌  Pilotes", self.drivers)
        self.restore = RestorePage(is_admin)
        self.hardware = HardwarePage()
        self._add("🛟  Points de restauration", self.restore)
        self._add("🖥  Matériel", self.hardware)
        self._add("🕘  Historique", self.hist)
        scroll = QScrollArea(); scroll.setWidget(self.prefs); scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        self._add("⚙  Paramètres", scroll)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.pages = {"cleaner": self.cleaner, "startup": self.startup, "software": self.software,
                      "drivers": self.drivers, "restore": self.restore, "hardware": self.hardware,
                      "perf": self.perf, "disk": self.disk, "store_apps": self.uninstall, "privacy": self.privacy}
        self.health.open_page.connect(self.show_page)
        self.privacy.open_page.connect(self.show_page)
        # Recherche commune, en haut à droite : filtre la page affichée, chaque page garde son texte
        self.filters: dict[QWidget, PageFilter] = {}
        for i in range(self.stack.count()):
            w = self.stack.widget(i)
            if isinstance(w, TabbedPage):
                self.filters.update((p, PageFilter(p)) for t in range(w.tabs.count()) if (p := w.tabs.widget(t)) is not None)
                w.tabs.currentChanged.connect(self._page_changed)
            elif w is not None:
                self.filters[w] = PageFilter(w)
        self.filters[scroll].supported = False           # Paramètres : pas de liste
        self.search = QLineEdit(central); self.search.setFixedWidth(260)
        self.search.setPlaceholderText("Filtrer cette page (Ctrl+F)"); self.search.setClearButtonEnabled(True)
        self.search.setToolTip("Majuscules et accents ignorés. Les actions ne portent que sur les lignes "
                               "visibles, sauf dans Nettoyage où les règles masquées gardent leur case.")
        self.search.textChanged.connect(lambda t: self.filters[self._shown_page()].set(t))
        self.stack.currentChanged.connect(self._page_changed)
        QShortcut(QKeySequence.Find, self, self._focus_search)
        QShortcut(QKeySequence(Qt.Key_F5), self, self._reload_page)
        activity.changed.connect(self._update_busy)
        self.nav.setCurrentRow(0)
        self._page_changed()

        sb = self.statusBar()
        self._recover_game_mode(sb)
        if is_admin:
            sb.showMessage("Exécuté en administrateur : toutes les règles sont disponibles.")
        else:
            sb.showMessage("Mode utilisateur : certaines règles système sont désactivées.")
            b = QPushButton("Relancer en administrateur")
            b.clicked.connect(self._elevate)
            sb.addPermanentWidget(b)
        self._version = ""
        self._staging: Path | None = None        # nouvelle version prête à être installée
        self.prefs.new_version.connect(self._announce)

    def reveal(self) -> None:
        """Affiche la fenêtre comme elle a été laissée ; en plein écran la première fois."""
        saved = QByteArray.fromBase64(self.settings.window.encode("ascii", errors="ignore"))
        if saved.isEmpty() or not self.restoreGeometry(saved):       # Qt ramène la fenêtre dans l'écran
            self.setWindowState(Qt.WindowMaximized)
        self.show()

    def start(self) -> bool:
        """Après l'affichage : avertissement au premier lancement, puis nouvelle version. False : quitter."""
        if not self.settings.welcomed and WelcomeDialog(self.settings, self).exec() != WelcomeDialog.Accepted:
            return False
        if updater.UPDATED in sys.argv:
            self.statusBar().showMessage(f"SUpCleaner a été mis à jour : version {__version__}.")
        elif updater.FAILED in sys.argv:
            QMessageBox.warning(self, "Mise à jour", "La mise à jour n'a pas pu être installée : la version "
                                f"{__version__} a été conservée. Fermez les autres fenêtres de SUpCleaner et les "
                                "outils qu'il a ouverts, puis réessayez.")
        self.prefs.check_at_start()
        return True

    def _announce(self, version: str) -> None:
        self._version = version
        if self._staging is None:
            self.btn_version.setText(self._version_label())
        self.btn_version.show()

    def _version_label(self) -> str:
        """Le bouton dit ce qu'il fait : installer (exécutable) ou ouvrir la page (sources)."""
        if updater.app_folder() is None:
            return f"Version {self._version} disponible"
        return f"Mettre à jour ({self._version})"

    # ----------------------------------------------------------------- mise à jour de SUpCleaner
    def _update(self) -> None:
        folder = updater.app_folder()
        if folder is None:                       # lancé depuis les sources : rien à remplacer
            newversion.open_page(self._version)
        elif self._staging is not None:
            self._install_update()
        elif reason := updater.refusal(folder):
            QMessageBox.information(self, "Mise à jour", f"Mise à jour automatique impossible : {reason}.\n\n"
                                    "La page de téléchargement va s'ouvrir.")
            newversion.open_page(self._version)
        else:
            self._ask_update(folder)

    def _ask_update(self, folder: Path) -> None:
        box = QMessageBox(QMessageBox.Question, "Mise à jour",
                          f"Installer la version {self._version} de SUpCleaner (version actuelle : {__version__}) ?\n\n"
                          "Elle est téléchargée depuis GitHub (environ 60 Mo), sa signature est vérifiée, puis elle est essayée. SUpCleaner se "
                          "ferme alors et se rouvre. Vos réglages et votre historique sont conservés.", parent=self)
        go = box.addButton("Mettre à jour", QMessageBox.AcceptRole)
        notes = box.addButton("Voir les nouveautés", QMessageBox.ActionRole)
        box.addButton("Annuler", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is notes:
            newversion.open_page(self._version)
        elif box.clickedButton() is go:
            self.btn_version.setEnabled(False)
            workers.start(self.prefs, updater.prepare, self._version, folder, self.prefs.cancel, pass_progress=True,
                          show_busy=False, on_progress=self.btn_version.setText, on_done=self._update_ready,
                          on_error=self._update_failed)

    def _update_ready(self, staging: Path) -> None:
        self._staging = staging
        self.btn_version.setEnabled(True)
        self.btn_version.setText("Terminer la mise à jour")
        if not self._working():
            self._install_update()

    def _update_failed(self, msg: str) -> None:
        self.btn_version.setEnabled(True)
        self.btn_version.setText(self._version_label())
        QMessageBox.warning(self, "Mise à jour", f"Mise à jour impossible : {msg}.\n\nRien n'a été modifié.")

    def _working(self) -> bool:
        return self.health.repairing or self.software.upgrading or any(busy(p) for p in self._working_pages())

    def _install_update(self) -> None:
        if self._working():
            QMessageBox.information(self, "Mise à jour", "Une tâche est en cours. Attendez sa fin, puis cliquez de "
                                    "nouveau sur ce bouton.")
        elif self._staging is not None:
            try:
                updater.hand_over(self._staging)     # elle attend la fermeture de cette fenêtre
            except OSError as e:
                self._staging = None
                self._update_failed(str(e))
            else:
                self.close()

    def _add(self, label: str, page: QWidget) -> QListWidgetItem:
        it = QListWidgetItem(label)
        self.nav.addItem(it)
        self.stack.addWidget(page)
        return it

    def _shown_page(self) -> QWidget:
        """Page affichée : celle de l'onglet ouvert quand une entrée du menu en réunit plusieurs."""
        page = self.stack.currentWidget()
        if isinstance(page, TabbedPage):
            page = page.tabs.currentWidget()
        if page is None:
            raise RuntimeError("aucune page affichée")
        return page

    def _open(self, page: QWidget) -> None:
        for i in range(self.stack.count()):
            w = self.stack.widget(i)
            if w is not None and (w is page or w.isAncestorOf(page)):
                if isinstance(w, TabbedPage):
                    w.tabs.setCurrentWidget(page)
                self.nav.setCurrentRow(i)

    def _page_changed(self, *_: object) -> None:
        f = self.filters[self._shown_page()]
        self.search.setText(f.text)      # même texte que le filtre de la page : rien n'est recalculé
        self.search.setVisible(f.supported)
        self._update_busy()

    @Slot()
    def _update_busy(self) -> None:
        shown = self._shown_page()               # Paramètres est placée dans une zone de défilement
        self.busy_bar.setVisible(any(busy(p) for p in self._working_pages() if p is shown or shown.isAncestorOf(p)))

    def _focus_search(self) -> None:
        if self.search.isVisible():
            self.search.setFocus(); self.search.selectAll()

    def _reload_page(self) -> None:
        """F5 : relit la page affichée, si elle se remplit seule et n'est pas déjà occupée."""
        page = self._shown_page()
        button = getattr(page, "btn_scan", None) or getattr(page, "btn_refresh", None)
        if isinstance(page, LazyPage) and (button is None or button.isEnabled()):
            page.refresh()

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self.search.move(self.centralWidget().width() - self.search.width() - 24, 18)
        self.search.raise_()

    def _show_reverted(self, n: int) -> None:
        """Le menu signale les réglages coupés par SUpCleaner que Windows a réactivés."""
        self._privacy_item.setText(PRIVACY + (f"  ⚠ {n}" if n else ""))
        self._privacy_item.setToolTip(f"{n} réglage(s) réactivé(s) depuis" if n else "")

    def _show_program(self, p: Program) -> None:
        self.uninstall.reveal(p)
        self._open(self.uninstall)

    def show_page(self, key: str) -> None:
        page = self.pages.get(key)
        if key == "store_apps":
            self.uninstall.tabs.setCurrentWidget(self.uninstall.t_apps)
        if page is not None:
            self._open(page)

    def closeEvent(self, ev) -> None:
        if self.health.repairing and QMessageBox.question(
                self, "Réparation en cours",
                "DISM ou SFC est en train de réparer Windows. En fermant SUpCleaner, l'outil continue seul jusqu'au "
                "bout, mais vous ne verrez pas le résultat. Fermer quand même ?") != QMessageBox.Yes:
            ev.ignore()
            return
        if self.software.upgrading and QMessageBox.question(
                self, "Mise à jour en cours",
                "Un logiciel est en train d'être mis à jour. Fermer SUpCleaner interrompt winget et peut laisser "
                "ce logiciel à moitié installé. Fermer quand même ?") != QMessageBox.Yes:
            ev.ignore()
            return
        from supcleaner.perf import gamemode
        if gamemode.is_active():          # ne jamais laisser de programme figé derrière soi
            gamemode.stop()
        if self.cleaner.ctx:
            self.cleaner.ctx.cancel.set()
        for page in self._working_pages():
            if hasattr(page, "cancel") and hasattr(page.cancel, "set"):
                page.cancel.set()
            wait_all(page)
        self.settings.window = bytes(self.saveGeometry().toBase64().data()).decode("ascii")
        self.settings.save()
        super().closeEvent(ev)

    def _working_pages(self) -> tuple[QWidget, ...]:
        """Pages qui peuvent avoir une tâche de fond."""
        return (self.cleaner, self.prefs, self.startup, self.extensions, self.uninstall, self.disk, self.dups,
                self.restore, self.hardware, self.optimize, self.wipe, self.perf, self.game,
                self.software, self.drivers, self.orphans, self.health, self.privacy)

    def still_running(self) -> bool:
        """Une tâche de fond d'une page tourne-t-elle encore (après l'attente de closeEvent) ?"""
        return any(running(page) for page in self._working_pages())

    def _recover_game_mode(self, sb) -> None:
        """SUpCleaner fermé brutalement pendant le mode jeu : reprendre les programmes suspendus."""
        from supcleaner.perf import gamemode
        if gamemode.is_active():
            errors = gamemode.stop()
            QMessageBox.information(self, "Mode jeu", "Le mode jeu était resté actif (SUpCleaner fermé sans "
                                    "l'arrêter) : les programmes suspendus ont été repris"
                                    + (f", sauf {len(errors)}." if errors else "."))

    def _elevate(self) -> None:
        if relaunch_as_admin():
            QApplication.instance().quit()
        else:
            QMessageBox.warning(self, "Administrateur", "Élévation refusée ou impossible.")
