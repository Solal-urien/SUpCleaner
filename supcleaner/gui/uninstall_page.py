"""Onglet Désinstalleur (15)."""
from __future__ import annotations

import os
from supcleaner.core.sysbin import show_in_explorer

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from supcleaner import storeapps, uninstaller as un
from supcleaner.core.history import History
from supcleaner.core.models import CleanReport, human_size
from supcleaner.gui.common import (BAD, GOOD, MUTED, LazyPage, fill_row, wait_cursor, make_table, page_header, remember_selection, restore_selection,
                                run_bg, selected_data, size_color)

ADVICE_COLOR = {"safe": GOOD, "choice": MUTED, "keep": BAD}


class UninstallPage(LazyPage):
    changed = Signal()

    def __init__(self, history: History, is_admin: bool):
        super().__init__()
        self.history, self.is_admin = history, is_admin
        self._wanted: un.Program | None = None       # demandé par la page Mises à jour, sélectionné une fois la liste lue
        self.programs: list[un.Program] = []
        self.apps: list[un.Program] = []
        lay = QVBoxLayout(self); lay.setContentsMargins(24, 20, 24, 16)
        lay.addWidget(page_header(
            "Désinstalleur",
            "La désinstallation lance le désinstalleur officiel du programme. Ensuite, SUpCleaner propose les "
            "restes trouvés : les dossiers partent à la Corbeille et les clés de registre sont sauvegardées."))
        self.tabs = QTabWidget()
        cols = ["Nom", "Éditeur", "Version", "Installé le", "Taille", "Type"]
        self.t_prog = make_table(cols); self.t_apps = make_table([*cols, "Avis"])
        self.t_apps.horizontalHeaderItem(len(cols)).setToolTip(
            "Sans risque : Windows fonctionne pareil sans elle. Au choix : utile selon votre usage, ou peut contenir vos "
            "données. À garder : d'autres fonctions en dépendent. Vide : application inconnue du catalogue.")
        self.tabs.addTab(self.t_prog, "Programmes"); self.tabs.addTab(self.t_apps, "Applications du Store")
        lay.addWidget(self.tabs, 1)
        self.status = QLabel(); self.status.setObjectName("muted"); self.status.setWordWrap(True)
        lay.addWidget(self.status)
        row = QHBoxLayout()
        b = QPushButton("Actualiser"); b.clicked.connect(self.refresh); row.addWidget(b)
        b = QPushButton("Ouvrir l'emplacement"); b.clicked.connect(self._open); row.addWidget(b)
        row.addStretch()
        b = QPushButton("Restes d'un programme déjà désinstallé…"); b.clicked.connect(self._orphan)
        row.addWidget(b)
        b = QPushButton("Rechercher les restes"); b.clicked.connect(self._leftovers_only); row.addWidget(b)
        self.btn_un = QPushButton("Désinstaller"); self.btn_un.setObjectName("danger")
        self.btn_un.clicked.connect(self._uninstall); row.addWidget(self.btn_un)
        lay.addLayout(row)


    def refresh(self) -> None:
        self.status.setText("Lecture des programmes installés…")
        self.programs = un.list_programs()
        self._fill()
        self.status.setText(f"{len(self.programs)} programmes. Lecture des applications du Store…")
        run_bg(self, lambda: un.list_store_apps(hidden=True), self._apps_done,
               on_error=lambda m: self._status_after_refresh(f"{len(self.programs)} programmes "
                                                             f"(applications du Store illisibles : {m})"))

    def reveal(self, p: un.Program) -> None:
        """Montre et sélectionne ce programme, même s'il est d'ordinaire caché (composant hors du menu Démarrer)."""
        self._wanted = p
        self.tabs.setCurrentWidget(self.t_apps if p.store else self.t_prog)
        if self._loaded:
            self.refresh()                           # sinon, la première ouverture de la page s'en charge

    def _select_wanted(self) -> None:
        p, self._wanted = self._wanted, None
        if p is None:
            return
        t = self.t_apps if p.store else self.t_prog
        restore_selection(t, {p.uid}, lambda x: x.uid)
        rows = t.selectionModel().selectedRows()
        if rows:
            t.scrollTo(rows[0])

    def _apps_done(self, apps) -> None:
        wanted = self._wanted.uid if self._wanted else ""
        self.apps = apps = [p for p in apps if not p.hidden or p.uid == wanted]
        self._fill()
        self._select_wanted()
        total = sum(p.size_kb for p in self.programs) * 1024
        self._status_after_refresh(f"{len(self.programs)} programmes ({human_size(total)} déclarés), "
                                   f"{len(apps)} applications du Store.")

    def _status_after_refresh(self, text: str) -> None:
        pending = getattr(self, "_pending", "")
        self._pending = ""
        self.status.setText(f"{pending}  |  {text}" if pending else text)

    def _fill(self) -> None:
        for t, rows in ((self.t_prog, self.programs), (self.t_apps, self.apps)):
            key = lambda p: p.uid
            keep = remember_selection(t, key)
            t.setSortingEnabled(False)
            t.setRowCount(len(rows))
            for r, p in enumerate(rows):
                date = p.install_date
                cells: list = [p.name, p.publisher, p.version,
                               ("/".join(reversed(date.split("-"))) if date else "", date),
                               (human_size(p.size_kb * 1024) if p.size_kb else "", p.size_kb), p.scope]
                tip = storeapps.advice(p.package) if p.store else None
                if tip is not None:
                    cells.append((tip.label, storeapps.RANK[tip.level], ADVICE_COLOR.get(tip.level)))
                fill_row(t, r, cells, data=p)
                cell = t.item(r, len(cells) - 1)
                if tip is not None and tip.about and cell is not None:
                    cell.setToolTip(f"{tip.label} : {tip.about}")
            t.setSortingEnabled(True)
            restore_selection(t, keep, key)
            t.fit()

    def _sel(self) -> un.Program | None:
        t = self.t_prog if self.tabs.currentIndex() == 0 else self.t_apps
        s = selected_data(t)
        if not s:
            QMessageBox.information(self, "Désinstalleur", "Sélectionnez un programme.")
            return None
        return s[0]

    def _open(self) -> None:
        p = self._sel()
        if p and p.location and os.path.isdir(p.location):
            show_in_explorer(p.location, select=False)
        elif p:
            QMessageBox.information(self, "Emplacement", "Emplacement non déclaré par le programme.")

    # ------------------------------------------------------------------
    def _uninstall(self) -> None:
        p = self._sel()
        if not p:
            return
        if not p.store and p.hive == "HKLM" and not self.is_admin:
            QMessageBox.information(self, "Administrateur", "Relancez SUpCleaner en administrateur pour "
                                    "désinstaller un programme installé pour tous les utilisateurs.")
            return
        if un.uninstaller_missing(p):
            if QMessageBox.question(
                    self, "Désinstalleur introuvable",
                    f"Le désinstalleur de « {p.name} » n'existe plus sur le disque : le programme a sans doute "
                    "été supprimé à la main, et seule son inscription dans Windows reste.\n\nRechercher ses "
                    "restes ? Son inscription dans la liste y figurera, avec une sauvegarde .reg."
            ) == QMessageBox.Yes:
                self._find_leftovers(p, after_uninstall=False)
            return
        if QMessageBox.question(self, "Désinstaller", self._confirm_text(p)) != QMessageBox.Yes:
            return
        self.btn_un.setEnabled(False)
        self.status.setText(f"Désinstallation de {p.name} en cours (fenêtre du désinstalleur)…")
        run_bg(self, lambda: (un.uninstall(p), un.still_installed(p)), lambda r: self._after(p, r[1]),
               on_error=self._fail)

    def _confirm_text(self, p: un.Program) -> str:
        """Commande exacte et signature du désinstalleur, vérifiée par Windows.

        Une entrée « Utilisateur » (HKCU) peut être écrite par n'importe quel programme :
        un désinstalleur non signé lancé en administrateur mérite donc une vérification.
        """
        if p.store:
            tip = storeapps.advice(p.package)
            text = (f"Désinstaller « {p.name} » ?\n\nWindows la retire de votre compte, avec ses données. Elle se "
                    "réinstalle en général depuis " + ("le site de son éditeur." if p.sideloaded else
                                                       "le Microsoft Store."))
            if p.hidden:
                text += ("\n\n⚠ Elle n'a pas d'entrée dans le menu Démarrer : c'est peut-être un morceau d'un autre "
                         "programme. Continuez seulement si vous la reconnaissez.")
            if tip.about:
                text += f"\n\nAvis : {tip.label.lower()}. {tip.about}."
            if tip.level == "keep":
                text += "\n\n⚠ D'autres fonctions de Windows ou des jeux peuvent en dépendre : mieux vaut la garder."
            return text
        text = f"Désinstaller « {p.name} » ?\n\nLe désinstalleur du programme va s'ouvrir : suivez ses étapes."
        from supcleaner.core.winfiles import describe, exe_from_command
        exe = exe_from_command(p.uninstall)
        with wait_cursor():
            info = describe([exe]).get(exe)
        sig = info.signed if info and info.signed else "non vérifiée"
        signer = f" ({info.signer})" if info and info.signer else ""
        text += f"\n\nCommande : {p.uninstall}\nSignature : {sig}{signer}"
        if info and info.signed and info.signed != "Valide":
            text += ("\n\n⚠ Ce désinstalleur n'a pas de signature valide. Vérifiez que la commande "
                     "correspond bien au programme attendu avant de continuer.")
        return text

    def _fail(self, msg: str) -> None:
        self.btn_un.setEnabled(True)
        QMessageBox.critical(self, "Désinstallation", msg)

    def _after(self, p: un.Program, still: bool) -> None:
        self.btn_un.setEnabled(True)
        if still:
            self.status.setText(f"{p.name} est toujours installé (désinstallation annulée ou incomplète).")
            return
        self.status.setText(f"{p.name} désinstallé. Recherche des restes…")
        self._find_leftovers(p, after_uninstall=True)

    def _leftovers_only(self) -> None:
        p = self._sel()
        if p:
            if p.store:
                QMessageBox.information(self, "Restes", "Windows supprime lui-même les données des "
                                        "applications du Store.")
                return
            self._find_leftovers(p, after_uninstall=False)

    def _orphan(self) -> None:
        dlg = OrphanDialog(self)
        if not dlg.exec():
            return
        name, publisher = dlg.values()
        if len(un.norm(name)) < 3 or not un.name_keys(un.orphan(name, publisher)):
            QMessageBox.information(self, "Restes", "Nom trop court ou trop générique (ex. « Microsoft »).")
            return
        live = un.installed_matches(name, self.programs)
        if live:
            QMessageBox.warning(self, "Programme installé",
                                "Un programme installé correspond à ce nom :\n"
                                + "\n".join(f"• {p.name}" for p in live[:5])
                                + "\n\nUtilisez plutôt « Désinstaller » : ses fichiers sont encore en service.")
            return
        self._find_leftovers(un.orphan(name, publisher), after_uninstall=True)

    def _find_leftovers(self, p: un.Program, after_uninstall: bool) -> None:
        def work():
            from supcleaner import startup
            try:  # tâches planifiées et démarrage (tâches Microsoft exclues)
                items, _ = startup.collect(with_signatures=False)
            except Exception:
                items = []
            return un.find_leftovers(p, self.programs, items)
        self.status.setText(f"Recherche des restes de {p.name}…")
        run_bg(self, work, lambda found: self._show_leftovers(p, found, after_uninstall))

    def _show_leftovers(self, p: un.Program, found: list[un.Leftover], after: bool) -> None:
        if not found:
            self._finish(f"Aucun reste trouvé pour {p.name}.", after)
            return
        dlg = LeftoverDialog(self, p, found, after)
        if not dlg.exec():
            self._finish("Restes conservés.", after)
            return
        rep = CleanReport(simulated=False)
        for l in dlg.selected():
            try:
                un.remove_leftover(l)
                rep.bytes_freed += l.size
                rep.items_deleted += 1
                rep.per_rule[f"{p.name} › {l.kind}"] = rep.per_rule.get(f"{p.name} › {l.kind}", 0) + l.size
            except Exception as e:
                rep.errors.append(f"{l.kind} : {e}")
        self.history.add(rep, module="désinstalleur")
        msg = f"{rep.items_deleted} reste(s) supprimé(s), {human_size(rep.bytes_freed)}."
        if rep.errors:
            msg += f" {len(rep.errors)} échec(s) : " + " ; ".join(rep.errors[:3])
        self._finish(msg, True)

    def _finish(self, msg: str, refresh: bool) -> None:
        """Affiche le bilan ; l'actualisation de la liste le garde en tête de la ligne d'état."""
        self._pending = msg
        self.status.setText(msg)
        if refresh:
            self.refresh()
            self.changed.emit()


