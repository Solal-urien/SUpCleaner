"""Mise à jour de l'exécutable en un clic."""
import io
import os
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import Ed25519PrivateKey, signed
from supcleaner.core import updater, updater as up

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


def serve(monkeypatch, data, sig=None, final="https://objects.example/x"):
    asked = []

    def urlopen(req, timeout):
        asked.append(req.full_url)
        return Answer((sig or signed(data)).encode() if req.full_url.endswith(".sig") else data, final)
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
    assert asked == [base + ".sig", base]
    assert tested == [staging / EXE] and "Téléchargement : 100 %" in steps
    assert (installed / EXE).read_text(encoding="utf-8") == "vieux"             # rien n'est encore remplacé
    assert names(installed.parent) == ["SUpCleaner", "SUpCleaner.nouveau"]
    up.swap(staging, installed)
    assert (installed / EXE).read_text(encoding="utf-8") == "neuf" and not (installed / "_internal" / "disparu.dll").exists()
    up.clean_up()
    assert names(installed.parent) == ["SUpCleaner"]


@pytest.mark.parametrize("kwargs, message", [
    ({"sig": "<html>"}, "illisible"), ({"sig": "0" * 64}, "illisible"),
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


def test_safety_limits():
    assert (up.MAX_ZIP, up.MAX_UNPACKED, up.NEEDED) == (314_572_800, 1_073_741_824, 524_288_000)
    assert up.WAIT_S == 60


def test_sources_have_no_folder_to_replace(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    assert up.app_folder() is None
    up.clean_up()                      # sans effet, et sans erreur


@pytest.mark.parametrize("free, refused", [(up.NEEDED - 1, True), (up.NEEDED, False), (up.NEEDED * 9, False)])
def test_free_space_is_required(installed, monkeypatch, free, refused):
    monkeypatch.setattr(up.shutil, "disk_usage", lambda p: SimpleNamespace(free=free))
    assert ("500 Mo" in up.refusal(installed)) is refused


def test_folder_that_cannot_be_written(installed, monkeypatch):
    def refuse(**k):
        raise PermissionError(5, "Accès refusé")
    monkeypatch.setattr(up.tempfile, "TemporaryDirectory", refuse)
    assert "refuse d'écrire" in up.refusal(installed)


@pytest.mark.parametrize("limit, ok", [(0, True), (-1, False)])
def test_download_size_limit(installed, monkeypatch, limit, ok):
    data = make_zip()
    serve(monkeypatch, data)
    monkeypatch.setattr(up, "MAX_ZIP", len(data) + limit)
    if ok:
        prepare(installed)
    else:
        with pytest.raises(ValueError, match="anormalement gros"):
            prepare(installed)
        assert names(installed.parent) == ["SUpCleaner"]


@pytest.mark.parametrize("limit, ok", [(0, True), (-1, False)])
def test_unpacked_size_limit(installed, monkeypatch, limit, ok):
    serve(monkeypatch, make_zip({f"SUpCleaner/{EXE}": "x" * 1000}))
    monkeypatch.setattr(up, "MAX_UNPACKED", 1000 + limit)
    if ok:
        prepare(installed)
    else:
        with pytest.raises(ValueError, match="contenu anormalement gros"):
            prepare(installed)
        assert names(installed.parent) == ["SUpCleaner"]


def test_progress_is_a_real_percentage(installed, monkeypatch):
    data, steps = os.urandom(1024 * 1024), []          # quatre blocs de 256 Ko
    serve(monkeypatch, data)
    up._download("1.2.3", installed.parent / "x.zip", steps.append, threading.Event())
    assert steps == [f"Téléchargement : {n} %" for n in (25, 50, 75, 100)]
    assert (installed.parent / "x.zip").read_bytes() == data


@pytest.mark.parametrize("what", ["autre clé", "autre zip", "autre version"])
def test_hacked_account_cannot_push_a_version(installed, monkeypatch, what):
    """Un pirate change ce qu'il veut sur GitHub, mais n'a pas la clé privée."""
    data = make_zip()
    sig = {"autre clé": signed(data, key=Ed25519PrivateKey.generate()), "autre zip": signed(make_zip({"SUpCleaner/x": ""})),
           "autre version": signed(data, "1.0.0")}[what]      # ancien zip authentique présenté comme récent
    serve(monkeypatch, data, sig=sig)
    monkeypatch.setattr(up, "_unpack", lambda *a: pytest.fail("zip ouvert avant le contrôle"))
    with pytest.raises(ValueError, match="ne vient pas de l'auteur"):
        prepare(installed)
    assert names(installed.parent) == ["SUpCleaner"] and (installed / EXE).read_text(encoding="utf-8") == "vieux"


def test_without_a_public_key_the_update_is_manual(installed, monkeypatch):
    monkeypatch.setattr(up.signature, "public_keys", list)
    assert "clé" in up.refusal(installed)


@pytest.mark.parametrize("name", ["AAA/LICENSE", "zzz/LICENSE", "SUpCleaner/_internal/../../x", "SUpCleaner/_internal//x",
                                  "SUpCleaner/_internal/C:x"])
def test_each_rule_on_names_works_alone(installed, monkeypatch, name):
    serve(monkeypatch, make_zip({f"SUpCleaner/{EXE}": "neuf", name: "piège"}))
    with pytest.raises(ValueError, match="inattendu"):
        prepare(installed)


def test_folder_entry_in_the_zip_is_accepted(installed, monkeypatch):
    serve(monkeypatch, make_zip({"SUpCleaner/": "", f"SUpCleaner/{EXE}": "neuf"}))
    assert (prepare(installed) / EXE).is_file()


def test_link_is_never_followed(tmp_path):
    """Un vrai lien demande des droits particuliers sous Windows : on simule les deux sortes."""
    for symlink, junction in ((True, False), (False, True)):
        link = SimpleNamespace(name="lien", is_symlink=lambda s=symlink: s, is_junction=lambda j=junction: j)
        with pytest.raises(ValueError, match="lien"):
            up._remove(link)


@pytest.mark.parametrize("code", [0, 3])
def test_new_version_is_started_with_separate_settings(monkeypatch, tmp_path, code):
    seen = {}

    def run(command, **k):
        seen.update(k, command=command)
        return SimpleNamespace(returncode=code)
    monkeypatch.setattr(subprocess, "run", run)
    exe = tmp_path / "SUpCleaner.nouveau" / EXE
    before = os.environ["LOCALAPPDATA"]
    if code:
        with pytest.raises(ValueError, match="code 3"):
            up._self_test(exe)
    else:
        up._self_test(exe)
    assert seen["command"] == [str(exe), "--self-test"] and seen["cwd"] == tmp_path
    assert seen["env"]["LOCALAPPDATA"] != before and seen["env"]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"


def test_hand_over_starts_the_new_version(installed, monkeypatch):
    started = []
    monkeypatch.setattr(subprocess, "Popen", lambda command, **k: started.append((command, k["cwd"])))
    staging = installed.with_name("SUpCleaner.nouveau")
    up.hand_over(staging)
    assert started == [([str(staging / EXE), "--install-update", str(os.getpid())], installed.parent)]


def test_waits_until_the_old_version_closes(monkeypatch):
    import psutil
    left = [True, True, False]
    monkeypatch.setattr(psutil, "pid_exists", lambda pid: left.pop(0))
    monkeypatch.setattr(up.time, "sleep", lambda s: None)
    assert up._wait_closed(42, 30) and left == []


def test_waiting_stops_on_time(monkeypatch):
    import psutil
    clock = [1000.0]
    monkeypatch.setattr(psutil, "pid_exists", lambda pid: True)
    monkeypatch.setattr(up, "time", SimpleNamespace(monotonic=lambda: clock[0],
                                                    sleep=lambda s: clock.__setitem__(0, clock[0] + s)))
    assert not up._wait_closed(42, 10)
    assert 1010 <= clock[0] < 1011


def test_helper_started_too_early_waits(monkeypatch):
    start = time.monotonic()
    assert not up._wait_closed(os.getpid(), 0.25) and time.monotonic() - start >= 0.25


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


def test_folder_with_all_our_files_is_still_ours(tmp_path):
    for name in up.KNOWN:
        (tmp_path / name).write_text("x", encoding="utf-8")
    assert up._only_ours(tmp_path)
    (tmp_path / "photo.jpg").write_text("x", encoding="utf-8")
    assert not up._only_ours(tmp_path)


def test_failed_copy_puts_the_old_folder_back_even_if_cleaning_fails(tmp_path, monkeypatch):
    """Le nettoyage de la copie ratée ne doit pas empêcher de remettre l'ancienne version."""
    target, staging = tmp_path / "SUpCleaner", tmp_path / "SUpCleaner.nouveau"
    for d, text in ((target, "ancien"), (staging, "nouveau")):
        d.mkdir()
        (d / "supcleaner.exe").write_text(text, encoding="utf-8")

    def disk_full(*a, **k):
        raise OSError(28, "disque plein")       # avant même la création du dossier : rien à nettoyer
    monkeypatch.setattr(up.shutil, "copytree", disk_full)
    with pytest.raises(OSError, match="disque plein"):
        up.swap(staging, target, 0)
    assert (target / "supcleaner.exe").read_text(encoding="utf-8") == "ancien"


@pytest.mark.skipif(sys.platform == "win32", reason="créer un lien demande des droits sous Windows")
def test_links_are_copied_as_links(tmp_path):
    target, staging = tmp_path / "SUpCleaner", tmp_path / "SUpCleaner.nouveau"
    target.mkdir()
    (staging / "_internal").mkdir(parents=True)
    (staging / "_internal" / "a").write_text("x", encoding="utf-8")
    (staging / "_internal" / "b").symlink_to("a")
    up.swap(staging, target, 0)
    assert (target / "_internal" / "b").is_symlink()
