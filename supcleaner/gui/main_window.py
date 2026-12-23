"""Fenêtre principale : navigation latérale + pages."""
from __future__ import annotations

from PySide6.QtCore import Qt, Slot
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QScrollArea, QLineEdit, QListWidget, QListWidgetItem,
                               QMainWindow, QMessageBox, QProgressBar, QPushButton, QStackedWidget, QVBoxLayout, QWidget)

from supcleaner import APP_NAME, __version__
from supcleaner.core import newversion
from supcleaner.core.admin import relaunch_as_admin
from supcleaner.core.config import Settings
from supcleaner.core.history import History
from supcleaner.gui.common import LazyPage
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
from supcleaner.gui.system_pages import HardwarePage, OptimizePage, RestorePage, WipePage
from supcleaner.gui.uninstall_page import UninstallPage
from supcleaner.gui.history_page import HistoryPage
from supcleaner.gui.settings_page import SettingsPage
from supcleaner.gui import theme
from supcleaner.gui.welcome import WelcomeDialog
from supcleaner.gui.workers import activity, busy, running, wait_all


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
        h.addWidget(self.nav); h.addLayout(body, 1)
        self.setCentralWidget(central)

        self.cleaner = CleanerPage(self.settings, self.history, is_admin)
        self.hist = HistoryPage(self.history)
        self.prefs = SettingsPage(self.settings, is_admin)
        self.prefs.cleaner_page = self.cleaner
        self.cleaner.cleaned.connect(self.hist.refresh)
        self.prefs.theme_changed.connect(lambda t: theme.apply(QApplication.instance(), t))
        self.prefs.simulation_changed.connect(self.cleaner.sim.setChecked)
        self.prefs.rules_changed.connect(self.cleaner.reload_rules)

        self.startup = StartupPage(is_admin)
        self.extensions = ExtensionsPage()
        self.uninstall = UninstallPage(self.history, is_admin)
        self.uninstall.changed.connect(self.hist.refresh)
        self.disk = DiskPage(self.history)
        self.dups = DuplicatesPage(self.history)
        self.health = HealthPage(is_admin)
        self._add("🩺  Bilan de santé", self.health)
        self._add("🧹  Nettoyage", self.cleaner)
        self._add("🚀  Démarrage", self.startup)
        self._add("🧩  Extensions", self.extensions)
        self._add("📦  Désinstalleur", self.uninstall)
        self.orphans = OrphansPage(self.history)
        self._add("🗂  Restes de logiciels", self.orphans)
        self._add("📊  Analyse du disque", self.disk)
        self._add("👯  Doublons", self.dups)
        self.perf = PerformancePage(is_admin)
        self.game = GameModePage()
        self._add("💤  Mise en veille des programmes", self.perf)
        self._add("🎮  Mode jeu", self.game)
        self.software = SoftwarePage(is_admin)
        self.drivers = DriversPage(is_admin)
        self._add("⬆  Mises à jour des logiciels", self.software)
        self._add("🔌  Pilotes", self.drivers)
        self.restore = RestorePage(is_admin)
        self.hardware = HardwarePage()
        self.optimize = OptimizePage(is_admin)
        self.wipe = WipePage(is_admin)
        self._add("🛟  Points de restauration", self.restore)
        self._add("🖥  Matériel", self.hardware)
        self._add("⚡  Optimisation des disques", self.optimize)
        self._add("🔒  Effacement de l'espace libre", self.wipe)
        self._add("🕘  Historique", self.hist)
        scroll = QScrollArea(); scroll.setWidget(self.prefs); scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        self._add("⚙  Paramètres", scroll)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.pages = {"cleaner": self.cleaner, "startup": self.startup, "software": self.software,
                      "drivers": self.drivers, "restore": self.restore, "hardware": self.hardware,
                      "perf": self.perf, "disk": self.disk}
        self.health.open_page.connect(self.show_page)
        # Recherche commune, en haut à droite : filtre la page affichée, chaque page garde son texte
        self.filters = {i: PageFilter(w) for i in range(self.stack.count())
                        if (w := self.stack.widget(i)) is not None}
        self.filters[self.stack.indexOf(scroll)].supported = False       # Paramètres : pas de liste
        self.search = QLineEdit(central); self.search.setFixedWidth(260)
        self.search.setPlaceholderText("Filtrer cette page (Ctrl+F)"); self.search.setClearButtonEnabled(True)
        self.search.setToolTip("Majuscules et accents ignorés. Les actions ne portent que sur les lignes "
                               "visibles, sauf dans Nettoyage où les règles masquées gardent leur case.")
        self.search.textChanged.connect(lambda t: self.filters[self.stack.currentIndex()].set(t))
        self.stack.currentChanged.connect(self._page_changed)
        QShortcut(QKeySequence.Find, self, self._focus_search)
        QShortcut(QKeySequence(Qt.Key_F5), self, self._reload_page)
        activity.changed.connect(self._update_busy)
        self.nav.setCurrentRow(0)
        self._page_changed(0)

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
        self.btn_version = QPushButton(); self.btn_version.setObjectName("primary"); self.btn_version.hide()
        self.btn_version.setToolTip("Ouvre la page de téléchargement dans le navigateur")
        self.btn_version.clicked.connect(lambda: newversion.open_page(self._version))
        sb.addPermanentWidget(self.btn_version)
        self.prefs.new_version.connect(self._announce)

    def start(self) -> bool:
        """Après l'affichage : avertissement au premier lancement, puis nouvelle version. False : quitter."""
        if not self.settings.welcomed and WelcomeDialog(self.settings, self).exec() != WelcomeDialog.Accepted:
            return False
        self.prefs.check_version_at_start()
        return True

    def _announce(self, version: str) -> None:
        self._version = version
        self.btn_version.setText(f"Version {version} disponible")
        self.btn_version.show()

    def _add(self, label: str, page: QWidget) -> QListWidgetItem:
        it = QListWidgetItem(label)
        self.nav.addItem(it)
        self.stack.addWidget(page)
        return it

    def _page_changed(self, index: int) -> None:
        f = self.filters[index]
        self.search.setText(f.text)      # même texte que le filtre de la page : rien n'est recalculé
        self.search.setVisible(f.supported)
        self._update_busy()

    @Slot()
    def _update_busy(self) -> None:
        shown = self.stack.currentWidget()       # Paramètres est placée dans une zone de défilement
        self.busy_bar.setVisible(any(busy(p) for p in self._working_pages()
                                     if p is shown or (shown is not None and shown.isAncestorOf(p))))

    def _focus_search(self) -> None:
        if self.search.isVisible():
            self.search.setFocus(); self.search.selectAll()

    def _reload_page(self) -> None:
        """F5 : relit la page affichée, si elle se remplit seule et n'est pas déjà occupée."""
        page = self.stack.currentWidget()
        button = getattr(page, "btn_scan", None) or getattr(page, "btn_refresh", None)
        if isinstance(page, LazyPage) and (button is None or button.isEnabled()):
            page.refresh()

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        self.search.move(self.centralWidget().width() - self.search.width() - 24, 18)
        self.search.raise_()

    def show_page(self, key: str) -> None:
        page = self.pages.get(key)
        if page is not None:
            self.nav.setCurrentRow(self.stack.indexOf(page))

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
        super().closeEvent(ev)

    def _working_pages(self) -> tuple[QWidget, ...]:
        """Pages qui peuvent avoir une tâche de fond."""
        return (self.cleaner, self.prefs, self.startup, self.extensions, self.uninstall, self.disk, self.dups,
                self.restore, self.hardware, self.optimize, self.wipe, self.perf, self.game,
                self.software, self.drivers, self.orphans, self.health)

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
