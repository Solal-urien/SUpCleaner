"""Analyse du disque."""
import os
import time
from pathlib import Path

import pytest

from conftest import make_dir_link
from supcleaner import diskmap


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    (tmp_path / "local").mkdir()


def w(p: Path, data: bytes, age_days: float = 0) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    if age_days:
        t = time.time() - age_days * 86400
        os.utime(p, (t, t))
    return p


def test_disk_analysis(tmp_path):
    r = tmp_path / "racine"
    w(r / "Videos" / "film.mp4", b"v" * 10_000)
    w(r / "Videos" / "sous" / "clip.mkv", b"v" * 5_000)
    w(r / "Docs" / "rapport.pdf", b"d" * 2_000)
    w(r / "inconnu.xyz", b"?" * 100)
    make_dir_link(r / "Videos", r / "lien")
    rep = diskmap.analyze(r)
    assert rep.total == 17_100 and rep.files == 4 and rep.links_skipped == 1
    kids = rep.root.sorted_children()
    assert [k.name for k in kids] == ["Videos", "Docs"]
    assert kids[0].size == 15_000 and kids[0].files == 2 and kids[0].own_size == 10_000
    assert rep.categories["Vidéos"] == [15_000, 2] and rep.categories["Autres"] == [100, 1]
    assert [Path(b.path).name for b in rep.biggest] == ["film.mp4", "clip.mkv", "rapport.pdf", "inconnu.xyz"]
    diskmap.remove_file(rep, str(r / "Videos" / "sous" / "clip.mkv"), 5_000)
    assert rep.total == 12_100 and kids[0].size == 10_000 and kids[0].children["sous"].size == 0
    assert rep.categories["Vidéos"] == [10_000, 1] and len(rep.biggest) == 3


def test_disk_analysis_cancel(tmp_path):
    import threading
    w(tmp_path / "r" / "a" / "f", b"x")
    ev = threading.Event(); ev.set()
    rep = diskmap.analyze(tmp_path / "r", cancel=ev)
    assert rep.cancelled


def test_category():
    assert diskmap.category("Photo.JPG") == "Images"
    assert diskmap.category("setup.exe") == "Programmes et installeurs"
    assert diskmap.category("sans_extension") == "Autres"
