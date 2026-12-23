"""0.13.1 : sans droits administrateur, une information refusée par Windows n'est pas un défaut."""
from datetime import datetime, timezone

import pytest

from supcleaner import health, startup
from supcleaner.core import diagnostic, ps
from supcleaner.system import hardware, restore
from supcleaner.updates import drivers, software

NOW = datetime(2026, 12, 23, tzinfo=timezone.utc)


@pytest.mark.parametrize("admin, level", [(False, "unknown"), (True, "bad")])
def test_missing_tpm_is_only_reported_with_admin_rights(admin, level):
    checks = health.security_checks({"Tpm": {"Present": False, "Ready": False, "Spec": ""}}, admin)
    c = next(c for c in checks if "TPM" in c.name)
    assert c.level == level and ("administrateur" in c.advice) is not admin


def test_restore_points_are_not_read_without_admin_rights(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("ne doit pas être lu")
    monkeypatch.setattr(ps, "run_json", lambda *a, **k: [])
    monkeypatch.setattr(hardware, "collect", lambda: [])       # aucun vrai outil Windows lancé par le test
    monkeypatch.setattr(startup, "collect", lambda with_signatures=True: ([], []))
    monkeypatch.setattr(drivers, "problems", lambda: [])
    monkeypatch.setattr(drivers, "available_updates", lambda: [])
    monkeypatch.setattr(software, "list_upgrades", lambda: [])
    monkeypatch.setattr(health, "temp_size", lambda: (0, False))
    monkeypatch.setattr(restore, "status", refuse)
    checks = health.collect(False, now=NOW)
    c = next(c for c in checks if c.name == "Points de restauration")
    assert c.level == "unknown" and "administrateur" in c.advice
    assert "non lus" in diagnostic._diag_restore(False)


def test_partial_check_is_labelled(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    health.save_last([health.Check("Windows", "x", "ok", "y")], is_admin=False)
    assert "partiel" in diagnostic._diag_health(health.load_last())[0]
    health.save_last([health.Check("Windows", "x", "ok", "y")])
    assert "partiel" not in diagnostic._diag_health(health.load_last())[0]


def test_library_versions_do_not_need_pip_metadata():
    assert all(diagnostic._ver(m)[0].isdigit() for m in ("PySide6", "psutil", "yaml"))
    assert diagnostic._ver("module_inexistant") == "absent"


def test_restore_page_without_admin_rights_does_not_claim_disabled(monkeypatch):
    from PySide6.QtWidgets import QApplication
    from supcleaner.gui import system_pages
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(system_pages.workers, "start", lambda *a, **k: pytest.fail("aucune lecture attendue"))
    page = system_pages.RestorePage(False)
    page.refresh()
    assert "non lue" in page.prot.text() and page.btn_enable.isHidden()
    page.deleteLater(); app.processEvents()
