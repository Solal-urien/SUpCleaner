"""Avis sur les applications du Store."""
import pytest
from PySide6.QtWidgets import QApplication

from supcleaner import storeapps, uninstaller as un
from supcleaner.core import registry


@pytest.fixture
def reg(monkeypatch):
    r = registry.FakeRegistry()
    monkeypatch.setattr(registry, "REG", r)
    return r


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("package, level", [
    ("Microsoft.MicrosoftSolitaireCollection_4.2_x64__8wekyb3d8bbwe", "safe"),
    ("king.com.CandyCrushSaga_1.0_x86__kgqvnymyfvs32", "safe"),
    ("A278AB0D.MarchofEmpires_1.0_x64__h6adky7gbf63m", "safe"),
    ("ActiproSoftwareLLC.562882FEEB491_1.0_x64__24pqs290vpjk0", "choice"),
    ("Microsoft.MicrosoftStickyNotes_6.0_x64__8wekyb3d8bbwe", "choice"),
    ("Microsoft.XboxIdentityProvider_12.0_x64__8wekyb3d8bbwe", "keep"),
    ("Inconnu.Application_1.0_x64__abc", ""),
    ("", ""),
])
def test_store_app_advice(package, level):
    assert storeapps.advice(package).level == level


def test_catalog_is_complete():
    assert len(storeapps.catalog()) > 150
    assert all(a.label and a.about for a in storeapps.catalog().values())


def test_store_tab_shows_the_advice(reg, app):
    from supcleaner.core.history import History
    from supcleaner.gui.uninstall_page import UninstallPage
    page = UninstallPage(History(), True)
    page.apps = [un.Program("Solitaire", store=True, package="Microsoft.MicrosoftSolitaireCollection_4_x64__8"),
                 un.Program("Connexion Xbox", store=True, package="Microsoft.XboxIdentityProvider_4_x64__8"),
                 un.Program("Autre", store=True, package="Autre.App_4_x64__8")]
    page.programs = [un.Program("Classique", hive="HKLM", key="c")]
    page._fill()
    col = page.t_apps.columnCount() - 1
    shown = {page.t_apps.item(r, 0).text(): page.t_apps.item(r, col) for r in range(3)}
    assert {k: v.text() for k, v in shown.items()} == {"Solitaire": "Sans risque", "Connexion Xbox": "À garder", "Autre": ""}
    assert "cartes" in shown["Solitaire"].toolTip()
    assert page.t_prog.columnCount() == col and page.t_prog.item(0, col - 1).text() == "64 bits"
    assert "⚠" in page._confirm_text(page.apps[1]) and "⚠" not in page._confirm_text(page.apps[0])


PEOPLE = {"Names": ["People", "Calendar", "Files"], "Name": "Microsoft.M365Companions", "Kind": "Developer",
          "Full": "Microsoft.M365Companions_2.2612.3001.0_x64__8wekyb3d8bbwe", "Version": "2.2612.3001.0"}
ROWS = [{"Names": ["Outlook"], "Name": "Microsoft.OutlookForWindows", "Kind": "Developer",
         "Full": "Microsoft.OutlookForWindows_1_x64__8wekyb3d8bbwe"},
        {"Names": "Photos", "Name": "Microsoft.Windows.Photos", "Full": "Microsoft.Windows.Photos_1_x64__8wekyb3d8bbwe",
         "Kind": "Store"},
        {"Names": [], "Name": "Editeur.MenuContextuel", "Full": "Editeur.MenuContextuel_1_x64__abc", "Kind": "Developer"},
        {"Names": None, "Name": "Microsoft.Codec", "Full": "Microsoft.Codec_1_x64__abc", "Kind": "Store"}, PEOPLE]


def test_apps_installed_outside_the_store_are_listed(monkeypatch):
    """Le nouvel Outlook, installé par Microsoft sans passer par le Store, manquait dans la liste (1.4.0)."""
    monkeypatch.setattr(un.ps, "run_json", lambda script: ROWS)
    companion = "Calendar, Files, People (Microsoft.M365Companions)"
    assert [(a.name, a.scope) for a in un.list_store_apps()] == [
        (companion, "Hors Store"), ("Microsoft.Codec", "Store"), ("Outlook", "Hors Store"), ("Photos", "Store")]
    # morceau d'un autre programme : seulement sur demande
    assert [a.name for a in un.list_store_apps(hidden=True) if a.hidden] == ["Editeur.MenuContextuel"]


