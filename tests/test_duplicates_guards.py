"""Garde-fous des doublons, ajoutés après le test de mutation (cosmic-ray)."""
import os
import time
from pathlib import Path

import pytest

from conftest import make_dir_link
from supcleaner import duplicates as dup


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    (tmp_path / "local").mkdir()


def w(p: Path, data: bytes, mtime: float | None = None) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    if mtime is not None:
        os.utime(p, (mtime, mtime))
    return p


def names(files):
    return sorted(Path(f.path).name for f in files)


def test_size_limits_are_inclusive(tmp_path):
    w(tmp_path / "d" / "a", b"x"); w(tmp_path / "d" / "b", b"x")               # 1 octet : détecté
    groups, _ = dup.find([str(tmp_path / "d")], min_size=0)
    assert len(groups) == 1 and groups[0].size == 1
    w(tmp_path / "e" / "a", b"y" * 100); w(tmp_path / "e" / "b", b"y" * 100)
    assert len(dup.find([str(tmp_path / "e")], min_size=100)[0]) == 1         # pile la taille minimale
    assert dup.find([str(tmp_path / "e")], min_size=101)[0] == []


def test_skipped_entries_do_not_stop_the_folder_scan(tmp_path):
    d = tmp_path / "d"
    w(d / "0vide.txt", b"")                                   # ignoré (vide), trié en premier
    w(d / "1petit.txt", b"p")                                 # ignoré (taille minimale)
    w(d / ".git" / "x", b"g" * 50)                            # dossier ignoré
    make_dir_link(d / ".git", d / "2lien")
    w(d / "zz_a.bin", b"z" * 50); w(d / "zz_b.bin", b"z" * 50)
    groups, st = dup.find([str(d)], min_size=10)
    assert len(groups) == 1 and names(groups[0].files) == ["zz_a.bin", "zz_b.bin"]
    assert st.skipped_empty == 1 and st.skipped_small == 1 and st.skipped_dirs == 1


def test_unreadable_file_is_an_error_not_a_duplicate(tmp_path, monkeypatch):
    a = w(tmp_path / "d" / "a", b"r" * 500); w(tmp_path / "d" / "b", b"r" * 500)
    real_open = open

    def fake_open(path, *args, **kw):
        if str(path) == str(a):
            raise PermissionError("verrouillé")
        return real_open(path, *args, **kw)
    monkeypatch.setattr(dup, "open", fake_open, raising=False)
    groups, st = dup.find([str(tmp_path / "d")])
    assert groups == [] and st.errors == 1


def test_partial_hash_reads_head_and_tail(tmp_path):
    size = dup.PARTIAL * 3
    data = os.urandom(size)
    p = w(tmp_path / "f", data)
    st = dup.DupStats()
    dg = dup._hash(str(p), True, st, None)
    assert st.hashed_bytes == 2 * dup.PARTIAL
    import hashlib
    h = hashlib.blake2b(digest_size=20); h.update(data[:dup.PARTIAL]); h.update(data[-dup.PARTIAL:])
    assert dg == h.hexdigest()
    st2 = dup.DupStats()
    h2 = hashlib.blake2b(digest_size=20); h2.update(data)
    assert dup._hash(str(p), False, st2, None) == h2.hexdigest() and st2.hashed_bytes == size


def _group(tmp_path, specs):
    """specs : liste de (nom, mtime). Construit un groupe dans cet ordre exact."""
    files = []
    for name, mt in specs:
        p = w(tmp_path / name, b"s" * 300, mt)
        files.append(dup.FileRef(str(p), 300, mt))
    return dup.DupGroup(300, "x", files)


def test_auto_select_modes(tmp_path):
    now = time.time()
    g = _group(tmp_path, [("bb/long/chemin/f.txt", now - 50), ("a/f.txt", now - 100), ("c/f.txt", now - 10)])
    kept = lambda sel: [f for f in g.files if f not in sel][0].path
    assert kept(dup.auto_select(g, "shortest")).endswith(os.path.join("a", "f.txt"))
    assert kept(dup.auto_select(g, "oldest")).endswith(os.path.join("a", "f.txt"))
    assert kept(dup.auto_select(g, "newest")).endswith(os.path.join("c", "f.txt"))
    # dossier préféré absent du groupe ou non fourni : on garde le plus ancien
    assert kept(dup.auto_select(g, "dir", str(tmp_path / "ailleurs"))).endswith(os.path.join("a", "f.txt"))
    assert kept(dup.auto_select(g, "dir", "")).endswith(os.path.join("a", "f.txt"))
    assert kept(dup.auto_select(g, "dir", str(tmp_path / "c"))).endswith(os.path.join("c", "f.txt"))
    for mode in ("oldest", "newest", "shortest", "dir", "inconnu"):
        assert len(dup.auto_select(g, mode, str(tmp_path / "c"))) == 2


