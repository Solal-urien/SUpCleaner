"""Restauration à un instant donné."""
import pytest

from supcleaner import health
from supcleaner.core import ps, registry
from supcleaner.system import pitr

GB = 1024 ** 3


@pytest.fixture
def reg(monkeypatch):
    r = registry.FakeRegistry()
    monkeypatch.setattr(registry, "REG", r)
    return r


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
