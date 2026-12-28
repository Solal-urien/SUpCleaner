"""Page Confidentialité : couper, rétablir la valeur d'origine, signaler un réglage réactivé."""
import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from supcleaner import health, privacy
from supcleaner.core import ps, registry


@pytest.fixture
def reg(monkeypatch):
    r = registry.FakeRegistry()
    monkeypatch.setattr(registry, "REG", r)
    return r


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def level(sid, extra=None):
    return next(st for st in privacy.states(extra) if st.setting.id == sid)


CHANGEABLE = [s for s in privacy.SETTINGS if s.changeable]


@pytest.mark.parametrize("s", CHANGEABLE, ids=lambda s: s.id)
@pytest.mark.parametrize("before", [None, 3])
def test_cut_then_restore_gives_back_the_exact_original(reg, s, before):
    reg.put(s.hive, s.path, {"Voisine": 7} | ({n: before for n in s.names} if before is not None else {}))
    original = reg.values(s.hive, s.path)
    privacy.cut(s)
    st = level(s.id)
    assert st.level == privacy.CUT and st.ours
    assert all(reg.values(s.hive, s.path)[n] == s.cut for n in s.names)
    privacy.restore(s)
    assert reg.values(s.hive, s.path) == original
    assert privacy.load_saved() == {}


def test_cutting_twice_keeps_the_first_original(reg):
    s = privacy.BY_ID["adid"]
    reg.put(s.hive, s.path, {"Enabled": 1})
    privacy.cut(s)
    reg.put(s.hive, s.path, {"Enabled": 5})        # changé entre-temps par quelqu'un d'autre
    privacy.cut(s)
    privacy.restore(s)
    assert reg.values(s.hive, s.path) == {"Enabled": 1}


def test_original_is_written_before_the_change(reg, monkeypatch):
    s = privacy.BY_ID["suggested"]
    seen = []
    monkeypatch.setattr(reg, "set_dword", lambda *a, **k: seen.append(privacy.load_saved()) or (_ for _ in ()).throw(
        PermissionError("refusé")))
    errors = privacy.apply(privacy.cut, [s, privacy.BY_ID[privacy.COPILOT]])
    assert len(errors) == 2 and "refusé" in errors[0]
    assert seen == [{"suggested": dict.fromkeys(s.names)}]


def test_damaged_backup_file_blocks_changes(reg):
    privacy._file().write_text("{abîmé", encoding="utf-8")
    s = privacy.BY_ID["adid"]
    with pytest.raises(RuntimeError, match="illisible"):
        privacy.cut(s)
    assert reg.values(s.hive, s.path) == {}


def test_unexpected_type_is_left_alone(reg):
    s = privacy.BY_ID["adid"]
    reg.put(s.hive, s.path, {"Enabled": "oui"})
    with pytest.raises(RuntimeError, match="type"):
        privacy.cut(s)
    assert reg.values(s.hive, s.path) == {"Enabled": "oui"} and privacy.load_saved() == {}


def test_diagnostics_follow_settings_when_no_policy(reg):
    assert level("diagnostics").level == privacy.UNKNOWN
    reg.put("HKLM", privacy.TELEMETRY_USER, {"AllowTelemetry": 3})
    assert level("diagnostics").level == privacy.OPEN
    reg.put("HKLM", privacy.TELEMETRY_USER, {"AllowTelemetry": 1})
    assert level("diagnostics").level == privacy.CUT and not level("diagnostics").ours


def test_partly_cut_setting_is_still_active(reg):
    s = privacy.BY_ID["suggested"]
    reg.put(s.hive, s.path, {s.names[0]: 0})
    assert level("suggested").level == privacy.OPEN


def test_recall_and_copilot_states(reg):
    assert level(privacy.RECALL, {"Npu": 0, "Copilot": 0}).level == privacy.NONE
    assert level(privacy.RECALL, {"Npu": 1, "Copilot": 1}).level == privacy.OPEN
    assert level(privacy.RECALL).level == privacy.OPEN               # NPU non lu : on ne conclut pas
    assert [level(privacy.COPILOT, e).level for e in (None, {"Copilot": 0}, {"Copilot": 1})] == [
        privacy.UNKNOWN, privacy.NONE, privacy.OPEN]


def test_collect_survives_powershell_failure(reg, monkeypatch):
    def boom(*a, **k):
        raise ps.PowerShellError("absent")
    monkeypatch.setattr(ps, "run_json", boom)
    assert len(privacy.collect()) == len(privacy.SETTINGS)


def _page(monkeypatch, admin):
    from supcleaner.gui import privacy_page
    monkeypatch.setattr(privacy_page.workers, "start",
                        lambda owner, fn, *a, on_done=None, **k: on_done(fn(*a)) if on_done else fn(*a))
    monkeypatch.setattr(privacy, "collect", lambda: privacy.states({"Npu": 1, "Copilot": 1}))
    page = privacy_page.PrivacyPage(admin)
    page.refresh()
    return page


def _select(page, *ids):
    from supcleaner.gui.common import restore_selection
    restore_selection(page.table, set(ids), str)


def test_page_cuts_and_restores(reg, app, monkeypatch):
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or QMessageBox.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    page = _page(monkeypatch, True)
    assert not page.btn_cut.isEnabled()
    _select(page, "adid", "recall", "copilot")
    page.btn_cut.click()
    assert "ne les fait pas revenir" in asked[0] and "Copilot" not in asked[0].split("⚠")[0]
    assert level("adid").level == level("recall").level == privacy.CUT
    assert not page.btn_cut.isEnabled() and page.btn_restore.isEnabled()      # la sélection est gardée
    page.btn_restore.click()
    assert level("adid").level == privacy.OPEN and privacy.load_saved() == {}


def test_page_without_admin_only_touches_the_account(reg, app, monkeypatch):
    page = _page(monkeypatch, False)
    _select(page, "recall")
    assert not page.btn_cut.isEnabled() and "administrateur" in page.detail.text()
    _select(page, "adid")
    assert page.btn_cut.isEnabled()


def test_copilot_opens_the_store_tab(reg, app, monkeypatch):
    from supcleaner.gui.main_window import MainWindow
    monkeypatch.setattr("supcleaner.gui.uninstall_page.UninstallPage.refresh", lambda self: None)
    w = MainWindow(False)
    w.privacy._fill(privacy.states({"Npu": 0, "Copilot": 1}))
    _select(w.privacy, "copilot")
    w.privacy.btn_windows.click()
    assert w.stack.currentWidget() is w.uninstall and w.uninstall.tabs.currentWidget() is w.uninstall.t_apps
    w.deleteLater(); app.processEvents()


def state(sid):
    return next(st for st in privacy.states(None) if st.setting.id == sid)


def windows_turns_back_on(reg, sid):
    s = privacy.BY_ID[sid]
    reg.put(s.hive, s.path, {n: 1 - s.cut for n in s.names})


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
