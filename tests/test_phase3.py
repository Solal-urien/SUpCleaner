import os
import time
from pathlib import Path

import pytest

from conftest import make_dir_link

from supcleaner import diskmap
from supcleaner import duplicates as dup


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


# --------------------------------------------------------------------------- doublons
def test_zero_byte_files_are_never_duplicates(tmp_path):
    for i in range(3):
        w(tmp_path / "d" / f"vide{i}.txt", b"")
    groups, stats = dup.find([str(tmp_path / "d")], min_size=0)
    assert groups == [] and stats.skipped_empty == 3


def test_same_size_different_content(tmp_path):
    w(tmp_path / "d" / "a.bin", b"A" * 1000)
    w(tmp_path / "d" / "b.bin", b"B" * 1000)
    assert dup.find([str(tmp_path / "d")])[0] == []


def test_same_ends_different_middle_large_file(tmp_path):
    """Début et fin identiques, milieu différent : PAS des doublons (empreinte complète)."""
    big = dup.PARTIAL * 3
    a = b"H" * dup.PARTIAL + b"x" * (big - 2 * dup.PARTIAL) + b"T" * dup.PARTIAL
    b = b"H" * dup.PARTIAL + b"y" * (big - 2 * dup.PARTIAL) + b"T" * dup.PARTIAL
    w(tmp_path / "d" / "a.bin", a); w(tmp_path / "d" / "b.bin", b); w(tmp_path / "d" / "c.bin", a)
    groups, _ = dup.find([str(tmp_path / "d")])
    assert len(groups) == 1 and sorted(Path(f.path).name for f in groups[0].files) == ["a.bin", "c.bin"]


def test_between_64k_and_128k_same_head_different_tail(tmp_path):
    """Régression : fichier de 64 à 128 Ko, même début, fin différente."""
    size = dup.PARTIAL + 1000
    w(tmp_path / "d" / "a.bin", b"S" * dup.PARTIAL + b"1" * 1000)
    w(tmp_path / "d" / "b.bin", b"S" * dup.PARTIAL + b"2" * 1000)
    assert (tmp_path / "d" / "a.bin").stat().st_size == size
    assert dup.find([str(tmp_path / "d")])[0] == []


def test_real_duplicates_small_and_large(tmp_path):
    w(tmp_path / "d" / "photo.jpg", b"jpeg" * 100)
    w(tmp_path / "d" / "copie" / "photo (1).jpg", b"jpeg" * 100)
    big = os.urandom(dup.PARTIAL * 4)
    w(tmp_path / "d" / "film.mp4", big); w(tmp_path / "e" / "film.mp4", big)
    groups, stats = dup.find([str(tmp_path / "d"), str(tmp_path / "e")])
    assert [len(g.files) for g in groups] == [2, 2]
    assert groups[0].size == len(big) and groups[0].wasted == len(big)  # trié par gaspillage


def test_hardlinks_are_not_copies(tmp_path):
    a = w(tmp_path / "d" / "a.bin", b"z" * 5000)
    os.link(a, tmp_path / "d" / "lien.bin")
    groups, stats = dup.find([str(tmp_path / "d")])
    assert groups == [] and stats.hardlinks == 1


def test_symlinked_dirs_and_dev_dirs_skipped(tmp_path):
    data = b"q" * 3000
    w(tmp_path / "d" / "a.txt", data)
    w(tmp_path / "d" / ".venv" / "lib" / "a.txt", data)
    w(tmp_path / "d" / "projet" / ".git" / "objects" / "a.txt", data)
    make_dir_link(tmp_path / "d", tmp_path / "boucle")
    groups, stats = dup.find([str(tmp_path / "d"), str(tmp_path / "boucle")])
    assert groups == [] and stats.skipped_dirs == 2
    groups, _ = dup.find([str(tmp_path / "d")], skip_dev=False)
    assert len(groups) == 1 and len(groups[0].files) == 3


def test_min_size_and_nested_roots(tmp_path):
    w(tmp_path / "d" / "a", b"x" * 10); w(tmp_path / "d" / "sous" / "b", b"x" * 10)
    assert dup.find([str(tmp_path / "d")], min_size=100)[0] == []
    groups, stats = dup.find([str(tmp_path / "d"), str(tmp_path / "d" / "sous")])
    assert len(groups) == 1 and len(groups[0].files) == 2  # dossier imbriqué : pas compté deux fois


def test_auto_select_keeps_exactly_one(tmp_path):
    old = w(tmp_path / "d" / "ancien.txt", b"m" * 500, age_days=10)
    new = w(tmp_path / "d" / "z" / "recent.txt", b"m" * 500, age_days=1)
    mid = w(tmp_path / "keep" / "m.txt", b"m" * 500, age_days=5)
    g = dup.find([str(tmp_path / "d"), str(tmp_path / "keep")])[0][0]
    names = lambda fl: sorted(Path(f.path).name for f in fl)
    assert names(dup.auto_select(g, "oldest")) == ["m.txt", "recent.txt"]
    assert names(dup.auto_select(g, "newest")) == ["ancien.txt", "m.txt"]
    assert names(dup.auto_select(g, "dir", str(tmp_path / "keep"))) == ["ancien.txt", "recent.txt"]
    assert len(dup.auto_select(g, "shortest")) == 2
    assert old and new and mid


def test_delete_refuses_removing_all_copies_and_checks_changes(tmp_path):
    a = w(tmp_path / "d" / "a.txt", b"k" * 800)
    b = w(tmp_path / "d" / "b.txt", b"k" * 800)
    c = w(tmp_path / "d" / "c.txt", b"k" * 800)
    groups, _ = dup.find([str(tmp_path / "d")])
    with pytest.raises(ValueError):
        dup.delete(groups, {str(a), str(b), str(c)})
    assert a.exists() and b.exists() and c.exists()
    c.write_bytes(b"k" * 801)  # modifié depuis l'analyse
    n, freed, errors = dup.delete(groups, {str(b), str(c)})
    assert n == 1 and freed == 800 and not b.exists() and c.exists() and "modifié" in errors[0]
    assert len(groups[0].files) == 2


# --------------------------------------------------------------------------- analyse du disque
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
