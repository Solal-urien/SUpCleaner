"""Pages : ce que fait chaque bouton, avec des données inventées et sans rien toucher sur le PC."""
import os
from datetime import datetime
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QDesktopServices, QMouseEvent
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from supcleaner import diskmap, orphans as orp, startup as st, uninstaller as un
from supcleaner.gui import workers


class Answers:
    """Remplace les fenêtres de question : retient les textes affichés et donne la réponse prévue."""

    def __init__(self):
        self.answer, self.asked, self.told = QMessageBox.Yes, [], []

    def ask(self, *a, **_k):
        self.asked.append(a[2])
        return self.answer

    def tell(self, *a, **_k):
        self.told.append(a[2])


@pytest.fixture
def ui(monkeypatch):
    """Pages sans attente ni fenêtre : les tâches de fond s'exécutent tout de suite."""
    app = QApplication.instance() or QApplication([])
    box = Answers()
    monkeypatch.setattr(QMessageBox, "question", box.ask)
    for name in ("information", "warning", "critical"):
        monkeypatch.setattr(QMessageBox, name, box.tell)

    def start(_owner, fn, *args, on_done=None, on_error=None, on_progress=None, kwargs=None, pass_progress=False,
              show_busy=True):
        kw = dict(kwargs or {})
        if pass_progress:
            kw["progress"] = on_progress or (lambda _t: None)
        try:
            res = fn(*args, **kw)
        except Exception as e:
            on_error(str(e))
        else:
            if on_done:
                on_done(res)
    monkeypatch.setattr(workers, "start", start)
    box.history = SimpleNamespace(runs=[], add=lambda rep, module: box.history.runs.append((module, rep)))
    pages = []
    box.keep = lambda page: pages.append(page) or page
    yield box
    for p in pages:
        p.deleteLater()
    app.processEvents()


def select(table, *texts, col=0):
    """Sélectionne les lignes dont la colonne contient l'un des textes."""
    table.clearSelection()
    table.setSelectionMode(table.SelectionMode.MultiSelection)
    for r in range(table.rowCount()):
        if table.item(r, col).text() in texts:
            table.selectRow(r)


def texts(table, col=0):
    return [table.item(r, col).text() for r in range(table.rowCount())]


# ------------------------------------------------------------------ Démarrage
@pytest.fixture
def startup(ui, monkeypatch):
    from supcleaner.gui import startup_page
    monkeypatch.setattr(startup_page.FastStartBar, "refresh", lambda self: None)
    items = [st.StartupItem(st.KIND_REG, "Musique", "m.exe", True, "Utilisateur", "HKCU", signed="Valide", company="Son"),
             st.StartupItem(st.KIND_REG, "Commun", "c.exe", True, "Tous les utilisateurs", "HKLM", admin=True),
             st.StartupItem(st.KIND_TASK, "Mise à jour", "t.exe", False, "Ouverture de session", "Tâche"),
             st.StartupItem(st.KIND_SERVICE, "Service", "s.exe", True, "Automatique", "Services", service="svc")]
    monkeypatch.setattr(st, "collect", lambda *_a: (items, ["tâches : refusé"]))
    page = ui.keep(startup_page.StartupPage(is_admin=False))
    page.refresh()
    return page, items


def test_startup_lists_each_kind_in_its_tab(startup):
    page, _ = startup
    assert (sorted(texts(page.t_prog, 1)), texts(page.t_task, 1), texts(page.t_svc, 1)) \
        == (["Commun", "Musique"], ["Mise à jour"], ["Service"])
    assert page.status.text() == "2 programmes lancés au démarrage.  Sources illisibles : tâches : refusé"
    for tab, visible in ((0, "btn_off"), (2, "btn_svc"), (3, "btn_advice"), (4, "btn_restore")):
        page.tabs.setCurrentIndex(tab)
        shown = {b for b in ("btn_off", "btn_svc", "btn_advice", "btn_restore") if not getattr(page, b).isHidden()}
        assert shown == {visible}


def test_startup_toggle_skips_what_needs_admin(startup, ui, monkeypatch):
    page, items = startup
    done = []
    monkeypatch.setattr(st, "set_enabled", lambda i, on: done.append((i.name, on)))
    select(page.t_prog, "Musique", "Commun", col=1)
    page.btn_off.click()
    assert done == [("Musique", False)] and "administrateur" in ui.told[0]


def test_startup_delete_asks_first(startup, ui, monkeypatch):
    page, items = startup
    gone = []
    monkeypatch.setattr(st, "delete", lambda i: gone.append(i.name))
    page.btn_del.click()
    assert not ui.asked                                    # rien de sélectionné : aucune question
    select(page.t_prog, "Musique", col=1)
    ui.answer = QMessageBox.No
    page.btn_del.click()
    assert not gone and "Musique" in ui.asked[0]
    ui.answer = QMessageBox.Yes
    page.btn_del.click()
    assert gone == ["Musique"] and texts(page.t_prog, 1) == ["Commun"]


def test_a_failed_deletion_keeps_the_line(startup, ui, monkeypatch):
    page, _ = startup

    def refuse(_item):
        raise OSError("sauvegarde impossible")
    monkeypatch.setattr(st, "delete", refuse)
    select(page.t_prog, "Musique", col=1)
    page.btn_del.click()
    assert ui.told == ["sauvegarde impossible"] and "Musique" in texts(page.t_prog, 1)


def test_disabling_a_service_asks_first(startup, ui, monkeypatch):
    page, _ = startup
    page.is_admin = True
    modes = []
    monkeypatch.setattr(st, "set_service_mode", lambda i, mode: modes.append((i.service, mode)))
    page.tabs.setCurrentIndex(2)
    page.svc_mode.setCurrentIndex(3)
    select(page.t_svc, "Service", col=1)
    ui.answer = QMessageBox.No
    page.btn_svc.click()
    assert modes == [] and "Restaurer" in ui.asked[0]
    page.svc_mode.setCurrentIndex(2)                       # Manuel : sans danger, donc sans question
    page.btn_svc.click()
    assert modes == [("svc", "Manual")] and len(ui.asked) == 1


def test_restore_starts_with_the_last_line(startup, monkeypatch):
    """Restaurer retire la ligne de la sauvegarde : dans l'autre sens, les numéros suivants seraient décalés."""
    page, _ = startup
    rows = [{"date": f"2026-12-0{n}T10:00:00", "kind": "Registre", "item": {"name": f"n{n}", "command": ""}} for n in (1, 2, 3)]
    monkeypatch.setattr(st, "backups", lambda: rows)
    page._fill()
    order = []
    monkeypatch.setattr(st, "restore", order.append)
    page.tabs.setCurrentWidget(page.t_back)
    select(page.t_back, "n1", "n3", col=2)
    page.btn_restore.click()
    assert order == [2, 0]


def services(monkeypatch, **modes):
    """Services de Windows inventés : {nom: réglage}."""
    monkeypatch.setattr(st.ps, "run_json", lambda _script: [
        {"Name": n, "Display": n, "Mode": m, "State": "Stopped", "Path": "C:/Windows/system32/svchost.exe"}
        for n, m in modes.items()])