def test_store_app_is_removed_by_its_full_name(monkeypatch):
    asked = []
    monkeypatch.setattr(un.ps, "run", lambda script, timeout=0: asked.append(script) or "")
    p = un.Program("Photos", store=True, package="Microsoft.Windows.Photos_1_x64__8")
    assert un.uninstall(p) == 0 and not un.uninstaller_missing(p) and not un.still_installed(p)
    assert asked[0] == "Remove-AppxPackage -Package 'Microsoft.Windows.Photos_1_x64__8'"


@pytest.mark.parametrize("name, pkg, version, expected", [
    ("Microsoft 365 companion apps", "Microsoft.365CompanionApps", "1", PEOPLE["Full"]),     # noms différents, même paquet
    ("Outil", "Editeur.Outil", "2", "outil64"), ("OUTIL", "Editeur.Outil", "1", "outil32"),
    ("Logiciel au nom très l", "Editeur.Long", "1", "long"),                                # nom coupé par winget
    ("Zoom Workplace (64-bit)", "Zoom.Zoom", "7", "zoom"),
    ("Product Portal", "Editeur.Portail", "Unknown", None), ("", "Rien.Du.Tout", "", None)])
def test_updates_are_found_in_the_uninstaller(name, pkg, version, expected):
    programs = [un.Program("Outil", version="1", key="outil32"), un.Program("Outil", version="2", key="outil64"),
                un.Program("Logiciel au nom très long et précis", key="long"), un.Program("Zoom Workplace", key="zoom"),
                un.Program("Portail", key="autre"), un._store_app(PEOPLE)]
    found = un.find_installed(name, pkg, version, programs)
    assert (found and (found.package or found.key)) == expected


def test_update_page_opens_the_uninstaller_on_the_right_line(reg, app, monkeypatch, tmp_path):
    from supcleaner.core.history import History
    from supcleaner.gui.uninstall_page import UninstallPage
    from supcleaner.gui.common import checked_data, selected_data
    from supcleaner.gui.updates_pages import SoftwarePage
    from supcleaner.updates import software as sw
    monkeypatch.setattr(sw, "data_dir", lambda: tmp_path)
    page, asked = SoftwarePage(True), []
    page.uninstall_asked.connect(asked.append)
    page.installed = un.list_programs() + [un._store_app(r) for r in ROWS]
    page._fill([sw.Upgrade("Microsoft 365 companion apps", "Microsoft.365CompanionApps", "1", "2", "winget"),
                sw.Upgrade("Menu", "Editeur.MenuContextuel", "1", "2", "winget"),
                sw.Upgrade("Product Portal", "Editeur.Portail", "Unknown", "1.4.9", "winget")])
    assert checked_data(page.table)[0].name == "Menu" and len(checked_data(page.table)) == 1      # ni abandonné, ni inconnu
    assert "Absent(s) du Désinstalleur : Product Portal." in page.status.text()
    for r in range(3):
        if page.table.item(r, 1).text() != "Product Portal":
            page.table.setCurrentCell(r, 1)
            page._uninstall()
    assert {p.package.split("_")[0] for p in asked} == {"Microsoft.M365Companions", "Editeur.MenuContextuel"}

    target = UninstallPage(History(), True)
    everything = [un._store_app(r) for r in ROWS]
    target._apps_done(everything)
    assert target.t_apps.rowCount() == 4                          # le morceau caché n'est pas listé d'ordinaire
    for p in asked:
        target.reveal(p)
        target._apps_done(everything)
        assert [x.uid for x in selected_data(target.t_apps)] == [p.uid]
        assert ("menu Démarrer" in target._confirm_text(p)) is p.hidden


def test_program_unknown_to_the_uninstaller_goes_through_winget(app, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QMessageBox
    from supcleaner.gui.updates_pages import SoftwarePage
    from supcleaner.updates import software as sw
    monkeypatch.setattr(sw, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(sw, "winget_path", lambda: "winget.exe")
    ran, answers = [], [QMessageBox.No, QMessageBox.Yes]
    monkeypatch.setattr(sw, "run_stream", lambda args, on_text, cancel: ran.append(args) or 0)
    monkeypatch.setattr("supcleaner.gui.workers.start", lambda _page, fn, on_done=None, **kw: on_done(fn(lambda _t: None)))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: answers.pop(0))
    page = SoftwarePage(True)
    monkeypatch.setattr(page, "refresh", lambda: None)
    page.installed = []
    page._fill([sw.Upgrade("Product Portal", "Editeur.Portail", "Unknown", "1.4.9", "winget")])
    page.table.setCurrentCell(0, 1)
    page._uninstall()
    assert ran == []                                             # refusé
    page._uninstall()
    assert ran[0][:5] == ["winget.exe", "uninstall", "--id", "Editeur.Portail", "--exact"]
    with pytest.raises(ValueError):
        sw.uninstall("x; calc", print)
