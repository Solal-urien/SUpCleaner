"""0.16.6 : redémarrage hebdomadaire (NSA) et composant partagé SolidDocuments."""
from datetime import datetime, timedelta, timezone

import pytest

from supcleaner import health, orphans
from supcleaner.system import hardware

NOW = datetime(2026, 12, 23, tzinfo=timezone.utc)


@pytest.mark.parametrize("days, level", [(0.1, "ok"), (6.9, "ok"), (7.1, "warn"), (30, "warn")])
def test_weekly_restart_is_advised_with_its_source(days, level):
    rows = hardware.parse({"System": {"Boot": (NOW - timedelta(days=days)).isoformat()}}, NOW)
    row = next(r for r in rows if r.label == "Allumé depuis")
    assert row.level == level and ("Redémarrer" in row.hint) is (level == "warn")
    assert "NSA" in row.about and "une fois par semaine" in row.about


def test_health_check_names_the_nsa():
    rows = hardware.parse({"System": {"Boot": (NOW - timedelta(days=9)).isoformat()}}, NOW)
    check = next(c for c in health.hardware_checks(rows) if c.name == "Dernier redémarrage")
    assert check.level == "warn" and check.basis == "Conseil de la NSA" and "2023" in check.about


def test_embedded_pdf_component_is_not_a_leftover():
    assert orphans.never("SolidDocuments")