def tick(page, row, on):
    page.t_advice.tree.topLevelItem(row).setCheckState(0, Qt.Checked if on else Qt.Unchecked)


def advised(page):
    return [a.service for a, _ in page.t_advice.selected()]


def test_advised_services_are_those_of_this_pc(startup, monkeypatch):
    page, _ = startup
    page.is_admin = True
    services(monkeypatch, WSearch="Auto", Spooler="Auto", fax="Manual", RetailDemo="Disabled", XblGameSave="Manual",
             DiagTrack="Auto")
    page.tabs.setCurrentWidget(page.t_advice)
    tree = page.t_advice.tree
    names = [tree.topLevelItem(i).data(0, Qt.UserRole)[0].service for i in range(tree.topLevelItemCount())]
    assert names == ["Fax", "RetailDemo", "XblGameSave", "DiagTrack"]                 # recherche, impression : jamais
    assert advised(page) == ["Fax"] and "(1)" in page.btn_advice.text()               # utiles à certains : pas cochés
    assert not tree.topLevelItem(1).flags() & Qt.ItemIsUserCheckable                  # déjà désactivé
    tick(page, 2, True); tick(page, 0, False)
    page.refresh()
    assert advised(page) == ["XblGameSave"], "les cases choisies survivent à une actualisation"
    tick(page, 2, False)
    assert not page.btn_advice.isEnabled()


def test_services_hidden_by_the_search_are_left_alone(startup, monkeypatch):
    from supcleaner.gui.pagefilter import PageFilter
    page, _ = startup
    page.is_admin = True
    services(monkeypatch, Fax="Manual", MapsBroker="Auto")
    page.tabs.setCurrentWidget(page.t_advice)
    PageFilter(page).set("cartes")
    assert advised(page) == ["MapsBroker"] and "(1)" in page.btn_advice.text()


@pytest.mark.parametrize("accepted", [True, False])
def test_advised_services_are_disabled_only_when_accepted(startup, ui, monkeypatch, accepted):
    from supcleaner.gui import startup_page
    page, _ = startup
    services(monkeypatch, Fax="Manual", MapsBroker="Auto", XboxGipSvc="Manual")
    done = []

    def set_mode(item, mode):
        if item.service == "MapsBroker":
            raise OSError("accès refusé")
        done.append((item.service, mode))
    monkeypatch.setattr(startup_page.advice, "set_service_mode", set_mode)
    page.tabs.setCurrentWidget(page.t_advice)
    assert not page.btn_advice.isEnabled()                 # sans droits administrateur
    page.is_admin = True
    page.refresh()
    ui.answer = QMessageBox.Yes if accepted else QMessageBox.No
    page.btn_advice.click()
    assert "Télécopie" in ui.asked[0] and "Restaurer" in ui.asked[0]
    assert done == ([("Fax", "Disabled")] if accepted else []) and page.btn_advice.isEnabled()
    assert (len(ui.told) == 1 and "1 service(s) désactivé(s)" in ui.told[0]
            and "MapsBroker) : accès refusé" in ui.told[0]) if accepted else not ui.told


def test_advised_services_unreadable(startup, monkeypatch):
    page, _ = startup

    def boom(_script):
        raise RuntimeError("PowerShell absent")
    monkeypatch.setattr(st.ps, "run_json", boom)
    page.tabs.setCurrentWidget(page.t_advice)
    assert page.status.text() == "Erreur : PowerShell absent" and not page.btn_advice.isEnabled()
    services(monkeypatch, Fax="Manual")
    page.tabs.setCurrentIndex(0)
    page.tabs.setCurrentWidget(page.t_advice)              # rouvrir l'onglet suffit pour réessayer
    assert advised(page) == ["Fax"]


# ------------------------------------------------------------------ Restes de logiciels
@pytest.fixture
def orphans(ui, monkeypatch, tmp_path):
    from supcleaner.gui.orphans_page import OrphansPage
    found = [orp.Orphan(path=str(tmp_path / n), base="AppData", kind="Dossier", size=s, files=2, modified=0,
                        confidence=c, reason="r") for n, s, c in (("Vieux", 2 * 1024 ** 3, "élevée"), ("Doute", 10, "faible"))]
    monkeypatch.setattr(orp, "scan", lambda: found)
    page = ui.keep(OrphansPage(ui.history))
    page.refresh()
    return page


def test_orphans_high_confidence_first_and_coloured(orphans):
    from supcleaner.gui.common import BAD, GOOD
    assert texts(orphans.table, 2) == ["Vieux", "Doute"]
    assert [orphans.table.item(r, 4).foreground().color() for r in (0, 1)] == [BAD, GOOD]
    assert "dont 1 en confiance élevée (2.0 Go)" in orphans.status.text()
    orphans._select_high()
    assert [o.name for o in orphans._selected()] == ["Vieux"]


def test_orphans_deletion(orphans, ui, monkeypatch):
    removed = []

    def remove(o):
        if o.name == "Doute":
            raise OSError("utilisé")
        removed.append(o.name)
        return o.size
    monkeypatch.setattr(orp, "remove", remove)
    orphans.btn_del.click()
    assert not ui.asked and "Sélectionnez" in orphans.status.text()
    select(orphans.table, "Vieux", "Doute", col=2)
    ui.answer = QMessageBox.No
    orphans.btn_del.click()
    assert not removed and "Confiance moyenne ou faible : Doute" in ui.asked[0]
    ui.answer = QMessageBox.Yes
    orphans.btn_del.click()
    assert removed == ["Vieux"] and texts(orphans.table, 2) == ["Doute"]           # l'échec reste dans la liste
    assert "Échecs : Doute : utilisé" in orphans.status.text() and ui.history.runs[0][0] == "restes"


def test_orphans_error_gives_the_button_back(ui, monkeypatch):
    from supcleaner.gui.orphans_page import OrphansPage

    def boom():
        raise RuntimeError("registre illisible")
    monkeypatch.setattr(orp, "scan", boom)
    page = ui.keep(OrphansPage(ui.history))
    page.refresh()
    assert page.btn_scan.isEnabled() and page.status.text() == "Erreur : registre illisible"


# ------------------------------------------------------------------ Analyse du disque et carte
@pytest.fixture
def disk(ui, tmp_path):
    from supcleaner.gui.disk_page import DiskPage
    for path, size in (("films/a.mkv", 60_000), ("films/vo/b.mkv", 30_000), ("notes.txt", 5_000)):
        f = tmp_path / "racine" / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x" * size)
    page = ui.keep(DiskPage(ui.history))
    page.where.insertItem(0, "racine", str(tmp_path / "racine"))
    page.where.setCurrentIndex(0)
    page.btn.click()
    return page


