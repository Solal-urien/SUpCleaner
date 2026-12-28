"""Mise en veille des programmes et réveil exact (actions Windows simulées)."""
import json

import pytest

from supcleaner import startup as st
from supcleaner.perf import gamemode as gm, optimizer as opt
from supcleaner.perf.processes import Proc, is_caution
from supcleaner.uninstaller import Program


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(opt, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(gm, "data_dir", lambda: tmp_path)
    return tmp_path


PF = "C:\\Program Files"
PROGS = [Program("HP Support Assistant", "HP Inc.", location=PF + "\\HP\\HP Support Framework"),
         Program("Microsoft OneDrive", "Microsoft Corporation"),
         Program("Adobe Acrobat (64-bit)", "Adobe", location=PF + "\\Adobe\\Acrobat DC")]


def item(kind, name, exe, enabled=True, mode="", scope="", **kw):
    return st.StartupItem(kind=kind, name=name, command=exe, enabled=enabled, scope=scope, location="",
                          exe=exe, start_mode=mode, **kw)


def proc(pid, name, exe, rss=50_000_000, window=False):
    return Proc(pid, name, exe, rss, 1.0, 1000.0 + pid, window)


ITEMS = [item(st.KIND_SERVICE, "HP Support Solutions Framework", PF + "\\HP\\HP Support Framework\\HPSF.exe",
              mode="Auto", scope="Automatique, en cours", service="HPSupportSolutionsFrameworkService"),
         item(st.KIND_TASK, "HPSA Updater", PF + "\\HP\\HP Support Framework\\HPSAUpdater.exe",
              task_path="\\Hewlett-Packard\\"),
         item(st.KIND_REG, "OneDrive", "C:\\Users\\s\\AppData\\Local\\Microsoft\\OneDrive\\OneDrive.exe",
              hive="HKCU", approved_key="k"),
         item(st.KIND_SERVICE, "Adobe Update", PF + "\\Common Files\\Adobe\\ARM\\armsvc.exe",
              mode="Manual", scope="Manuel, arrêté", service="AdobeARMservice"),        # inactif : ignoré
         item(st.KIND_REG, "Désactivé", PF + "\\Truc\\truc.exe", enabled=False, hive="HKCU"),
         item(st.KIND_TASK, "Tâche Windows", "C:\\Windows\\System32\\rundll32.exe")]
PROCS = [proc(10, "HPSF.exe", PF + "\\HP\\HP Support Framework\\HPSF.exe"),
         proc(11, "AcroRd32.exe", PF + "\\Adobe\\Acrobat DC\\Acrobat\\Acrobat.exe", window=True),
         proc(12, "RtkAudUService64.exe", PF + "\\Realtek\\Audio\\RtkAudUService64.exe"),
         proc(13, "explorer.exe", "C:\\Windows\\explorer.exe")]


def by_name(groups, name):
    return next(g for g in groups if g.name == name)


def test_grouping_by_program():
    gs = opt.group(PROGS, ITEMS, PROCS)
    hp = by_name(gs, "HP Support Assistant")
    assert {i.name for i in hp.items} == {"HP Support Solutions Framework", "HPSA Updater"}
    assert [p.pid for p in hp.procs] == [10]
    od = by_name(gs, "Microsoft OneDrive")                       # sans emplacement : reconnu par le nom
    assert od.items[0].name == "OneDrive"
    assert by_name(gs, "Realtek").caution                        # pilote audio : signalé
    names = {g.name for g in gs}
    assert "Adobe Acrobat (64-bit)" not in names                  # seulement une fenêtre ouverte : rien à faire
    assert "Truc" not in names and "explorer" not in names and "rundll32" not in names


def test_folder_key():
    assert opt._folder_key(PF + "\\Realtek\\Audio\\x.exe") == "Realtek"
    assert opt._folder_key("C:\\Users\\s\\AppData\\Local\\Programs\\Zoom\\bin\\Zoom.exe") == "Zoom"
    assert opt._folder_key("D:\\Jeux\\x.exe") == "x"


class FakeOps(opt.Ops):
    def __init__(self, fail=()):
        self.log = []
        self.fail = set(fail)
        super().__init__(set_enabled=self._en, set_service_mode=self._mode, stop_service=self._stop,
                         start_service=self._start, end_process=self._end)

    def _chk(self, what):
        if what in self.fail:
            raise OSError("refusé")

    def _en(self, i, on):
        self._chk(i.name); self.log.append(("enable" if on else "disable", i.name))

    def _mode(self, i, mode):
        self._chk(i.name); self.log.append(("mode", i.name, mode))

    def _stop(self, s):
        self.log.append(("stop", s))

    def _start(self, s):
        self.log.append(("start", s))

    def _end(self, p):
        self.log.append(("end", p.pid))


def test_sleep_then_wake_restores_exactly(data):
    hp = by_name(opt.group(PROGS, ITEMS, PROCS), "HP Support Assistant")
    ops = FakeOps()
    assert opt.sleep(hp, ops) == []
    assert ("mode", "HP Support Solutions Framework", "Manual") in ops.log
    assert ("stop", "HPSupportSolutionsFrameworkService") in ops.log
    assert ("disable", "HPSA Updater") in ops.log and ("end", 10) in ops.log
    saved = json.loads((data / "sleeping.json").read_text(encoding="utf-8"))
    assert len(saved[hp.key]["items"]) == 2
    # l'état noté fait apparaître le programme « en veille » au prochain affichage
    assert by_name(opt.group(PROGS, [], [], opt.load_state()), "HP Support Assistant").sleeping
    ops2 = FakeOps()
    assert opt.wake(hp.key, ops2) == []
    assert ("mode", "HP Support Solutions Framework", "Auto") in ops2.log
    assert ("start", "HPSupportSolutionsFrameworkService") in ops2.log
    assert ("enable", "HPSA Updater") in ops2.log
    assert opt.load_state() == {}


def test_failed_items_are_kept_for_retry(data):
    hp = by_name(opt.group(PROGS, ITEMS, PROCS), "HP Support Assistant")
    errs = opt.sleep(hp, FakeOps(fail={"HPSA Updater"}))
    assert len(errs) == 1 and len(opt.load_state()[hp.key]["items"]) == 1   # seul le service est noté
    opt.sleep(hp, FakeOps())                                                 # nouvel essai
    errs = opt.wake(hp.key, FakeOps(fail={"HPSA Updater"}))
    assert len(errs) == 1 and [e["item"]["name"] for e in opt.load_state()[hp.key]["items"]] == ["HPSA Updater"]
    assert opt.wake(hp.key, FakeOps()) == [] and opt.load_state() == {}


def test_delayed_service_comes_back_delayed(data):
    s = item(st.KIND_SERVICE, "Svc", PF + "\\X\\svc.exe", mode="Auto", scope="Automatique (différé), arrêté",
             service="XSvc", delayed=True)
    g = opt.group([], [s], [])[0]
    opt.sleep(g, FakeOps())
    ops = FakeOps()
    opt.wake(g.key, ops)
    assert ops.log == [("mode", "Svc", "AutoDelayed")]                      # arrêté avant : pas redémarré


def test_service_names_are_checked():
    with pytest.raises(ValueError):
        opt._check_service("x'; Remove-Item C:\\ -Recurse; '")


def test_suggestions_and_protections():
    od = proc(1, "OneDrive.exe", "C:\\Users\\s\\AppData\\Local\\Microsoft\\OneDrive\\OneDrive.exe")
    steam = proc(2, "steamwebhelper.exe", PF + " (x86)\\Steam\\bin\\steamwebhelper.exe")
    audio = proc(3, "RtkAudUService64.exe", PF + "\\Realtek\\Audio\\RtkAudUService64.exe")
    win = proc(4, "svchost.exe", "C:\\Windows\\System32\\svchost.exe")
    assert gm.suggested(od) and not gm.suggested(steam)
    assert gm.can_suspend(audio)[0] is False and gm.can_suspend(win)[0] is False and gm.can_suspend(od)[0]
    assert is_caution("Realtek Audio") and not is_caution("OneDrive")
