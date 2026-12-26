"""1.1.0 : confidentialité, démarrage rapide, restauration à un instant donné."""
import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from supcleaner import health, privacy
from supcleaner.core import ps, registry
from supcleaner.system import faststart, hardware, pitr

GB = 1024 ** 3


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


# ----------------------------------------------------------------------------- démarrage rapide
def test_fast_startup_states(reg):
    assert faststart.status().on is None
    reg.put("HKLM", faststart.POWER, {faststart.NAME: 1})
    assert faststart.status() == faststart.FastStart(True)
    assert faststart.set_enabled(False).on is False
    assert faststart.set_enabled(True).on is True
    reg.put("HKLM", faststart.HIBERNATE, {"HibernateEnabled": 0})
    assert faststart.status() == faststart.FastStart(False, hibernation=False)
    with pytest.raises(RuntimeError):
        faststart.set_enabled(True)
    reg.put("HKLM", faststart.HIBERNATE, {"HibernateEnabled": 1})
    reg.put("HKLM", faststart.POLICY, {faststart.NAME: 0})
    assert faststart.status() == faststart.FastStart(False, managed=True)


def test_fast_startup_check_offers_the_opposite_and_never_scores():
    F = faststart.FastStart
    got = [health.fast_check(f) for f in (F(True), F(False), F(False, hibernation=False), F(True, managed=True), F(None))]
    assert [c.fix for c in got] == ["fast_off", "fast_on", "", "", ""]
    assert health.score([health.Check("Sécurité", "x", "ok", ""), *got]) == 100


def test_uptime_advice_depends_on_fast_startup():
    data = {"System": {"Boot": "2026-01-01T00:00:00+00:00"}}
    def hint(on):
        rows = hardware.parse(data, fast=faststart.FastStart(on))
        assert any(r.label == "Démarrage rapide" and r.about for r in rows) is (on is not None)
        return next(r.hint for r in rows if r.label == "Allumé depuis")
    assert "ne suffit pas" in hint(True) and "ne suffit pas" in hint(None) and "convient aussi" in hint(False)


# ----------------------------------------------------------------------------- instant donné
def test_volume_filter_reaches_powershell_with_its_quotes():
    assert """-Filter "DriveLetter='$env:SystemDrive'" -ErrorAction""" in pitr.SPACE_PS


def test_point_in_time_restore(reg, monkeypatch):
    monkeypatch.setattr(ps, "run_json", lambda *a, **k: [{"Used": 12 * GB}])
    assert pitr.status(True) == pitr.Pitr(False)
    reg.put("HKLM", pitr.KEY + r"\Settings")
    assert pitr.status(True) == pitr.Pitr(True, None, 12 * GB)
    reg.put("HKLM", pitr.KEY + r"\Settings", {"Active_UX": 1})
    assert pitr.status(False) == pitr.Pitr(True, True, None)          # sans droits : pas de lecture VSS
    c = health.pitr_check(pitr.status(True))
    assert c.level == "info" and "activée" in c.value and "12" in c.value and c.fix == "recovery"
    monkeypatch.setattr(ps, "run_json", lambda *a, **k: [{"Used": None}])
    assert pitr.status(True).used is None
    reg.put("HKLM", pitr.KEY + r"\Settings", {"Active_UX": 0})
    assert health.pitr_check(pitr.status(True)).value == "désactivée"


# ----------------------------------------------------------------------------- pages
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


def test_health_button_switches_fast_startup(reg, app, monkeypatch):
    from supcleaner.gui.health_page import HealthPage
    reg.put("HKLM", faststart.POWER, {faststart.NAME: 1})
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    page = HealthPage(True)
    page.checks = [health.fast_check(faststart.status())]
    page._fill(page.checks)
    page.tree.setCurrentItem(page.tree.topLevelItem(0).child(0))
    assert page.btn_fix.text() == "Désactiver le démarrage rapide"
    page.btn_fix.click()
    assert faststart.status().on is False and page.btn_fix.text() == "Activer le démarrage rapide"