def test_disk_analysis_fills_everything(disk):
    top = disk.tree.topLevelItem(0)
    disk._expand(top)
    assert [top.child(i).text(0) for i in range(top.childCount())] == ["films", "(fichiers de ce dossier : 1)"]
    assert "3 fichiers" in disk.summary.text() and disk.btn.isEnabled()
    assert texts(disk.t_big, 1) == ["a.mkv", "b.mkv", "notes.txt"] and disk.t_cat.rowCount() >= 1
    disk.tree.setCurrentItem(top.child(0))
    assert disk.map.node.name == "films" and disk.btn_up.isEnabled() and "films" in disk.crumb.text()
    disk.btn_up.click()
    assert disk.map.node is disk.rep.root and not disk.btn_up.isEnabled()


def test_big_file_goes_to_the_bin_after_a_question(disk, ui, monkeypatch):
    from supcleaner.gui import disk_page
    binned = []
    monkeypatch.setattr(disk_page.fs, "send_to_recycle_bin", lambda p: binned.append(p.name))
    select(disk.t_big, "a.mkv", col=1)
    ui.answer = QMessageBox.No
    disk._delete_big()
    assert not binned
    ui.answer = QMessageBox.Yes
    disk._delete_big()
    assert binned == ["a.mkv"] and texts(disk.t_big, 1) == ["b.mkv", "notes.txt"]
    assert disk.rep.total == 35_000 and ui.history.runs[0][0] == "analyse du disque"


def test_choosing_a_folder_or_giving_up(disk, monkeypatch, tmp_path):
    last = disk.where.count() - 1
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_a: "")
    disk._where_changed(last)
    assert disk.where.currentIndex() == 0
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_a: str(tmp_path))
    disk._where_changed(last)
    assert disk.where.currentData() == str(tmp_path)


def mouse(widget, kind, pos, button=Qt.LeftButton):
    ev = QMouseEvent(kind, pos, widget.mapToGlobal(pos), button, button, Qt.NoModifier)
    {QEvent.MouseButtonPress: widget.mousePressEvent, QEvent.MouseMove: widget.mouseMoveEvent,
     QEvent.MouseButtonDblClick: widget.mouseDoubleClickEvent}[kind](ev)


def test_treemap_navigation_with_the_mouse(ui):
    from supcleaner.gui.treemap import FilesBox, TreemapWidget
    vo = diskmap.Node("vo", "C:/films/vo", size=300, own_size=300, own_files=1)
    vo.children["x"] = diskmap.Node("x", "C:/films/vo/x", size=100, own_size=100, own_files=1)
    films = diskmap.Node("films", "C:/films", size=900, own_size=600, own_files=2, children={"vo": vo})
    root = diskmap.Node("C:", "C:/", size=1000, own_size=100, own_files=1, children={"films": films})
    m = ui.keep(TreemapWidget())
    m.resize(600, 400)
    m.grab()                                               # carte vide : un simple message
    assert m._hits == []
    opened = []
    m.open_requested.connect(opened.append)
    m.set_root(root)
    m.grab()                                               # dessine et remplit les zones cliquables
    zones = {getattr(it, "name"): r for r, it in m._hits}
    assert {"films", "vo", "(fichiers : 1)"} <= set(zones)
    for rect, _ in m._hits:
        assert m.rect().contains(rect.toRect()), "boîte hors de la carte"
    mouse(m, QEvent.MouseMove, zones["vo"].center())
    mouse(m, QEvent.MouseButtonDblClick, zones["vo"].center())
    assert opened == ["C:/films/vo"]
    mouse(m, QEvent.MouseButtonPress, zones["vo"].center())        # sous-boîte : deux niveaux d'un coup
    assert m.node is vo and m.path_stack == [root, films]
    mouse(m, QEvent.MouseButtonPress, QPointF(5, 5), Qt.RightButton)
    assert m.node is films
    m.go_up(); m.go_up()
    assert m.node is root
    files = next(r for r, it in m._hits if isinstance(it, FilesBox) and it.node is root)
    mouse(m, QEvent.MouseButtonPress, files.center())              # des fichiers : on n'entre pas dedans
    assert m.node is root and m._hit(QPointF(-5, -5)) is None
    m.show_path([])
    assert m.node is root


# ------------------------------------------------------------------ Extensions
def test_extensions_filters_and_actions(ui, monkeypatch):
    from supcleaner import extensions as ex
    from supcleaner.gui import extensions_page
    exts = [ex.Extension("chrome", "Chrome", "Défaut", "a" * 32, "Bloqueur", "1", True, True, risk="élevé"),
            ex.Extension("edge", "Edge", "Défaut", "b" * 32, "Maison", "2", False, False, unpacked=True)]
    monkeypatch.setattr(ex, "collect", lambda: exts)
    page = ui.keep(extensions_page.ExtensionsPage())
    page.refresh()
    assert page.status.text() == "2 extensions, dont 1 actives avec un accès élevé."
    for index, names in ((1, ["Bloqueur"]), (2, ["Maison"]), (3, ["Maison"])):
        page.filter.setCurrentIndex(index)
        assert texts(page.table, 2) == names
    page.filter.setCurrentIndex(0)
    page.table.clearSelection()
    page._copy()
    assert ui.told == ["Sélectionnez une extension."]
    opened = []
    monkeypatch.setattr(extensions_page.webbrowser, "open", opened.append)
    monkeypatch.setattr(ex, "store_url", lambda e: "https://exemple/x" if e.from_store else "")
    select(page.table, "Bloqueur", col=2); page._store()
    select(page.table, "Maison", col=2); page._store()
    assert opened == ["https://exemple/x"] and "Pas de fiche" in ui.told[-1]

    def absent(_e):
        raise OSError("introuvable")
    monkeypatch.setattr(ex, "open_manage_page", absent)
    page._manage()
    assert ui.told[-1] == "Impossible d'ouvrir Edge : introuvable"


# ------------------------------------------------------------------ Désinstalleur
@pytest.fixture
def uninstall(ui, monkeypatch):
    from supcleaner.gui.uninstall_page import UninstallPage
    monkeypatch.setattr(un, "list_programs", lambda: [
        un.Program("Perso", hive="HKCU", key="p", uninstall="C:/p/u.exe", size_kb=2048, install_date="2026-12-01"),
        un.Program("Commun", hive="HKLM", key="c", uninstall="C:/c/u.exe")])
    monkeypatch.setattr(un, "list_store_apps", lambda hidden: [
        un.Program("Météo", store=True, package="Microsoft.BingWeather_1_x64__8wekyb3d8bbwe"),
        un.Program("Morceau", store=True, package="X.Y_1_x64__abc", hidden=True)])
    monkeypatch.setattr(un, "uninstaller_missing", lambda p: False)
    monkeypatch.setattr("supcleaner.core.winfiles.describe", lambda _exes: {})
    page = ui.keep(UninstallPage(ui.history, is_admin=False))
    page.refresh()
    return page


def test_uninstaller_lists_programs_and_visible_apps(uninstall):
    assert sorted(texts(uninstall.t_prog)) == ["Commun", "Perso"] and texts(uninstall.t_apps) == ["Météo"]
    assert uninstall.status.text() == "2 programmes (2.0 Mo déclarés), 1 applications du Store."


