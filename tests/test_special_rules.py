"""Corbeille, cache DNS et optimisation de distribution."""
import ctypes
import subprocess
from types import SimpleNamespace

import pytest

from supcleaner.cleaning import special_rules as sp
from supcleaner.cleaning.base import Context
from supcleaner.core import ps
from supcleaner.core.config import Settings
from supcleaner.core.models import CleanReport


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
