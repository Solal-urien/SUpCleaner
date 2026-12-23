"""0.16.0 : mise à jour de l'exécutable en un clic."""
import hashlib
import io
import os
import sys
import threading
import urllib.request
import zipfile
from pathlib import Path

import pytest

from supcleaner.core import updater as up

EXE = "SUpCleaner.exe"


class Answer(io.BytesIO):
    def __init__(self, data, url):
        super().__init__(data)
        self.url, self.headers = url, {"Content-Length": str(len(data))}

    def geturl(self):
        return self.url


def make_zip(files=None):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in (files or {f"SUpCleaner/{EXE}": "neuf", "SUpCleaner/_internal/a.dll": "neuf",
                                     "SUpCleaner/LICENSE": "MIT"}).items():
            z.writestr(name, data)
    return out.getvalue()


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """Application « installée », lancée depuis son exécutable."""
    folder = tmp_path / "SUpCleaner"
    (folder / "_internal").mkdir(parents=True)
    (folder / EXE).write_text("vieux", encoding="utf-8")
    (folder / "_internal" / "disparu.dll").write_text("vieux", encoding="utf-8")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(folder / EXE))
    monkeypatch.setattr(up, "_self_test", lambda exe: None)
    return up.app_folder()


def serve(monkeypatch, data, sha=None, final="https://objects.example/x"):
    asked = []

    def urlopen(req, timeout):
        asked.append(req.full_url)
        text = (sha or hashlib.sha256(data).hexdigest()) + "  SUpCleaner.zip\n"
        return Answer(text.encode() if req.full_url.endswith(".sha256") else data, final)
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    return asked


def prepare(folder, version="1.2.3", cancel=None, progress=lambda t: None):
    return up.prepare(version, folder, cancel or threading.Event(), progress)


def names(folder):
    return sorted(p.name for p in folder.iterdir())


def test_full_update(installed, monkeypatch):
    asked, steps, tested = serve(monkeypatch, make_zip()), [], []
    monkeypatch.setattr(up, "_self_test", tested.append)
    staging = prepare(installed, progress=steps.append)
    base = "https://github.com/Solal-urien/SUpCleaner/releases/download/v1.2.3/SUpCleaner-1.2.3-windows.zip"
    assert asked == [base + ".sha256", base]
    assert tested == [staging / EXE] and "Téléchargement : 100 %" in steps
    assert (installed / EXE).read_text(encoding="utf-8") == "vieux"             # rien n'est encore remplacé
    assert names(installed.parent) == ["SUpCleaner", "SUpCleaner.nouveau"]
    up.swap(staging, installed)
    assert (installed / EXE).read_text(encoding="utf-8") == "neuf" and not (installed / "_internal" / "disparu.dll").exists()
    up.clean_up()
    assert names(installed.parent) == ["SUpCleaner"]


@pytest.mark.parametrize("kwargs, message", [
    ({"sha": "0" * 64}, "empreinte différente"), ({"sha": "<html>"}, "illisible"),
    ({"final": "http://objects.example/x"}, "non sécurisée")])
def test_bad_download_changes_nothing(installed, monkeypatch, kwargs, message):
    serve(monkeypatch, make_zip(), **kwargs)
    with pytest.raises(ValueError, match=message):
        prepare(installed)
    assert names(installed.parent) == ["SUpCleaner"] and (installed / EXE).read_text(encoding="utf-8") == "vieux"


@pytest.mark.parametrize("name", ["../x", "SUpCleaner/../../x", "/x", "autre/x", "SUpCleaner/C:x", "SUpCleaner/autre.exe",
                                  "SUpCleaner//x"])
def test_zip_cannot_write_elsewhere(installed, monkeypatch, name):
    serve(monkeypatch, make_zip({f"SUpCleaner/{EXE}": "neuf", name: "piège"}))
    with pytest.raises(ValueError, match="inattendu"):
        prepare(installed)
    assert names(installed.parent) == ["SUpCleaner"]


def test_new_version_that_does_not_start_is_refused(installed, monkeypatch):
    serve(monkeypatch, make_zip())

    def broken(exe):
        raise ValueError("ne démarre pas")
    monkeypatch.setattr(up, "_self_test", broken)
    with pytest.raises(ValueError, match="ne démarre pas"):
        prepare(installed)
    assert names(installed.parent) == ["SUpCleaner"]


def test_closing_stops_the_download(installed, monkeypatch):
    serve(monkeypatch, make_zip())
    stop = threading.Event()
    stop.set()
    with pytest.raises(up.Cancelled):
        prepare(installed, cancel=stop)
    assert names(installed.parent) == ["SUpCleaner"]


def test_version_number_is_checked(installed, monkeypatch):
    asked = serve(monkeypatch, make_zip())
    with pytest.raises(ValueError, match="version"):
        prepare(installed, version="1.2.3/../../autre")
    assert asked == []


def test_failed_copy_puts_the_old_version_back(installed, monkeypatch):
    serve(monkeypatch, make_zip())
    staging = prepare(installed)

    def full(src, dst, **kw):
        Path(dst).mkdir()
        (Path(dst) / EXE).write_text("moitié", encoding="utf-8")
        raise OSError("disque plein")
    monkeypatch.setattr(up.shutil, "copytree", full)
    with pytest.raises(OSError, match="disque plein"):
        up.swap(staging, installed)
    assert (installed / EXE).read_text(encoding="utf-8") == "vieux" and (installed / "_internal" / "disparu.dll").exists()