def test_uninstall_needs_admin_then_a_yes(uninstall, ui, monkeypatch):
    ran = []
    monkeypatch.setattr(un, "uninstall", lambda p: ran.append(p.name))
    monkeypatch.setattr(un, "still_installed", lambda p: True)
    uninstall.btn_un.click()
    select(uninstall.t_prog, "Commun")
    uninstall.btn_un.click()
    assert "Sélectionnez" in ui.told[0] and "administrateur" in ui.told[1] and not ui.asked
    select(uninstall.t_prog, "Perso")
    ui.answer = QMessageBox.No
    uninstall.btn_un.click()
    assert ran == [] and "Commande : C:/p/u.exe" in ui.asked[0] and "non vérifiée" in ui.asked[0]
    ui.answer = QMessageBox.Yes
    uninstall.btn_un.click()
    assert ran == ["Perso"] and "toujours installé" in uninstall.status.text() and uninstall.btn_un.isEnabled()


def test_leftovers_are_searched_after_a_real_uninstall(uninstall, monkeypatch):
    monkeypatch.setattr(un, "uninstall", lambda p: None)
    monkeypatch.setattr(un, "still_installed", lambda p: False)
    monkeypatch.setattr(st, "collect", lambda **_k: ([], []))
    monkeypatch.setattr(un, "find_leftovers", lambda p, programs, items: [])
    changed = []
    uninstall.changed.connect(lambda: changed.append(1))
    select(uninstall.t_prog, "Perso")
    uninstall.btn_un.click()
    assert uninstall.status.text().startswith("Aucun reste trouvé pour Perso.  |  2 programmes") and changed


def test_only_ticked_leftovers_are_removed(uninstall, ui, monkeypatch):
    from supcleaner.gui import uninstall_page
    kept, gone = un.Leftover("Dossier", "C:/a", 10), un.Leftover("Dossier", "C:/b", 2048)
    monkeypatch.setattr(uninstall_page, "LeftoverDialog",
                        lambda *_a: SimpleNamespace(exec=lambda: True, selected=lambda: [gone]))
    removed = []
    monkeypatch.setattr(un, "remove_leftover", removed.append)
    uninstall._show_leftovers(uninstall.programs[0], [kept, gone], True)
    assert removed == [gone] and uninstall.status.text().startswith("1 reste(s) supprimé(s), 2.0 Ko.")
    assert ui.history.runs[0][1].per_rule == {"Perso › Dossier": 2048}


def test_missing_uninstaller_offers_the_leftovers(uninstall, ui, monkeypatch):
    monkeypatch.setattr(un, "uninstaller_missing", lambda p: True)
    seen = []
    monkeypatch.setattr(uninstall, "_find_leftovers", lambda p, after_uninstall: seen.append((p.name, after_uninstall)))
    select(uninstall.t_prog, "Perso")
    uninstall.btn_un.click()
    assert seen == [("Perso", False)] and "n'existe plus" in ui.asked[0]


# ------------------------------------------------------------------ Points de restauration, disques
def test_restore_points_never_offers_the_last_one(ui, monkeypatch):
    from supcleaner.gui import system_pages
    from supcleaner.system import restore
    pts = [restore.RestorePoint(n, f"p{n}", "Manuel", datetime(2026, 12, n)) for n in (1, 2, 3)]
    monkeypatch.setattr(restore, "status", lambda: (True, "C"))
    monkeypatch.setattr(restore, "list_points", lambda: pts)
    deleted = []
    monkeypatch.setattr(restore, "delete", lambda seqs, points: deleted.append(seqs) or seqs)
    page = ui.keep(system_pages.RestorePage(True))
    page.refresh()
    assert texts(page.table) == ["3", "2", "1"] and "activée" in page.prot.text() and page.btn_enable.isHidden()
    select(page.table, "3")
    page.btn_del.click()
    assert not ui.asked and "le plus récent" in page.status.text()
    select(page.table, "3", "1")
    page.btn_del.click()
    assert deleted == [[1]] and page.status.text() == "1 point(s) supprimé(s)."
    monkeypatch.setattr(restore, "create", lambda _d: pts[2])
    page.btn_new.click()
    assert ui.told == ["Point n° 3 créé."] and page.btn_new.isEnabled()


def test_restore_points_without_admin_says_not_read(ui):
    from supcleaner.gui import system_pages
    page = ui.keep(system_pages.RestorePage(False))
    page.refresh()
    assert "non lue" in page.prot.text() and not page.btn_del.isEnabled()


def volumes():
    from supcleaner.system import disks
    return [disks.Volume("C", "", "NTFS", 1000, 400, "SSD", "NVMe", False, True),
            disks.Volume("D", "Photos", "NTFS", 1000, 500, "HDD", "SATA", False, False)]


def test_optimize_page(ui, monkeypatch):
    from supcleaner.gui import system_pages
    from supcleaner.system import disks
    monkeypatch.setattr(disks, "volumes", volumes)
    monkeypatch.setattr(disks, "trim_enabled", lambda: False)
    monkeypatch.setattr(disks, "schedule", lambda: disks.Schedule(True, None, None))
    page = ui.keep(system_pages.OptimizePage(True))
    page.refresh()
    assert page.selected_volume().letter == "C"                    # le disque de Windows par défaut
    assert "TRIM est désactivé" in page.info.text() and "dernière exécution : jamais" in page.info.text()
    asked = []
    monkeypatch.setattr(disks, "optimize", lambda letter, progress, cancel: asked.append(letter) or progress(" 50 % ") or 0)
    page.btn_go.click()
    assert asked == ["C"] and "50 %" in page.log.toPlainText() and page.log.toPlainText().endswith("Terminé.")

    def boom(*_a):
        raise RuntimeError("refusé")
    monkeypatch.setattr(disks, "optimize", boom)
    page.btn_go.click()
    assert page.log.toPlainText().endswith("Erreur : refusé") and page.btn_go.isEnabled()


def test_optimize_page_refuses_a_fat32_usb_key(ui, monkeypatch):
    from supcleaner.gui import system_pages
    from supcleaner.system import disks
    key = disks.Volume("E", "", "FAT32", 4, 2, "", "USB", True, False)
    monkeypatch.setattr(disks, "volumes", lambda: volumes() + [key])
    monkeypatch.setattr(disks, "trim_enabled", lambda: True)
    monkeypatch.setattr(disks, "schedule", lambda: None)
    page = ui.keep(system_pages.OptimizePage(True))
    page.refresh()
    assert page.btn_go.isEnabled() and page.reason.isHidden()
    page.table.selectRow(texts(page.table).index("E:"))
    assert not page.btn_go.isEnabled() and "FAT32" in page.reason.text() and not page.reason.isHidden()
    page._start_busy(True); page._start_busy(False)
    assert not page.btn_go.isEnabled()                             # la fin d'une opération ne le réactive pas
    page.table.selectRow(texts(page.table).index("D:"))
    assert page.btn_go.isEnabled() and page.reason.isHidden()
    page._start_busy(True)
    page.table.selectRow(texts(page.table).index("C: (Windows)"))
    assert not page.btn_go.isEnabled()                             # une seule opération à la fois
    page._start_busy(False)
    monkeypatch.setattr(disks, "optimize", lambda *_a: disks.NOT_SUPPORTED)
    page.btn_go.click()
    assert page.log.toPlainText().endswith("l'optimisation de ce lecteur.")


