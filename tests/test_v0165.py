"""0.16.5 : trous de la mise à jour trouvés par le test de mutation."""
import hashlib
import os
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from supcleaner.core import updater as up
from test_v0160 import EXE, make_zip, names, prepare, serve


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


@pytest.mark.parametrize("sha", ["0" * 64, "f" * 64])
def test_any_other_fingerprint_is_refused(installed, monkeypatch, sha):
    serve(monkeypatch, make_zip(), sha=sha)
    with pytest.raises(ValueError, match="empreinte différente"):
        prepare(installed)


def test_uppercase_fingerprint_is_accepted(installed, monkeypatch):
    data = make_zip()
    serve(monkeypatch, data, sha=hashlib.sha256(data).hexdigest().upper())
    assert prepare(installed).name == "SUpCleaner.nouveau"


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


def test_mutation_reads_accents():
    from test_v0164 import mutation
    code = "import sys; sys.stdout.write('échec : œuvre')"
    out = subprocess.run([sys.executable, "-c", code], env=mutation.utf8_env(), stdout=subprocess.PIPE).stdout
    assert out.decode("utf-8") == "échec : œuvre"


def test_helper_started_too_early_waits(monkeypatch):
    start = time.monotonic()
    assert not up._wait_closed(os.getpid(), 0.25) and time.monotonic() - start >= 0.25