def test_delete_continues_past_unselected_and_changed_files(tmp_path):
    now = time.time() - 1000
    g = _group(tmp_path, [("keep.txt", now), ("changed.txt", now), ("del1.txt", now), ("del2.txt", now)])
    os.utime(tmp_path / "changed.txt", (now + 100, now + 100))       # même taille, date changée
    sel = {str(tmp_path / n) for n in ("changed.txt", "del1.txt", "del2.txt")}
    n, freed, errors = dup.delete([g], sel)
    assert n == 2 and freed == 600 and len(errors) == 1 and "changed.txt" in errors[0]
    assert (tmp_path / "keep.txt").exists() and (tmp_path / "changed.txt").exists()
    assert not (tmp_path / "del1.txt").exists() and not (tmp_path / "del2.txt").exists()
    assert names(g.files) == ["changed.txt", "keep.txt"]


def test_delete_reports_missing_file_and_check_selection(tmp_path):
    now = time.time() - 1000
    g = _group(tmp_path, [("a.txt", now), ("b.txt", now)])
    (tmp_path / "b.txt").unlink()
    n, _, errors = dup.delete([g], {str(tmp_path / "b.txt")})
    assert n == 0 and len(errors) == 1
    assert dup.check_selection([g], {str(tmp_path / "a.txt"), str(tmp_path / "b.txt")}) == ["a.txt"]
    assert dup.check_selection([g], {str(tmp_path / "a.txt")}) == []


def test_default_roots(tmp_path, monkeypatch):
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    (tmp_path / "Documents").mkdir(); (tmp_path / "Downloads").mkdir()
    (tmp_path / "OneDrive" / "Images").mkdir(parents=True)
    assert dup.default_roots() == [str(tmp_path / "Documents"), str(tmp_path / "Downloads"),
                                   str(tmp_path / "OneDrive" / "Images")]


def test_wasted_space_counts_all_but_one_copy():
    g = dup.DupGroup(1000, "x", [dup.FileRef(f"f{i}", 1000, 0) for i in range(3)])
    assert g.wasted == 2000
    g.files.pop()
    assert g.wasted == 1000


def test_last_copy_is_kept_when_the_other_one_vanished(tmp_path):
    a, b = tmp_path / "a.bin", tmp_path / "b.bin"
    a.write_bytes(b"x" * 2000); b.write_bytes(b"x" * 2000)
    groups, _ = dup.find([str(tmp_path)])
    b.unlink()                                      # la copie à garder a disparu depuis l'analyse
    n, _, errors = dup.delete(groups, {str(a)})
    assert n == 0 and a.exists() and errors


def test_last_folder_copy_is_kept_when_the_other_one_vanished(tmp_path):
    import shutil
    for d in ("a", "b"):
        (tmp_path / d).mkdir()
        (tmp_path / d / "f.bin").write_bytes(b"x" * 2000)
    groups, _ = dup.find_folders([str(tmp_path)])
    shutil.rmtree(tmp_path / "b")
    n, _, errors = dup.delete_folders(groups, {str(tmp_path / "a")})
    assert n == 0 and (tmp_path / "a").is_dir() and errors


@pytest.mark.parametrize("size, shift", [(299, 0), (301, 0), (300, 3), (300, -3)])
def test_file_changed_since_the_scan_is_never_deleted(tmp_path, size, shift):
    """Taille ou date différente, dans un sens ou dans l'autre ; le groupe suivant est quand même traité."""
    old = float(int(time.time()) - 1000)
    g1, g2 = _group(tmp_path / "1", [("a", old), ("b", old)]), _group(tmp_path / "2", [("a", old), ("b", old)])
    w(tmp_path / "1" / "b", b"s" * size, old + shift)
    chosen = {str(tmp_path / d / "b") for d in "12"}
    n, _, errors = dup.delete([g1, g2], chosen)
    assert n == 1 and len(errors) == 1 and (tmp_path / "1" / "b").exists()
    w(tmp_path / "3" / "x", b"")
    g3 = _group(tmp_path / "3", [("a", old), ("b", old)])
    w(tmp_path / "3" / "a", b"s" * size, old + shift)                       # cette fois, c'est la copie à garder
    n, _, errors = dup.delete([g3], {str(tmp_path / "3" / "b")})
    assert n == 0 and "disparu ou changé" in errors[0] and (tmp_path / "3" / "b").exists()


def test_unreadable_folder_does_not_stop_the_scan(tmp_path, monkeypatch):
    for n in ("a", "m", "z"):
        w(tmp_path / "d" / n / "f", b"r" * 40)
    real = dup.os.scandir

    def scandir(path):
        if Path(path).name == "m":
            raise PermissionError(path)
        return real(path)
    monkeypatch.setattr(dup.os, "scandir", scandir)
    groups, st = dup.find([str(tmp_path / "d" / "m"), str(tmp_path / "d"), str(tmp_path / "d")])
    assert [len(g.files) for g in groups] == [2] and st.errors == 1 and st.scanned == 2


def test_online_files_are_never_read(tmp_path, monkeypatch):
    """Lire un fichier resté en ligne (OneDrive) le téléchargerait."""
    w(tmp_path / "d" / "a", b"o" * 60); w(tmp_path / "d" / "b", b"o" * 60)
    w(tmp_path / "d" / "y", b"k" * 50); w(tmp_path / "d" / "z", b"k" * 50)
    monkeypatch.setattr(dup.fsinfo, "is_cloud_only", lambda st: st.st_size == 60)
    groups, st = dup.find([str(tmp_path / "d")])
    assert [g.size for g in groups] == [50] and st.skipped_cloud == 2