@pytest.mark.parametrize("letter, button, wiped", [("D", "Annuler", []), ("D", "Effacer", ["D"]), ("C", "Effacer quand même", ["C"])])
def test_wipe_page_avoids_the_ssd_and_asks(ui, monkeypatch, letter, button, wiped):
    from supcleaner.gui import system_pages
    from supcleaner.system import disks, wipe
    monkeypatch.setattr(disks, "volumes", volumes)
    done, clicked = [], []
    monkeypatch.setattr(wipe, "wipe_free_space", lambda v, progress, cancel: done.append(v.letter) or 0)
    monkeypatch.setattr(QMessageBox, "exec",
                        lambda box: clicked.append(next(b for b in box.buttons() if b.text() == button)))
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda box: clicked[-1])
    page = ui.keep(system_pages.WipePage(True))
    page.refresh()
    assert page.selected_volume().letter == "D"                    # jamais le SSD d'office
    page.table.selectRow(texts(page.table).index("C: (Windows)" if letter == "C" else "D:"))
    page.btn_go.click()
    assert done == wiped and (not wiped or f"Effacement de {letter}: terminé." == page.status.text())


# ------------------------------------------------------------------ Performances
def test_sleep_page_warns_about_hardware(ui, monkeypatch):
    from supcleaner.gui import perf_pages
    from supcleaner.perf import optimizer as opt
    from supcleaner.perf.processes import Proc
    p = lambda name: [Proc(1, name, f"C:/{name}", 50, 1.0, 1.0, False)]
    groups = [opt.AppGroup("son", "Pilote audio", procs=p("a.exe"), caution=True), opt.AppGroup("dodo", "Endormi", sleeping=True)]
    monkeypatch.setattr(opt, "collect", lambda: groups)
    slept, woken = [], []
    monkeypatch.setattr(opt, "sleep", lambda g: slept.append(g.key) or [])
    monkeypatch.setattr(opt, "wake", lambda key: woken.append(key) or ["service refusé"])
    page = ui.keep(perf_pages.PerformancePage(True))
    page.refresh()
    assert "2 programme(s) ; 1 en veille" in page.status.text()
    page.table.clearSelection()
    page.btn_sleep.click(); page.btn_wake.click()
    assert not ui.asked and not woken
    select(page.table, "Pilote audio")
    ui.answer = QMessageBox.No
    page.btn_sleep.click()
    assert not slept and "composant matériel ou de sécurité" in ui.asked[0] and "rien ne le lance" in ui.asked[0]
    ui.answer = QMessageBox.Yes
    page.btn_sleep.click()
    assert slept == ["son"]
    select(page.table, "Endormi")
    page.btn_wake.click()
    assert woken == ["dodo"] and ui.told == ["service refusé"]


def test_game_mode_page(ui, monkeypatch):
    from supcleaner.gui import perf_pages
    from supcleaner.perf import gamemode as gm, processes
    procs = [processes.Proc(n, name, f"C:/{name}", 50, 1.0, 1.0, False) for n, name in ((1, "maj.exe"), (2, "jeu.exe"))]
    monkeypatch.setattr(processes, "list_user_processes", lambda: procs)
    state = {"on": False}
    monkeypatch.setattr(gm, "windows_game_mode", lambda: True)
    monkeypatch.setattr(gm, "load_state", lambda: None)
    monkeypatch.setattr(gm, "suggested", lambda p: p.name == "maj.exe")
    monkeypatch.setattr(gm, "can_suspend", lambda p: (True, ""))
    monkeypatch.setattr(gm, "is_active", lambda: state["on"])
    chosen = []

    def start(ps, use_power_plan):
        chosen.extend(p.name for p in ps); state["on"] = True
        return [], "Performances élevées."
    monkeypatch.setattr(gm, "start", start)
    monkeypatch.setattr(gm, "stop", lambda: state.update(on=False) or [])
    page = ui.keep(perf_pages.GameModePage())
    page.refresh()
    page.btn.click()
    assert chosen == ["maj.exe"] and page.btn.text() == "Arrêter le mode jeu" and not page.table.isEnabled()
    page.btn.click()
    assert not state["on"] and page.btn.text() == "Activer le mode jeu" and page.table.isEnabled()


# ------------------------------------------------------------------ Pilotes, Windows Update
def test_drivers_page(ui, monkeypatch):
    from datetime import date
    from supcleaner.gui.updates_pages import DriversPage
    from supcleaner.updates import drivers as dv
    from supcleaner.gui.common import checked_data
    up = SimpleNamespace(id="u1", title="Wi-Fi", category="Réseau", provider="Intel", date=date(2026, 1, 1), size=10)
    monkeypatch.setattr(dv, "inventory", lambda: [SimpleNamespace(device="Carte", category="Réseau", version="1", provider="Intel",
                                                                  date=date(2015, 1, 1), age_years=lambda: 11.0)])
    monkeypatch.setattr(dv, "problems", lambda: [SimpleNamespace(device="X", category="", meaning="absent", code=28)])
    monkeypatch.setattr(dv, "available_updates", lambda: [up])
    installed = []
    monkeypatch.setattr(dv, "install", lambda ids: installed.append(ids) or ("1 pilote installé", True))
    page = ui.keep(DriversPage(True))
    page.refresh()
    assert page.tabs.tabText(1) == "Problèmes (1)" and texts(page.t_pb, 2) == ["absent (code 28)"]
    assert checked_data(page.t_up) == []                           # aucun pilote coché d'office
    page.btn_go.click()
    assert not ui.asked
    page.t_up.item(0, 0).setCheckState(Qt.Checked)
    ui.answer = QMessageBox.No
    page.btn_go.click()
    assert installed == [] and "point de restauration" in ui.asked[0]
    ui.answer = QMessageBox.Yes
    page.btn_go.click()
    assert installed == [["u1"]] and "Redémarrez le PC" in page.status.text()


def test_windows_updates_open_the_windows_page(ui, monkeypatch):
    from supcleaner.gui.updates_pages import SoftwarePage
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    page = ui.keep(SoftwarePage(True))
    page._fill_win([SimpleNamespace(title="Cumulative", kb="KB1", severity="Critique", size=0, recommended=True)])
    page.tabs.setCurrentIndex(1)
    page.btn_go.click()
    assert opened == ["ms-settings:windowsupdate-action"] and page.tabs.tabText(1) == "Windows Update (1)"
    page._log("\r██████▒▒  10 MB / 20 MB\r   - \rTerminé\rTerminé")
    assert page.log.toPlainText().splitlines() == ["10 MB / 20 MB", "Terminé"]


