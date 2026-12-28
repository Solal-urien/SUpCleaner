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


def test_apps_installed_outside_the_store_are_listed(monkeypatch):
    """Le nouvel Outlook, installé par Microsoft sans passer par le Store, manquait dans la liste (1.4.0)."""
    rows = [{"Name": "Outlook", "Full": "Microsoft.OutlookForWindows_1_x64__8wekyb3d8bbwe", "Kind": "Developer"},
            {"Name": "Photos", "Full": "Microsoft.Windows.Photos_1_x64__8wekyb3d8bbwe", "Kind": "Store"}]
    asked = []
    monkeypatch.setattr(un.ps, "run_json", lambda script: asked.append(script) or rows)
    assert [(a.name, a.scope) for a in un.list_store_apps()] == [("Outlook", "Hors Store"), ("Photos", "Store")]
    # hors du Store : seulement ce qui figure dans le menu Démarrer
    assert "'Developer','Enterprise' -and $names[$_.PackageFamilyName]" in asked[0]
