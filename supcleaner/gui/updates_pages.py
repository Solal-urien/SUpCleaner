"""Pages de la phase 6 : mises à jour des logiciels (winget) et pilotes (Windows Update)."""
from __future__ import annotations

import os
from datetime import date

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton,
                               QTabWidget, QVBoxLayout)

from supcleaner import uninstaller as un
from supcleaner.core.models import human_size
from supcleaner.core.sysbin import MMC, SYS32, launch
from supcleaner.gui import workers
from supcleaner.gui.common import (cancel_button, BAD, GOOD, MUTED, WARN, LazyPage, check_cell, checked_data, fill_row,
                                make_table, page_header)
from supcleaner.updates import drivers as dv
from supcleaner.updates import software as sw
from supcleaner.updates import windows as wu


# ------------------------------------------------------------------ Logiciels
class SoftwarePage(LazyPage):
    uninstall_asked = Signal(object)      # programme à montrer dans le Désinstalleur

    def __init__(self, is_admin: bool):
        super().__init__()
        self.ups: list[sw.Upgrade] = []
        self.installed: list[un.Program] | None = None      # liste du Désinstalleur ; None : pas lue
        self._after = ""                # bilan d'installation, gardé pendant l'actualisation
        self.upgrading = False          # demande une confirmation avant de fermer SUpCleaner
        lay = QVBoxLayout(self); lay.setContentsMargins(24, 20, 24, 16)
        lay.addWidget(page_header(
            "Mises à jour des logiciels",
            "Utilise winget, le gestionnaire de paquets officiel de Microsoft : il télécharge l'installateur de "
            "l'éditeur et vérifie son empreinte (une signature numérique du fichier) avant de l'exécuter. "
            "Mettre à jour ferme parfois le logiciel concerné : enregistrez votre travail avant. L'onglet "
            "Windows Update liste les mises à jour de Windows lui-même (sécurité, .NET...), comme la page "
            "Windows Update des Paramètres."))
        self.tabs = QTabWidget(); lay.addWidget(self.tabs, 1)
        self.table = make_table(["", "Logiciel", "Identifiant", "Version installée", "Disponible", "Source"])
        self.t_win = make_table(["Mise à jour de Windows", "Article", "Gravité", "Taille", "Type"])
        self.tabs.addTab(self.table, "Logiciels (winget)")
        self.tabs.addTab(self.t_win, "Windows Update")
        self.is_admin = is_admin
        self.log = QPlainTextEdit(); self.log.setReadOnly(True); self.log.setMaximumHeight(130)
        lay.addWidget(self.log)
        self.status = QLabel(); self.status.setObjectName("muted")
        self.status.setWordWrap(True); lay.addWidget(self.status)
        row = QHBoxLayout()
        self.btn_scan = QPushButton("Actualiser"); self.btn_scan.clicked.connect(self.refresh); row.addWidget(self.btn_scan)
        b = QPushButton("Ignorer ce logiciel"); b.setToolTip("Ne plus proposer de mise à jour pour la ligne sélectionnée")
        b.clicked.connect(self._ignore); row.addWidget(b)
        self.btn_un = QPushButton("Désinstaller ce logiciel")
        self.btn_un.setToolTip("Ouvre la ligne sélectionnée dans le Désinstalleur, ou passe par winget si elle n'y est pas")
        self.btn_un.clicked.connect(self._uninstall); row.addWidget(self.btn_un)
        b = QPushButton("Réafficher les ignorés"); b.clicked.connect(self._unignore); row.addWidget(b)
        b = QPushButton("Copier le journal")
        b.setToolTip("Copie le journal des installations ci-dessus et la dernière liste brute de winget")
        b.clicked.connect(self._copy_log); row.addWidget(b)
        row.addStretch()
        self.btn_cancel = cancel_button(); self.btn_cancel.clicked.connect(self.cancel.set)
        row.addWidget(self.btn_cancel)
        self.btn_go = QPushButton("Mettre à jour la sélection"); self.btn_go.setObjectName("primary")
        self.btn_go.clicked.connect(self._upgrade); row.addWidget(self.btn_go)
        lay.addLayout(row)
        self.tabs.currentChanged.connect(lambda i: self.btn_go.setText(
            "Installer avec Windows Update" if i == 1 else "Mettre à jour la sélection"))

    def refresh(self) -> None:
        self.btn_scan.setEnabled(False)
        self.status.setText("Interrogation de winget (jusqu'à une minute la première fois)…")
        self.tabs.setTabText(1, "Windows Update (recherche…)")
        workers.start(self, wu.available, on_done=self._fill_win,
                      on_error=lambda m: self.tabs.setTabText(1, "Windows Update (erreur)"))

        def work() -> tuple[list[sw.Upgrade], list[un.Program] | None]:
            ups = sw.list_upgrades()
            try:
                return ups, un.list_programs() + un.list_store_apps(hidden=True)
            except (OSError, RuntimeError, ValueError):
                return ups, None           # la vérification croisée est un plus : sans elle, la liste reste utile

        def done(result):
            self.btn_scan.setEnabled(True)
            ups, self.installed = result
            self._fill(ups)

        def fail(msg):
            self.btn_scan.setEnabled(True)
            self.status.setText(f"Erreur : {msg}")
        workers.start(self, work, on_done=done, on_error=fail)

    def _fill(self, ups: list[sw.Upgrade]) -> None:
        self.ups = ups
        t = self.table
        t.setSortingEnabled(False); t.setRowCount(len(ups))
        tried = sw.load_waiting()
        wait = [u for u in ups if sw.waiting(u, tried)]
        for r, u in enumerate(ups):
            fill_row(t, r, ["", u.name, u.id, ("inconnue", "", MUTED) if u.unknown else u.version,
                            (u.available, u.available, MUTED if u in wait else GOOD), u.source], data=u)
            check_cell(t, r, u, checked=not u.unknown and not sw.retired(u) and u not in wait)
        t.setSortingEnabled(True); t.fit()
        n_unknown = sum(u.unknown for u in ups); n_sure = sum(not u.unknown and not sw.retired(u) and u not in wait for u in ups)
        absent = [u.name for u in ups if self.installed is not None and self._match(u) is None]
        n_ign = len(sw.load_ignored())
        after, self._after = self._after, ""
        self.status.setText((after + " " if after else "")
                            + (f"{n_sure} mise(s) à jour disponible(s)." if n_sure else "Tout est à jour. ✅" if not ups else
                               "Aucune mise à jour certaine.")
                            + (f" {n_ign} logiciel(s) ignoré(s)." if n_ign else "")
                            + (f" {n_unknown} logiciel(s) de version inconnue, non coché(s) : ils sont peut-être déjà à jour. "
                               "En cocher un réinstalle sa dernière version ; « Ignorer ce logiciel » le retire de la "
                               "liste." if n_unknown else "")
                            + (f" En attente, non coché(s) : {', '.join(u.name for u in wait)}. winget annonce une version qui "
                               "n'existe pas encore pour la langue ou le type installé ; nouvel essai proposé au bout de "
                               f"{sw.WAIT_DAYS} jours." if wait else "")
                            + (" Sans droits administrateur, Windows demandera une confirmation pour chaque "
                               "installation." if ups and not self.is_admin else "")
                            + "".join(f" ⚠ « {u.name} » : {sw.RETIRED_WHY}" for u in ups if sw.retired(u))
                            + (f" Absent(s) du Désinstalleur : {', '.join(absent)}. « Désinstaller ce logiciel » passera "
                               "alors par winget." if absent else ""))

    def _fill_win(self, ups: list[wu.WinUpdate]) -> None:
        t = self.t_win
        t.setSortingEnabled(False); t.setRowCount(len(ups))
        for r, u in enumerate(ups):
            sev_color = BAD if u.severity == "Critique" else WARN if u.severity == "Importante" else None
            fill_row(t, r, [u.title, u.kb, (u.severity, u.severity, sev_color),
                            (human_size(u.size) if u.size else "", u.size),
                            "Importante (Windows l'installera)" if u.recommended else "Facultative"], data=u)
        t.setSortingEnabled(True); t.fit()
        self.tabs.setTabText(1, f"Windows Update ({len(ups)})")

    def _copy_log(self) -> None:
        listing = sw.LAST_RAW.strip()
        if "No installed package found" in listing:
            listing += "\n(réponse normale de winget quand tout est à jour)"
        QGuiApplication.clipboard().setText(
            "Journal des installations :\n" + (self.log.toPlainText().strip() or "(aucune installation)")
            + "\n\nDernière liste de winget :\n" + (listing or "(pas encore lue)"))
        self.status.setText("Journal copié dans le presse-papiers.")

    def _current(self) -> sw.Upgrade | None:
        r = self.table.currentRow()
        it = self.table.item(r, 0) if r >= 0 and not self.table.isRowHidden(r) else None
        return it.data(Qt.UserRole) if it is not None else None

    def _ignore(self) -> None:
        u = self._current()
        if u is not None:
            sw.set_ignored(u.id, True)
            self._fill([x for x in self.ups if x.id != u.id])

    def _match(self, u: sw.Upgrade) -> un.Program | None:
        return un.find_installed(u.name, u.id, u.version, self.installed or [])

    def _uninstall(self) -> None:
        u = self._current() if self.tabs.currentIndex() == 0 else None
        if u is None:
            self.status.setText("Sélectionnez un logiciel de l'onglet « Logiciels (winget) ».")
            return
        found = self._match(u)
        if found is not None:
            self.uninstall_asked.emit(found)
            return
        if QMessageBox.question(self, "Désinstaller", f"« {u.name} » ne figure pas dans le Désinstalleur.\n\nLe désinstaller "
                                f"avec winget ({u.id}) ? Le désinstalleur du logiciel peut s'ouvrir.") != QMessageBox.Yes:
            return
        self.cancel.clear(); self.log.clear(); self._busy(True)

        def done(code: int) -> None:
            self._busy(False)
            self._after = f"{u.name} : " + ("désinstallé." if code == 0 else f"non désinstallé (code {code}).")
            self.refresh()

        def fail(m: str) -> None:
            self._busy(False)
            self.status.setText(f"Erreur : {m}")
        workers.start(self, lambda progress: sw.uninstall(u.id, progress, self.cancel), pass_progress=True,
                      on_progress=self._log, on_done=done, on_error=fail)

    def _unignore(self) -> None:
        for i in sw.load_ignored():
            sw.set_ignored(i, False)
        self.refresh()

    def _busy(self, on: bool) -> None:
        self.upgrading = on
        self.btn_cancel.setVisible(on)
        self.btn_go.setEnabled(not on); self.btn_un.setEnabled(not on); self.btn_scan.setEnabled(not on); self.table.setEnabled(not on)

    def _upgrade(self) -> None:
        if self.tabs.currentIndex() == 1:
            self._install_windows()
            return
        chosen: list[sw.Upgrade] = checked_data(self.table)
        if not chosen:
            self.status.setText("Cochez au moins un logiciel.")
            return
        self.cancel.clear(); self.log.clear(); self._busy(True)

        def run(progress):
            results = []
            for u in chosen:
                if self.cancel.is_set():
                    break
                progress(f"=== {u.name} ({u.version} → {u.available})")
                said: list[str] = []

                def heard(t: str, said: list[str] = said) -> None:
                    said.append(t)
                    progress(t)
                code = sw.upgrade(u.id, heard, self.cancel, sw.architecture(u.name), u.unknown)
                results.append((u, code))
                progress(f"→ {sw.outcome(u, code, ''.join(said))}")
                sw.note_result(u, code, "".join(said))
            return results

        def done(results) -> None:
            self._busy(False)
            ok = sum(1 for _, c in results if c in (0, 1641, 3010))
            self._after = f"{ok} sur {len(results)} mis à jour."
            if any(c in (1641, 3010) or sw.explain(c).startswith("redémarrage") for _, c in results):
                self._after += " Un redémarrage est nécessaire pour terminer."
            self.refresh()             # la liste ne montre plus ce qui vient d'être mis à jour

        def fail(m: str) -> None:
            self._busy(False)
            self.status.setText(f"Erreur : {m}")
        workers.start(self, run, pass_progress=True, on_progress=self._log, on_done=done, on_error=fail)

    def _install_windows(self) -> None:
        """Les mises à jour de Windows s'installent par la page Windows Update des Paramètres.

        Une mise à jour cumulative peut prendre très longtemps et demander un redémarrage :
        la page de Windows affiche sa progression, reprend après une coupure et gère le
        redémarrage, ce qu'un appel en arrière-plan ne fait pas (essai en 0.10.1 : arrêt au
        bout d'une heure). « windowsupdate-action » ouvre la page et lance la recherche.
        """
        QDesktopServices.openUrl(QUrl("ms-settings:windowsupdate-action"))
        self.status.setText("Page Windows Update ouverte : cliquez sur « Tout télécharger et installer » "
                            "(ou « Installer »). Vous y verrez la progression et l'éventuel redémarrage.")

    def _log(self, text: str) -> None:
        for line in text.replace("\r", "\n").splitlines():
            line = line.strip()
            # winget dessine des barres de progression en caractères : on n'en garde que la quantité
            if any(c in line for c in "█▒"):
                line = line.strip("█▒ ").strip()
            if not line or set(line) <= set("-\\|/ "):
                continue
            if line != getattr(self, "_last_line", None):
                self.log.appendPlainText(line)
                self._last_line = line