# ------------------------------------------------------------------ Paramètres
def test_tools_are_on_one_line_with_the_diagnostic_on_the_right(ui, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QPushButton
    from supcleaner.core import diagnostic
    from supcleaner.core.config import Settings
    from supcleaner.gui.settings_page import SettingsPage
    page = ui.keep(SettingsPage(Settings(), True))
    page.resize(1100, 900); page.show(); QApplication.processEvents()
    box = page.btn_diag.parentWidget()
    row = sorted((b for b in box.findChildren(QPushButton) if b.isVisible()), key=lambda b: b.x())
    assert len(row) == 4 and row[-1] is page.btn_diag and len({b.y() for b in row}) == 1
    assert box.width() - page.btn_diag.geometry().right() < 30             # collé au bord droit
    monkeypatch.setattr(diagnostic, "build", lambda admin, s, cleaner, progress: progress("Analyse") or "# Rapport")
    target = tmp_path / "d.md"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a: (str(target), ""))
    page.btn_diag.click()
    assert target.read_text(encoding="utf-8") == "# Rapport" and page.btn_diag.isEnabled()

    def boom(*_a, **_k):
        raise RuntimeError("raté")
    monkeypatch.setattr(diagnostic, "build", boom)
    page.btn_diag.click()
    assert page.tools_status.text() == "Échec du diagnostic : raté" and page.btn_diag.isEnabled()
    page.hide()


# ------------------------------------------------------------------ Lancement
def test_self_test_command(monkeypatch):
    from supcleaner import __main__ as entry
    monkeypatch.setattr(entry.logmod, "setup", lambda: None)
    monkeypatch.setattr(entry.sys, "argv", ["supcleaner", "--self-test"])
    monkeypatch.setattr(entry, "self_test", lambda: 0)
    assert entry.main() == 0

    def boom():
        raise RuntimeError("fichier oublié")
    monkeypatch.setattr(entry, "self_test", boom)
    assert entry.main() == 1                               # un code d'erreur, pas une fenêtre qui attend un clic


def test_admin_request_replaces_this_window(monkeypatch):
    from supcleaner import __main__ as entry
    monkeypatch.setattr(entry.logmod, "setup", lambda: None)
    monkeypatch.setattr(entry.logmod, "install_qt_handler", lambda: None)
    monkeypatch.setattr(entry.sys, "argv", ["supcleaner", "--admin"])
    monkeypatch.setattr(entry, "is_admin", lambda: False)
    monkeypatch.setattr(entry, "relaunch_as_admin", lambda: True)
    monkeypatch.setattr(entry, "MainWindow", lambda *_a: pytest.fail("deuxième fenêtre ouverte"))
    assert entry.main() == 0


@pytest.fixture
def launch(monkeypatch):
    """main() sans vraie fenêtre, ni raccourci, ni boucle d'événements : note ce qui est appelé."""
    from supcleaner import __main__ as entry
    app = QApplication.instance() or QApplication([])
    calls = []
    window = SimpleNamespace(reveal=lambda: calls.append("fenêtre"), start=lambda: True, still_running=lambda: False)
    fake_app = SimpleNamespace(setApplicationName=lambda _n: None, setWindowIcon=lambda _i: None, exec=lambda: 7)
    for name, value in (("QApplication", lambda _argv: fake_app), ("MainWindow", lambda _admin: window),
                        ("is_admin", lambda: False), ("_fix_shortcuts_later", lambda: calls.append("raccourcis")),
                        ("_clean_update_later", lambda: calls.append("ancienne version")),
                        # sans ceci, un test qui se fait passer pour l'exe ouvre une vraie demande de droits sous Windows
                        ("relaunch_as_admin", lambda: calls.append("droits demandés"))):
        monkeypatch.setattr(entry, name, value)
    monkeypatch.setattr(entry.logmod, "setup", lambda: None)
    monkeypatch.setattr(entry.logmod, "install_qt_handler", lambda: None)
    monkeypatch.setattr(entry.french, "install", lambda _app: calls.append("français"))
    monkeypatch.setattr(entry.theme, "apply", lambda _app, name: calls.append(name))
    monkeypatch.setattr(entry.Settings, "load", lambda: SimpleNamespace(theme="light"))
    monkeypatch.setattr(entry.sys, "argv", ["supcleaner"])
    monkeypatch.setattr(entry.sys, "platform", "linux")
    return SimpleNamespace(entry=entry, calls=calls, window=window, app=app)


def test_normal_launch(launch):
    assert launch.entry.main() == 7
    assert launch.calls == ["français", "light", "fenêtre", "ancienne version"]


def test_launch_stops_if_the_window_says_so(launch):
    launch.window.start = lambda: False
    assert launch.entry.main() == 0


def test_windows_gives_one_taskbar_icon(launch, monkeypatch):
    import ctypes
    ids = []
    shell = SimpleNamespace(SetCurrentProcessExplicitAppUserModelID=ids.append)
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(shell32=shell), raising=False)
    monkeypatch.setattr(launch.entry.sys, "platform", "win32")
    assert launch.entry.main() == 7
    assert ids == [launch.entry.APP_ID] and "raccourcis" in launch.calls


def test_exe_leaves_its_folder_and_never_hangs_on_exit(launch, monkeypatch):
    """Rester dans son dossier empêcherait la mise à jour ; attendre une tâche de fond garderait l'exe verrouillé."""
    entry, folders = launch.entry, []
    monkeypatch.setattr(entry.sys, "frozen", True, raising=False)
    monkeypatch.setattr(entry.os, "chdir", folders.append)
    monkeypatch.setattr(entry.logging, "shutdown", lambda: None)

    def leave(code):
        raise SystemExit(code)
    monkeypatch.setattr(entry.os, "_exit", leave)
    launch.window.still_running = lambda: True
    with pytest.raises(SystemExit) as stop:
        entry.main()
    assert stop.value.code == 7 and folders == [entry.os.path.expanduser("~")]
    assert "droits demandés" in launch.calls and "fenêtre" in launch.calls       # refusés : mode limité


def test_update_command_does_not_open_a_window(launch, monkeypatch):
    argv = ["supcleaner", launch.entry.updater.INSTALL, "dossier"]
    monkeypatch.setattr(launch.entry.sys, "argv", argv)
    monkeypatch.setattr(launch.entry.updater, "install", lambda args: 3 if args is argv else 1)
    assert launch.entry.main() == 3 and launch.calls == []


def test_background_tasks_of_the_launch(monkeypatch):
    import threading
    from supcleaner import __main__ as entry
    from supcleaner.core import shortcut
    done = []

    class Now:                                             # une tâche de fond qui s'exécute tout de suite
        def __init__(self, target, daemon):
            assert daemon                                  # n'empêche jamais la fermeture
            self.start = target
    monkeypatch.setattr(threading, "Thread", Now)
    monkeypatch.setattr(entry.updater, "clean_up", lambda: done.append("ménage"))

    def refused():
        done.append("raccourcis")
        raise OSError("refusé")
    monkeypatch.setattr(shortcut, "fix_existing", refused)
    entry._clean_update_later()
    entry._fix_shortcuts_later()                           # l'erreur est notée dans le journal, sans plus
    assert done == ["ménage", "raccourcis"]


