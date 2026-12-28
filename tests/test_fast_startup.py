"""Démarrage rapide de Windows."""
import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from supcleaner import health
from supcleaner.core import registry
from supcleaner.system import faststart


@pytest.fixture
def reg(monkeypatch):
    r = registry.FakeRegistry()
    monkeypatch.setattr(registry, "REG", r)
    return r


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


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