# ------------------------------------------------------------------ Pilotes
class DriversPage(LazyPage):
    def __init__(self, is_admin: bool):
        super().__init__()
        self.is_admin = is_admin
        lay = QVBoxLayout(self); lay.setContentsMargins(24, 20, 24, 16)
        lay.addWidget(page_header(
            "Pilotes",
            "Un pilote est le logiciel qui permet à Windows de faire fonctionner un matériel (affichage, "
            "Wi-Fi, son...). La source la plus sûre est Windows Update : il ne propose que des pilotes testés "
            "et signés pour votre modèle. Les sites qui « scannent » vos pilotes installent souvent des "
            "versions inadaptées ; à éviter. Un pilote ancien qui fonctionne bien n'a pas besoin d'être changé."))
        self.tabs = QTabWidget(); lay.addWidget(self.tabs, 1)
        self.t_up = make_table(["", "Mise à jour proposée", "Catégorie", "Fabricant", "Date", "Taille"])
        self.t_pb = make_table(["Périphérique", "Catégorie", "Problème"])
        self.t_inv = make_table(["Périphérique", "Catégorie", "Version", "Fournisseur", "Date", "Âge"])
        self.tabs.addTab(self.t_up, "Mises à jour proposées")
        self.tabs.addTab(self.t_pb, "Problèmes")
        self.tabs.addTab(self.t_inv, "Pilotes installés")
        self.status = QLabel(); self.status.setObjectName("muted"); self.status.setWordWrap(True)
        lay.addWidget(self.status)
        row = QHBoxLayout()
        b = QPushButton("Actualiser"); b.clicked.connect(self.refresh); row.addWidget(b)
        b = QPushButton("Mises à jour facultatives de Windows")
        b.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("ms-settings:windowsupdate-optionalupdates")))
        row.addWidget(b)
        b = QPushButton("Gestionnaire de périphériques")
        b.clicked.connect(self._devmgmt); row.addWidget(b)
        row.addStretch()
        self.btn_go = QPushButton("Installer la sélection"); self.btn_go.setObjectName("primary")
        self.btn_go.clicked.connect(self._install); row.addWidget(self.btn_go)
        lay.addLayout(row)
        if not is_admin:
            self.btn_go.setEnabled(False); self.btn_go.setToolTip("Nécessite les droits administrateur")


    def _devmgmt(self) -> None:
        launch([MMC, os.path.join(SYS32, "devmgmt.msc")])

    def refresh(self) -> None:
        self.status.setText("Lecture des pilotes installés et des périphériques…")

        def local():
            return dv.inventory(), dv.problems()
        workers.start(self, local, on_done=self._fill_local, on_error=self._error)

    def _error(self, msg: str) -> None:
        self.status.setText(f"Erreur : {msg}")

    def _fill_local(self, res) -> None:
        inv, pbs = res
        t = self.t_inv; t.setSortingEnabled(False); t.setRowCount(len(inv))
        for r, d in enumerate(inv):
            age = d.age_years()
            fill_row(t, r, [d.device, d.category, d.version, d.provider,
                            (d.date.strftime("%d/%m/%Y") if d.date else "?", d.date or date.min),
                            (f"{age:.0f} an(s)" if age is not None else "", age or 0, WARN if (age or 0) > 5 else None)])
        t.setSortingEnabled(True); t.fit()
        t = self.t_pb; t.setSortingEnabled(False); t.setRowCount(len(pbs))
        for r, p in enumerate(pbs):
            fill_row(t, r, [p.device, p.category, (f"{p.meaning} (code {p.code})", p.code, BAD)])
        t.setSortingEnabled(True); t.fit()
        self.tabs.setTabText(1, f"Problèmes ({len(pbs)})")
        self._local_msg = (f"{len(inv)} pilote(s) installé(s) ; "
                           + (f"⚠ {len(pbs)} périphérique(s) en erreur." if pbs else "aucun périphérique en erreur ✅."))
        self.status.setText(self._local_msg + " Recherche des pilotes proposés par Windows Update (une à deux minutes)…")
        workers.start(self, dv.available_updates, on_done=self._fill_updates, on_error=self._error)

    def _fill_updates(self, ups: list[dv.DriverUpdate]) -> None:
        t = self.t_up; t.setSortingEnabled(False); t.setRowCount(len(ups))
        for r, u in enumerate(ups):
            fill_row(t, r, ["", u.title, u.category, u.provider,
                            (u.date.strftime("%d/%m/%Y") if u.date else "", u.date or date.min),
                            (human_size(u.size) if u.size else "", u.size)], data=u)
            check_cell(t, r, u, checked=False)
        t.setSortingEnabled(True); t.fit()
        self.tabs.setTabText(0, f"Mises à jour proposées ({len(ups)})")
        self.status.setText(getattr(self, "_after", "") + " " + getattr(self, "_local_msg", "") + (
            f" Windows Update propose {len(ups)} pilote(s) : à installer seulement si vous avez un problème "
            "avec le matériel concerné, ou s'il s'agit de l'affichage ou du Wi-Fi." if ups
            else " Windows Update ne propose aucun pilote : tout est à jour."))

    def _install(self) -> None:
        chosen: list[dv.DriverUpdate] = checked_data(self.t_up)
        if not chosen:
            self.status.setText("Cochez au moins une mise à jour dans l'onglet « Mises à jour proposées ».")
            return
        if QMessageBox.question(self, "Pilotes", "Installer par Windows Update :\n\n" + "\n".join(
                f"• {u.title}" for u in chosen) + "\n\nUn point de restauration est conseillé avant (page "
                "« Points de restauration »). L'écran peut clignoter pendant un pilote d'affichage.") != QMessageBox.Yes:
            return
        self.btn_go.setEnabled(False)
        self.status.setText("Téléchargement et installation par Windows Update…")

        def done(res) -> None:
            self.btn_go.setEnabled(self.is_admin)
            text, reboot = res
            self._after = f"Dernière installation : {text}." + (" Redémarrez le PC pour terminer." if reboot else "")
            self.refresh()

        def fail(m: str) -> None:
            self.btn_go.setEnabled(self.is_admin)
            self.status.setText(f"Erreur : {m}")
        workers.start(self, dv.install, [u.id for u in chosen], on_done=done, on_error=fail)