@pytest.mark.parametrize("missing", [False, True])
def test_self_test_really_checks(launch, monkeypatch, missing):
    entry = launch.entry
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setattr(entry, "QApplication", lambda _argv: launch.app)
    monkeypatch.setattr(entry.french, "install", lambda _app: True)
    launch.window.stack = SimpleNamespace(count=lambda: 20)
    if missing:
        monkeypatch.setattr(entry, "ICON", "absente.ico")
    assert entry.self_test() == int(missing)


@pytest.mark.parametrize("name", ["dark", "light"])
def test_themes(name):
    """Texte et fond doivent rester bien distincts, et les cases à cocher avoir leur dessin."""
    from pathlib import Path
    from PySide6.QtGui import QPalette
    from supcleaner.gui import theme
    app = QApplication.instance() or QApplication([])
    before = app.style().objectName(), app.palette(), app.styleSheet()
    try:
        theme.apply(app, name)
        light = {r: app.palette().color(r).lightness() for r in (QPalette.Text, QPalette.Base)}
        assert (light[QPalette.Text] > light[QPalette.Base]) is (name == "dark")
        assert abs(light[QPalette.Text] - light[QPalette.Base]) > 120
        for image in ("check.svg", "partial.svg"):
            assert image in app.styleSheet() and Path(theme.__file__).with_name(image).is_file()
    finally:
        app.setStyle(before[0]); app.setPalette(before[1]); app.setStyleSheet(before[2])


# ------------------------------------------------------------------ Doublons
@pytest.fixture
def duplicates(ui, tmp_path):
    from supcleaner.gui.duplicates_page import DuplicatesPage
    for path, age in (("a/photo.jpg", 300), ("b/photo - Copie.jpg", 200), ("c/d/photo.jpg", 100), ("a/seul.txt", 0)):
        f = tmp_path / "racine" / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"s" * 5000 if "seul" in path else b"p" * 4096)
        t = datetime(2026, 1, 1).timestamp() - age
        os.utime(f, (t, t))
    page = ui.keep(DuplicatesPage(ui.history))
    page.roots.clear(); page.roots.addItem(str(tmp_path / "racine")); page.min_kb.setValue(1)
    page.btn.click()
    return page


def ticked(page):
    return sorted(os.path.basename(p) for p in page._selected())


def test_duplicates_search(duplicates):
    assert duplicates.summary.text().startswith("1 groupes de doublons, 8.0 Ko récupérables · 4 fichiers examinés")
    head = duplicates.tree.topLevelItem(0)
    assert head.text(0) == "3 copies de « photo.jpg »" and head.childCount() == 3 and duplicates.btn.isEnabled()
    duplicates.tree.setCurrentItem(head.child(0))
    assert "photo" in duplicates.compare.toPlainText()


def test_one_copy_always_stays(duplicates, ui, monkeypatch):
    head = duplicates.tree.topLevelItem(0)
    for i in range(3):
        head.child(i).setCheckState(0, Qt.Checked)
    assert len(ticked(duplicates)) == 2 and "Au moins un exemplaire" in duplicates.summary.text()
    duplicates._set_all(False)
    assert ticked(duplicates) == [] and duplicates.btn_del.text() == "Mettre à la Corbeille"
    duplicates.btn_del.click()
    assert not ui.asked                                    # rien de coché : aucune question
    for index, kept in ((0, "a"), (1, "d")):               # le plus ancien, le plus récent
        duplicates.keep.setCurrentIndex(index); duplicates._auto()
        assert kept not in {os.path.basename(os.path.dirname(p)) for p in duplicates._selected()}
        assert len(duplicates._selected()) == 2
    duplicates._set_all(False)
    duplicates.keep.setCurrentIndex(3)                     # « celui d'un dossier choisi »
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_a: "")
    duplicates._auto()
    assert ticked(duplicates) == []
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_a: os.path.join(duplicates.roots.item(0).text(), "b"))
    duplicates._auto()
    assert ticked(duplicates) == ["photo.jpg", "photo.jpg"]


def test_duplicates_deletion(duplicates, ui, monkeypatch):
    from supcleaner.gui import duplicates_page
    binned = []

    def delete(groups, selected):
        binned.append(set(selected))
        groups[0].files = [f for f in groups[0].files if f.path not in selected]
        return 2, 8192, ["x : modifié depuis"]
    monkeypatch.setattr(duplicates_page.dup, "delete", delete)
    duplicates._auto()
    ui.answer = QMessageBox.No
    duplicates.btn_del.click()
    assert not binned and "Envoyer 2 fichier(s) à la Corbeille (8.0 Ko)" in ui.asked[0]
    ui.answer = QMessageBox.Yes
    duplicates.btn_del.click()
    assert len(binned[0]) == 2 and duplicates.tree.topLevelItemCount() == 0
    assert duplicates.summary.text() == "2 doublon(s) envoyé(s) à la Corbeille (8.0 Ko). 1 ignoré(s) : x : modifié depuis"
    assert ui.history.runs[0][0] == "doublons"


def test_refused_deletion_changes_nothing(duplicates, ui, monkeypatch):
    from supcleaner.gui import duplicates_page

    def refuse(_groups, _selected):
        raise ValueError("toutes les copies seraient supprimées")
    monkeypatch.setattr(duplicates_page.dup, "delete", refuse)
    duplicates._auto()
    duplicates.btn_del.click()
    assert ui.told == ["toutes les copies seraient supprimées"] and not ui.history.runs
    assert duplicates.tree.topLevelItem(0).childCount() == 3


def test_identical_folders_and_folder_list(duplicates, ui, monkeypatch, tmp_path):
    for name in ("Photos", "Photos - Copie"):
        for i in range(2):
            f = tmp_path / "racine2" / name / f"{i}.bin"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(bytes([65 + i]) * 3000)
    duplicates.roots.item(0).setSelected(True)
    duplicates._remove_root()
    duplicates.btn.click()
    assert ui.told == ["Ajoutez au moins un dossier."]
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_a: str(tmp_path / "racine2"))
    duplicates._add_root()
    duplicates.mode.setCurrentIndex(1)
    duplicates.btn.click()
    head = duplicates.tree.topLevelItem(0)
    assert head.text(0) == "2 copies du dossier « Photos »" and head.text(3) == "2 fichiers par copie"


