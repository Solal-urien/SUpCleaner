"""Mode jeu et modes d'alimentation (actions Windows simulées)."""
import os
import sys
import time

import pytest

from supcleaner.perf import gamemode as gm, optimizer as opt
from supcleaner.perf.processes import Proc


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(opt, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(gm, "data_dir", lambda: tmp_path)
    return tmp_path


PF = "C:\\Program Files"


def proc(pid, name, exe, rss=50_000_000, window=False):
    return Proc(pid, name, exe, rss, 1.0, 1000.0 + pid, window)


PLANS_FR = """Mode de gestion de l'alimentation existants (* Actif)
-----------------------------------
GUID du mode de gestion de l'alimentation : 381b4222-f694-41f0-9685-ff5bb260df2e  (Utilisation normale) *
GUID du mode de gestion de l'alimentation : 8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c  (Performances élevées)
"""


def test_power_plans_parse_any_language():
    p = gm.parse_plans(PLANS_FR)
    assert [(x.guid[:8], x.active) for x in p] == [("381b4222", True), ("8c5e7fda", False)]
    assert gm.best_plan(p).name == "Performances élevées"
    assert gm.best_plan(p[:1]) is None
    with pytest.raises(ValueError):
        gm.set_plan("381b4222 & format c:")


class GameOps(gm.Ops):
    def __init__(self, available):
        self.log = []
        self.available = available
        super().__init__(suspend=lambda pid, c: self.log.append(("suspend", pid)),
                         resume=lambda pid, c: self.log.append(("resume", pid)),
                         plans=lambda: self.available, set_plan=lambda g: self.log.append(("plan", g[:8])))


def test_game_mode_start_stop(data):
    od = proc(1, "OneDrive.exe", "C:\\Users\\s\\AppData\\Local\\Microsoft\\OneDrive\\OneDrive.exe")
    audio = proc(3, "RtkAudUService64.exe", PF + "\\Realtek\\Audio\\RtkAudUService64.exe")
    ops = GameOps(gm.parse_plans(PLANS_FR))
    errors, power = gm.start([od, audio], ops=ops)
    assert ("suspend", 1) in ops.log and ("suspend", 3) not in ops.log and len(errors) == 1
    assert ("plan", "8c5e7fda") in ops.log and "Performances élevées" in power
    assert gm.is_active()
    with pytest.raises(RuntimeError):
        gm.start([od], ops=ops)
    ops2 = GameOps([])
    assert gm.stop(ops2) == []
    assert ops2.log == [("resume", 1), ("plan", "381b4222")]       # plan d'avant remis
    assert not gm.is_active() and gm.stop(ops2) == []


def test_game_mode_without_high_performance_plan(data):
    ops = GameOps(gm.parse_plans(PLANS_FR)[:1])
    _, power = gm.start([], ops=ops)
    assert "Performances optimales" in power and not any(e[0] == "plan" for e in ops.log)
    assert gm.load_state()["plan"] is None


def test_real_suspend_and_resume_of_a_child_process(data):
    import subprocess
    import psutil
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        p = psutil.Process(child.pid)
        info = Proc(child.pid, "python", sys.executable.replace("/usr", "C:\\Program Files\\Py"), 1, 0,
                    p.create_time(), False)
        gm.start([info], use_power_plan=False)
        time.sleep(0.2)
        assert p.status() == psutil.STATUS_STOPPED or os.name == "nt"
        gm.stop()
        time.sleep(0.2)
        assert p.status() != psutil.STATUS_STOPPED
    finally:
        child.kill()