class LeftoverDialog(QDialog):
    def __init__(self, parent, p: un.Program, found: list[un.Leftover], after: bool):
        super().__init__(parent)
        self.setWindowTitle(f"Restes de {p.name}")
        self.resize(760, 420)
        v = QVBoxLayout(self)
        intro = ("Éléments laissés par le programme." if after else
                 "Aperçu : le programme est encore installé, ne supprimez rien qu'il utilise encore.")
        lab = QLabel(intro + " Sont cochés d'office : le dossier d'installation et les tâches ou entrées de "
                     "démarrage qui lancent un exécutable du programme. Dossiers : Corbeille. Registre : "
                     "sauvegarde .reg. Tâches et démarrage : restaurables depuis la page Démarrage et services.")
        lab.setWordWrap(True); v.addWidget(lab)
        self.tree = QTreeWidget(); self.tree.setHeaderLabels(["Type", "Élément", "Taille", "Raison"])
        self.tree.setRootIsDecorated(False)
        for l in found:
            it = QTreeWidgetItem([l.kind, l.path, human_size(l.size) if l.kind in ("Dossier", "Raccourci") else "",
                                  l.reason])
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(0, Qt.Checked if (l.preselected and after) else Qt.Unchecked)
            it.setData(0, Qt.UserRole, l)
            if (color := size_color(l.size)) is not None:
                it.setForeground(2, color)
            self.tree.addTopLevelItem(it)
        v.addWidget(self.tree, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.btn_all = bb.addButton("Tout cocher", QDialogButtonBox.ResetRole)
        self.btn_all.setAutoDefault(False)
        self.btn_all.setVisible(after)                   # programme encore installé : ses fichiers servent toujours
        self.btn_all.clicked.connect(self._toggle_all)
        self.tree.itemChanged.connect(self._update_button)
        self._update_button()
        bb.button(QDialogButtonBox.Ok).setText("Supprimer la sélection")
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def showEvent(self, event) -> None:
        """Colonnes mesurées une fois la fenêtre affichée : la police définitive n'est pas connue avant."""
        super().showEvent(event)
        for c in range(self.tree.columnCount()):
            self.tree.resizeColumnToContents(c)
        self.tree.setColumnWidth(0, self.tree.columnWidth(0) + 12)       # Qt compte mal la place de la case à cocher

    def _items(self) -> list[QTreeWidgetItem]:
        return [it for i in range(self.tree.topLevelItemCount()) if (it := self.tree.topLevelItem(i)) is not None]

    def _all_checked(self) -> bool:
        return all(it.checkState(0) == Qt.Checked for it in self._items())

    def _toggle_all(self) -> None:
        state = Qt.Unchecked if self._all_checked() else Qt.Checked
        for it in self._items():
            it.setCheckState(0, state)

    def _update_button(self, *_: object) -> None:
        """Le bouton annonce ce qu'il fera : tout est déjà coché, il décoche."""
        self.btn_all.setText("Tout décocher" if self._all_checked() else "Tout cocher")

    def selected(self) -> list[un.Leftover]:
        return [it.data(0, Qt.UserRole) for it in self._items() if it.checkState(0) == Qt.Checked]


class OrphanDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Restes d'un programme déjà désinstallé")
        v = QVBoxLayout(self)
        lab = QLabel("Nom du programme, tel qu'il apparaissait (ex. « Opera GX »). Seuls les éléments portant "
                     "exactement ce nom sont proposés, et rien n'est coché d'office sauf ce qui lance un "
                     "exécutable trouvé dans ses dossiers.")
        lab.setWordWrap(True); v.addWidget(lab)
        self.name = QLineEdit(); self.name.setPlaceholderText("Nom du programme")
        self.pub = QLineEdit(); self.pub.setPlaceholderText("Éditeur (facultatif, ex. « Opera Software »)")
        v.addWidget(self.name); v.addWidget(self.pub)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Rechercher")
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self.resize(480, 180)

    def values(self) -> tuple[str, str]:
        return self.name.text().strip(), self.pub.text().strip()
