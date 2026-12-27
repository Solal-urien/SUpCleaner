"""1.2.0 : réglages réactivés, avis sur les applications du Store, démarrage rapide sur la page Démarrage."""
import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from supcleaner import health, privacy, storeapps, uninstaller as un
from supcleaner.core import registry
from supcleaner.system import faststart, hardware


@pytest.fixture
def reg(monkeypatch):
    r = registry.FakeRegistry()
    monkeypatch.setattr(registry, "REG", r)
    return r


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def state(sid):
    return next(st for st in privacy.states(None) if st.setting.id == sid)


def windows_turns_back_on(reg, sid):
    s = privacy.BY_ID[sid]
    reg.put(s.hive, s.path, {n: 1 - s.cut for n in s.names})


# ----------------------------------------------------------------------------- réglages réactivés
def test_reverted_setting_is_reported_until_cut_or_restored(reg):
    s = privacy.BY_ID["start"]
    assert privacy.reverted() == [] and not state("start").reverted
    privacy.cut(s)
    assert privacy.reverted() == []
    windows_turns_back_on(reg, "start")
    assert privacy.reverted() == [s] and state("start").text == "réactivé depuis"
    privacy.cut(s)
    assert privacy.reverted() == []
    windows_turns_back_on(reg, "start")
    privacy.restore(s)                       # choix assumé : l'alerte s'arrête
    assert privacy.reverted() == [] and not state("start").ours


def test_failed_change_is_not_seen_as_reverted(reg, monkeypatch):
    def refuse(*a, **k):
        raise PermissionError("refusé")
    monkeypatch.setattr(reg, "set_dword", refuse)
    assert privacy.apply(privacy.cut, [privacy.BY_ID["start"]])
    assert privacy.load_saved() == {} and privacy.reverted() == []


def test_half_done_change_keeps_the_original(reg, monkeypatch):
    s, real = privacy.BY_ID["edge"], reg.set_dword

    def second_fails(hive, path, name, data):
        if name == s.names[1]:
            raise PermissionError("refusé")
        real(hive, path, name, data)
    monkeypatch.setattr(reg, "set_dword", second_fails)
    assert privacy.apply(privacy.cut, [s])
    assert "edge" in privacy.load_saved()
    privacy.restore(s)
    assert reg.values(s.hive, s.path) == {}


def test_health_mentions_reverted_settings_without_scoring():
    s = privacy.BY_ID["start"]
    c = health.privacy_check([s])
    assert s.label in c.value and c.fix == "privacy" and health.privacy_check([]).fix == ""
    assert health.score([health.Check("Sécurité", "x", "ok", ""), c]) == 100


def test_menu_shows_the_number_of_reverted_settings(reg, app):
    from supcleaner.gui.main_window import MainWindow
    privacy.cut(privacy.BY_ID["start"])
    windows_turns_back_on(reg, "start")
    w = MainWindow(True)
    assert w._privacy_item.text().endswith("⚠ 1")
    w.privacy._fill(privacy.states(None))
    assert "réactivé" in w.privacy.status.text()
    privacy.cut(privacy.BY_ID["start"])
    w.privacy._fill(privacy.states(None))
    assert "⚠" not in w._privacy_item.text()
    w.show_page("privacy")
    assert w.stack.currentWidget() is w.privacy
    w.deleteLater(); app.processEvents()


def test_damaged_backup_does_not_prevent_opening(reg, app):
    from supcleaner.gui.main_window import MainWindow
    privacy._file().write_text("{abîmé", encoding="utf-8")
    w = MainWindow(True)
    w.deleteLater(); app.processEvents()


# ----------------------------------------------------------------------------- nouveaux réglages
def test_search_follows_the_switch_of_windows_settings(reg):
    assert state("bing").level == privacy.OPEN
    reg.put("HKCU", privacy.SEARCH_USER, {"IsWebSuggestionsEnabled": 0})
    assert state("bing").level == privacy.CUT and not state("bing").ours


def test_online_speech_is_off_until_accepted(reg):
    assert state("speech").level == privacy.CUT
    windows_turns_back_on(reg, "speech")
    assert state("speech").level == privacy.OPEN


def test_edge_without_policy_is_unknown_but_can_be_cut(reg):
    assert state("edge").level == privacy.UNKNOWN and not state("edge").reverted
    privacy.cut(privacy.BY_ID["edge"])
    assert state("edge").level == privacy.CUT


def test_scope_is_the_account_even_when_admin_is_needed(reg, app):
    from supcleaner.gui.privacy_page import PrivacyPage
    page = PrivacyPage(True)
    page._fill(privacy.states(None))
    scope = {page.table.item(r, 0).text(): page.table.item(r, 3).text() for r in range(page.table.rowCount())}
    assert scope[privacy.BY_ID["bing"].label] == "Votre compte" and scope[privacy.BY_ID["edge"].label] == "Tout le PC"


def test_policies_need_admin_even_for_the_account():
    need = {s.id for s in privacy.SETTINGS if s.needs_admin}
    assert need == {"diagnostics", "recall", "bing", "edge"}


def test_every_setting_is_documented_and_unique():
    assert len(privacy.BY_ID) == len(privacy.SETTINGS)
    places = [(s.hive, s.path.lower(), n) for s in privacy.SETTINGS for n in s.names]
    assert len(places) == len(set(places))
    assert all(len(s.about) > 60 and s.about.endswith(".") for s in privacy.SETTINGS)


# ----------------------------------------------------------------------------- applications du Store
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


# ----------------------------------------------------------------------------- démarrage rapide
def test_startup_page_switches_fast_startup(reg, app, monkeypatch):
    from supcleaner.gui.fast_start import FastStartBar
    reg.put("HKLM", faststart.POWER, {faststart.NAME: 1})
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    bar = FastStartBar(True)
    assert "activé" in bar.label.text() and bar.button.text().startswith("Désactiver")
    bar.button.click()
    assert faststart.status().on is False and bar.button.text().startswith("Activer")
    assert not FastStartBar(False).button.isEnabled()
    reg.put("HKLM", faststart.POLICY, {faststart.NAME: 1})
    bar.refresh()
    assert bar.button.isHidden() and "stratégie" in bar.label.text()


def test_nsa_wording():
    assert "NSA (agence de sécurité américaine)" in hardware.REBOOT_WHY
