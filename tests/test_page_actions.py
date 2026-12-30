"""Pages : ce que fait chaque bouton, avec des données inventées et sans rien toucher sur le PC."""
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
    for tab, visible in ((0, "btn_off"), (2, "btn_svc"), (3, "btn_restore")):
        page.tabs.setCurrentIndex(tab)
        shown = {b for b in ("btn_off", "btn_svc", "btn_restore") if not getattr(page, b).isHidden()}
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
    page.tabs.setCurrentIndex(3)
    select(page.t_back, "n1", "n3", col=2)
    page.btn_restore.click()
    assert order == [2, 0]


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