def test_locked_folder_is_retried_then_left_alone(installed, monkeypatch):
    serve(monkeypatch, make_zip())
    staging, tries = prepare(installed), []

    def locked(a, b):
        tries.append(a)
        raise PermissionError(5, "Accès refusé")
    monkeypatch.setattr(up.os, "rename", locked)
    with pytest.raises(PermissionError):
        up.swap(staging, installed, seconds=0.6)
    assert len(tries) >= 2 and (installed / EXE).read_text(encoding="utf-8") == "vieux"


def test_folder_with_other_files_is_never_moved_or_deleted(installed):
    assert up.refusal(installed) == "" or "500 Mo" in up.refusal(installed)
    (installed / "photos").mkdir()
    assert "autres fichiers" in up.refusal(installed)
    with pytest.raises(ValueError, match="autres fichiers"):
        up.swap(installed, installed)
    mine = installed.with_name("SUpCleaner.ancien")
    mine.mkdir()
    (mine / "vacances.jpg").write_text("x", encoding="utf-8")
    up.clean_up()
    assert (mine / "vacances.jpg").exists()


def test_helper_finds_its_target_alone(installed, monkeypatch):
    started = []
    monkeypatch.setattr(up, "_spawn", lambda exe, *args: started.append((exe, args)))
    monkeypatch.setattr(up, "_wait_closed", lambda pid: True)
    assert up.install([EXE, up.INSTALL, "42"]) == 1 and started == []         # pas depuis « .nouveau »
    serve(monkeypatch, make_zip())
    staging = prepare(installed)
    monkeypatch.setattr(sys, "executable", str(staging / EXE))
    for argv in ([up.INSTALL], [up.INSTALL, "abc"], [up.INSTALL, "0"]):
        assert up.install(argv) == 1
    assert up.install([EXE, up.INSTALL, "42"]) == 0
    assert started == [(installed / EXE, (up.UPDATED,))] and (installed / EXE).read_text(encoding="utf-8") == "neuf"


def test_helper_gives_up_or_reopens_the_old_version(installed, monkeypatch):
    serve(monkeypatch, make_zip())
    staging, started = prepare(installed), []
    monkeypatch.setattr(sys, "executable", str(staging / EXE))
    monkeypatch.setattr(up, "_spawn", lambda exe, *args: started.append(args))
    monkeypatch.setattr(up, "_wait_closed", lambda pid: False)
    assert up.install([up.INSTALL, "42"]) == 1 and started == []             # l'ancienne est encore ouverte

    def fail(*a):
        raise PermissionError(5, "Accès refusé")
    monkeypatch.setattr(up, "_wait_closed", lambda pid: True)
    monkeypatch.setattr(up, "swap", fail)
    assert up.install([up.INSTALL, "42"]) == 1 and started == [(up.FAILED,)]
    assert (installed / EXE).read_text(encoding="utf-8") == "vieux"


def test_waiting_for_the_old_process():
    assert not up._wait_closed(os.getpid(), 0.3)
    assert up._wait_closed(2 ** 22 + 12345, 0.3)


def test_new_process_does_not_inherit_the_old_folder(installed, monkeypatch):
    monkeypatch.setenv("PATH", os.pathsep.join([str(installed / "_internal"), "ailleurs"]))
    env = up._clean_env(installed.with_name("SUpCleaner.nouveau"))
    assert env["PATH"] == "ailleurs" and env["PYINSTALLER_RESET_ENVIRONMENT"] == "1"


def test_button_from_sources_opens_the_page_and_from_the_exe_updates(monkeypatch, tmp_path):
    from PySide6.QtWidgets import QApplication, QMessageBox
    from supcleaner.gui import main_window
    app = QApplication.instance() or QApplication([])
    w = main_window.MainWindow(False)
    w._announce("999.0.0")
    opened, asked, handed, told = [], [], [], []
    monkeypatch.setattr(main_window.newversion, "open_page", opened.append)
    monkeypatch.setattr(w, "_ask_update", asked.append)
    monkeypatch.setattr(QMessageBox, "information", lambda *a: told.append(a[2]))
    w._update()
    assert opened == ["999.0.0"]
    monkeypatch.setattr(up, "app_folder", lambda: tmp_path)
    monkeypatch.setattr(up, "refusal", lambda f: "")
    w._update()
    assert asked == [tmp_path] and len(opened) == 1
    monkeypatch.setattr(up, "refusal", lambda f: "disque plein")
    w._update()
    assert "disque plein" in told[-1] and len(opened) == 2
    # Une tâche en cours : on attend, puis un nouveau clic termine
    monkeypatch.setattr(up, "hand_over", handed.append)
    w.health.repairing = True
    w._update_ready(tmp_path / "x")
    w._update()
    assert handed == [] and "tâche est en cours" in told[-1]
    w.health.repairing = False
    w._update()
    assert handed == [tmp_path / "x"]
    w.deleteLater()
    app.processEvents()
