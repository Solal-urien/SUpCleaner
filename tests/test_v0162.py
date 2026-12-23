"""0.16.2 : largeur stable de la fenêtre, rapport anonymisé, règles spéciales (trous vus avec coverage)."""
import ctypes
import os
import subprocess
import time
from types import SimpleNamespace

import pytest

from supcleaner.cleaning import special_rules as sp
from supcleaner.cleaning.base import Context
from supcleaner.core import ps, report
from supcleaner.core.config import Settings
from supcleaner.core.models import CleanReport, ScanEntry


# ------------------------------------------------------------------ Fenêtre
@pytest.fixture
def window():
    from PySide6.QtWidgets import QApplication
    from supcleaner.gui.main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    w = MainWindow(False)
    yield w
    w.deleteLater()
    app.processEvents()


def width(page) -> int:
    page.layout().invalidate()
    page.layout().activate()
    return page.minimumSizeHint().width()


def test_a_running_task_never_widens_a_page(window):
    checked = 0
    for page in window._working_pages():
        name, before = type(page).__name__, width(page)
        if hasattr(page, "btn_cancel"):
            page.btn_cancel.show()
            assert width(page) == before, f"{name} : le bouton Annuler élargit la page"
            checked += 1
        for label in ("status", "summary"):
            if hasattr(page, label):
                getattr(page, label).setText("un message assez long " * 40)
                assert width(page) == before, f"{name} : {label} élargit la page"
    assert checked >= 6


def test_long_path_does_not_widen_the_disk_page(window):
    before = width(window.disk)
    window.disk.crumb.setText("C:\\" + "dossier_au_nom_interminable" * 20)
    assert width(window.disk) == before


def test_selection_does_not_widen_the_duplicates_page(window):
    page = window.dups
    before = width(page)
    page.btn_del.setText("Mettre à la Corbeille (12345, 123.4 Go)")
    assert width(page) == before


def test_update_button_says_what_it_does(window, monkeypatch, tmp_path):
    from supcleaner.core import updater
    window._announce("9.9.9")
    assert window.btn_version.text() == "Version 9.9.9 disponible"
    monkeypatch.setattr(updater, "app_folder", lambda: tmp_path)
    window._announce("9.9.9")
    assert window.btn_version.text() == "Mettre à jour vers la version 9.9.9"


# ------------------------------------------------------------------ Rapport anonymisé
def test_report_never_contains_a_path_or_a_name(tmp_path):
    secret = tmp_path / "Jean Dupont" / "impots 2025.pdf"
    secret.parent.mkdir()
    secret.write_bytes(b"x" * 5000)
    old = time.time() - 40 * 86400
    os.utime(secret, (old, old))
    full = ScanEntry("r1", "Règle r1", "Windows")
    full.add(secret, 5000)
    skipped = ScanEntry("r2", "Règle r2", "Windows", skipped_reason=f"Verrouillé : {secret}")
    rules = {k: SimpleNamespace(section="Windows", label=f"Règle {k}", origin="intégrée") for k in ("r1", "r2")}
    done = CleanReport(simulated=False, files_deleted=1, bytes_freed=5000,
                       errors=[f"{secret} : utilisé par un autre programme", f"échec : {secret}"])
    done.per_rule["Règle r1"] = 5000
    settings = Settings(cookie_whitelist=["banque-secrete.example"])
    text = report.build([full, skipped], rules, settings, True, done)
    for private in ("Jean", "Dupont", "impots", str(tmp_path), "banque-secrete"):
        assert private not in text
    assert "30 j à 1 an : 1" in text and "4 à 100 Ko : 1" in text and ".pdf : 1" in text
    assert "(motif masqué)" in text and "utilisé par un autre programme" in text
    assert "liste blanche de cookies : 1" in text and "Fichiers ignorés : 2" in text


# ------------------------------------------------------------------ Corbeille, DNS, optimisation de distribution
def shell(monkeypatch, code=0):
    emptied = []
    fake = SimpleNamespace(SHEmptyRecycleBinW=lambda *a: (emptied.append(a), code)[1],
                           SHQueryRecycleBinW=lambda *a: 0)
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(shell32=fake), raising=False)
    return emptied


def entry(rule):
    e = rule.new_entry()
    e.bytes, e.items = 700, 3
    return e


@pytest.mark.parametrize("simulated, code, calls, freed, errors", [
    (True, 0, 0, 700, 0),                  # la simulation ne vide jamais la Corbeille
    (False, 0, 1, 700, 0),
    (False, -2147418113, 1, 700, 0),       # déjà vide
    (False, 5, 1, 0, 1)])                  # échec : rien n'est annoncé comme libéré
def test_recycle_bin(monkeypatch, simulated, code, calls, freed, errors):
    emptied, rule, rep = shell(monkeypatch, code), sp.RecycleBinRule(), CleanReport(simulated=simulated)
    rule.clean(entry(rule), Context(Settings()), rep)
    assert (len(emptied), rep.bytes_freed, len(rep.errors)) == (calls, freed, errors)


@pytest.mark.parametrize("simulated, code, calls, deleted, errors", [
    (True, 0, 0, 1, 0), (False, 0, 1, 1, 0), (False, 1, 1, 0, 1)])
def test_dns_cache(monkeypatch, simulated, code, calls, deleted, errors):
    ran = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: (ran.append(cmd), SimpleNamespace(returncode=code))[1])
    rule, rep = sp.DnsCacheRule(), CleanReport(simulated=simulated)
    rule.clean(rule.scan(Context(Settings())), Context(Settings()), rep)
    assert (len(ran), rep.items_deleted, len(rep.errors)) == (calls, deleted, errors)


def test_delivery_optimization(monkeypatch, tmp_path):
    monkeypatch.setattr(sp.DeliveryOptimizationRule, "folder", str(tmp_path))
    (tmp_path / "a").write_bytes(b"x" * 300)
    (tmp_path / "b").write_bytes(b"x" * 100)
    rule, ran = sp.DeliveryOptimizationRule(), []
    user, admin = Context(Settings()), Context(Settings())
    user.is_admin, admin.is_admin = False, True
    assert "administrateur" in rule.scan(user).skipped_reason
    found = rule.scan(admin)
    assert found.bytes == 400

    def official(script, timeout=60):
        ran.append(script)
        (tmp_path / "a").unlink()
        return ""
    monkeypatch.setattr(ps, "run", official)
    rep = CleanReport(simulated=True)
    rule.clean(found, admin, rep)
    assert ran == [] and rep.bytes_freed == 400
    rep = CleanReport(simulated=False)
    rule.clean(found, admin, rep)
    assert len(ran) == 1 and rep.bytes_freed == 300          # ce que Windows a gardé n'est pas compté

    def fail(script, timeout=60):
        raise ps.PowerShellError("refusé")
    monkeypatch.setattr(ps, "run", fail)
    rep = CleanReport(simulated=False)
    rule.clean(found, admin, rep)
    assert rep.bytes_freed == 0 and len(rep.errors) == 1