def test_duplicates_error_and_details(duplicates, ui, monkeypatch):
    from supcleaner.gui import duplicates_page
    st_ = duplicates_page.dup.DupStats(skipped_small=1, skipped_empty=2, skipped_cloud=3, hardlinks=4, cancelled=True)
    duplicates._done(([], st_))
    text = duplicates.summary.text()
    assert text.startswith("Recherche interrompue") and "2 fichiers vides" in text and "3 fichiers OneDrive" in text \
        and "4 liens physiques" in text

    def boom(*_a, **_k):
        raise RuntimeError("disque retiré")
    monkeypatch.setattr(duplicates_page.dup, "find", boom)
    duplicates.btn.click()
    assert ui.told[-1] == "disque retiré" and duplicates.btn.isEnabled()


# ------------------------------------------------------------------ Bilan de santé
@pytest.fixture
def bilan(ui, monkeypatch):
    from supcleaner import health
    from supcleaner.gui import health_page
    saved = []
    monkeypatch.setattr(health, "load_last", lambda: {"score": 88, "date": "2026-12-30T10:05:00", "admin": False})
    monkeypatch.setattr(health, "save_last", lambda checks, is_admin: saved.append((len(checks), is_admin)))
    page = ui.keep(health_page.HealthPage(True))
    page.saved = saved
    return page


def line(page, fix):
    """Affiche une seule vérification, avec ce bouton, et la sélectionne."""
    from supcleaner import health
    page._fill([health.Check("Windows", "Essai", "warn", "x", fix=fix)])


def test_health_run(bilan, monkeypatch):
    from supcleaner import health
    assert bilan.counts.text() == "Dernier bilan : 88/100, le 30/12/2026 à 10:05 (partiel, sans droits administrateur)."
    checks = [health.Check("Sécurité", "Bon", "ok", ""), health.Check("Windows", "Moyen", "warn", "x", "Faites ceci"),
              health.Check("Stockage", "Grave", "bad", "y", "Faites cela", "Rappel", "Critère Microsoft")]
    monkeypatch.setattr(health, "collect", lambda admin, progress: progress("registre") or checks)
    bilan.btn_run.click()
    assert bilan.score.text() == str(health.score(checks)) and bilan.btn_run.isEnabled() and bilan.saved == [(3, True)]
    assert "Grave" in bilan.tree.currentItem().text(0)              # le plus grave est montré d'abord
    for part in ("Faites cela", "Rappel", "Critère Microsoft"):
        assert part in bilan.detail.text()
    bilan.tree.setCurrentItem(bilan.tree.topLevelItem(0))
    assert "Sélectionnez une ligne" in bilan.detail.text() and bilan.btn_fix.isHidden()

    def boom(_admin, progress):
        raise RuntimeError("WMI muet")
    monkeypatch.setattr(health, "collect", boom)
    bilan.btn_run.click()
    assert bilan.status.text() == "Erreur : WMI muet" and bilan.btn_run.isEnabled()


def test_every_fix_button_does_something(bilan, monkeypatch):
    """Un bouton du bilan ajouté sans son action ne ferait rien au clic."""
    from supcleaner import health
    from supcleaner.gui import health_page
    done = []
    bilan.open_page.connect(done.append)
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: done.append(url.toString()))
    monkeypatch.setattr(health_page.sysbin, "launch", done.append)
    for name in ("_repair", "_show_key", "_open_firmware"):
        monkeypatch.setattr(bilan, name, lambda n=name: done.append(n))
    monkeypatch.setattr(bilan, "_set_fast", done.append)
    for fix in health.FIXES:
        done.clear()
        line(bilan, fix)
        assert not bilan.btn_fix.isHidden() and bilan.btn_fix.isEnabled(), fix
        bilan.btn_fix.click()
        assert len(done) == 1, fix


def test_fast_start_change_updates_its_line(bilan, monkeypatch):
    from supcleaner import health
    from supcleaner.gui import health_page
    answers = [None, SimpleNamespace(on=False, hibernation=True, managed=False)]
    monkeypatch.setattr(health_page, "ask_and_set", lambda _parent, on: answers.pop(0))
    bilan.checks = [health.Check("Performances", "Démarrage rapide", "info", "activé", fix="fast_off")]
    bilan._fill(bilan.checks)
    bilan._set_fast(False)
    assert bilan.checks[0].value == "activé"               # question refusée
    bilan._set_fast(False)
    assert bilan.checks[0].value == "désactivé" and "Démarrage rapide" in bilan.tree.currentItem().text(0)


def test_recovery_key_is_shown_but_never_saved(bilan, ui, monkeypatch):
    from supcleaner.gui.health_page import repair
    shown = []
    monkeypatch.setattr(QMessageBox, "exec", lambda box: shown.append(box.text()))
    monkeypatch.setattr(repair, "recovery_keys", lambda: ["111111-222222"])
    bilan._show_key()
    assert "111111-222222" in shown[0] and "nulle part" in shown[0]
    monkeypatch.setattr(repair, "recovery_keys", lambda: [])
    bilan._show_key()
    assert "Aucune clé" in ui.told[0]

    def boom():
        raise RuntimeError("refusé")
    monkeypatch.setattr(repair, "recovery_keys", boom)
    bilan._show_key()
    assert ui.told[1] == "Lecture impossible : refusé"


def test_repair_shows_its_progress(bilan, ui, monkeypatch):
    from supcleaner.gui.health_page import repair

    def run(progress, cancel):
        progress(0, 40, "Image vér"); progress(0, 100, "ifiée\r\n[==  40.0% ]\r\n")
        bilan._repair()                                    # deuxième clic pendant la réparation : sans effet
        progress(1, None, "Aucune violation")
        bilan.btn_stop.click()
        assert cancel.is_set() and not bilan.btn_stop.isEnabled()
        return [repair.StepResult("DISM", 0, "réparée", True)]
    monkeypatch.setattr(repair, "run", run)
    ui.answer = QMessageBox.No
    bilan.btn_repair.click()
    assert bilan.rep.isHidden() and not bilan.repairing
    ui.answer = QMessageBox.Yes
    bilan.btn_repair.click()
    log = bilan.log.toPlainText().splitlines()
    assert len(ui.asked) == 2 and "Image vérifiée" in log and "Aucune violation" in log and "[==  40.0% ]" not in log
    assert log[-2:] == ["✅ DISM : réparée", "Arrêté à votre demande."] and "Redémarrez le PC" in ui.told[0]
    assert not bilan.repairing and bilan.btn_repair.isEnabled() and bilan.rep_bar.value() == 100


def test_repair_error_or_missing_source(bilan, ui, monkeypatch):
    from supcleaner.gui.health_page import repair

    def boom(_progress, _cancel):
        raise RuntimeError("DISM introuvable")
    monkeypatch.setattr(repair, "run", boom)
    bilan.btn_repair.click()
    assert bilan.log.toPlainText().endswith("Erreur : DISM introuvable") and bilan.btn_repair.isEnabled()
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    monkeypatch.setattr(repair, "run", lambda _p, _c: [repair.StepResult("DISM", 0x800F0915, "source introuvable", False)])
    bilan.btn_repair.click()
    assert opened == ["ms-settings:recovery"] and "Réinstaller maintenant" in ui.asked[-1]
