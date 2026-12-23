"""0.16.3 : graphiques de l'historique et réouverture après une mise à jour."""
from datetime import date

import pytest

from supcleaner.core import updater
from supcleaner.gui import history_chart as hc

TODAY = date(2026, 12, 23)          # un mercredi


def run(ts, size, module="cleaner", simulated=0):
    return {"ts": f"{ts}T10:00:00", "bytes": size, "module": module, "simulated": simulated}


def test_tools_are_added_up_sorted_and_simulations_ignored():
    runs = [run("2026-12-23", 5), run("2026-12-22", 7), run("2026-12-23", 100, "doublons"),
            run("2026-12-23", 0, "restes"), run("2026-12-23", 999, simulated=1)]
    assert [(b.label, b.value, b.runs) for b in hc.by_tool(runs)] == [("Doublons", 100, 1), ("Nettoyage", 12, 2)]


def test_many_tools_are_grouped_without_losing_anything():
    bars = hc.by_tool([run("2026-12-23", 10 - i, f"outil{i}") for i in range(8)])
    assert len(bars) == hc.MAX_TOOLS and bars[-1].label == "Autres"
    assert sum(b.value for b in bars) == sum(range(3, 11)) and sum(b.runs for b in bars) == 8


@pytest.mark.parametrize("first, title, count, last", [
    ("2026-12-10", "14 derniers jours", 14, "23/12"),
    ("2026-12-09", "12 dernières semaines", 12, "21/12"),
    ("2026-10-05", "12 dernières semaines", 12, "21/12"),       # lundi de la première des 12 semaines
    ("2026-10-04", "12 derniers mois", 12, "déc."),
    ("2026-01-01", "12 derniers mois", 12, "déc.")])
def test_period_follows_the_age_of_the_history(first, title, count, last):
    got, bars = hc.over_time([run(first, 3), run("2026-12-23", 4), run("2026-12-23", 5)], TODAY)
    assert (got, len(bars), bars[-1].label) == (title, count, last)
    assert sum(b.value for b in bars) == 12 and (bars[-1].value, bars[-1].runs) == (9, 2)


def test_months_cross_the_new_year_and_old_runs_are_left_out():
    _, bars = hc.over_time([run("2024-01-01", 50), run("2025-12-31", 3)], date(2026, 3, 31))
    assert bars[0].detail == "avr. 2025" and bars[-1].detail == "mars 2026"
    assert [b.detail for b in bars if b.value] == ["déc. 2025"]


def test_charts_are_drawn_in_every_case():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    assert app is not None
    for chart, bars in ((hc.ToolChart(), hc.by_tool([run("2026-12-23", 1), run("2026-12-23", 10 ** 10, "doublons")])),
                        (hc.TimeChart(), hc.over_time([run("2026-12-23", 1)], TODAY)[1])):
        for width in (200, 900):
            chart.resize(width, 170)
            chart.set_data("Titre", [])
            chart.grab()
            assert chart.zones == []
            chart.set_data("Titre", bars)
            chart.grab()
            assert len(chart.zones) == len(bars)
    assert "1 passage)" in bars[-1].tip() and "aucun passage" in bars[0].tip()


def test_reopening_insists_when_windows_refuses_at_first(monkeypatch, tmp_path):
    tries = []

    def spawn(exe, flag):
        tries.append(flag)
        if len(tries) < 3:
            raise PermissionError(5, "Accès refusé")
    monkeypatch.setattr(updater, "_spawn", spawn)
    monkeypatch.setattr(updater.time, "sleep", lambda s: None)
    assert updater._reopen(tmp_path / "absent.exe", updater.FAILED, 1) == 1 and len(tries) == 3
    tries.clear()
    assert updater._reopen(tmp_path / "absent.exe", updater.UPDATED, 0) == 0


def test_reopening_gives_up_cleanly(monkeypatch, tmp_path):
    def spawn(exe, flag):
        raise FileNotFoundError(2, "introuvable")
    monkeypatch.setattr(updater, "_spawn", spawn)
    monkeypatch.setattr(updater, "_retry", lambda action: action())
    assert updater._reopen(tmp_path / "x.exe", updater.UPDATED, 0) == 1
