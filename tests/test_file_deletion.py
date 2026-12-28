"""Suppression de fichiers : liens, Corbeille, chemins longs."""
import os

from supcleaner.core import fs


def test_secure_delete_keeps_the_other_hard_link_intact(tmp_path):
    """Un cache (pip, uv...) partage parfois ses fichiers par lien physique : écraser l'un détruirait l'autre."""
    used, cached = tmp_path / "installe.py", tmp_path / "cache.py"
    used.write_text("important", encoding="utf-8")
    os.link(used, cached)
    fs.delete_file(cached, passes=1)
    assert not cached.exists() and used.read_text(encoding="utf-8") == "important"


def test_recycle_bin_receives_the_link_not_its_target(tmp_path):
    from conftest import make_dir_link
    target = tmp_path / "vrai"
    target.mkdir()
    (target / "doc.txt").write_text("x", encoding="utf-8")
    link = tmp_path / "lien"
    make_dir_link(target, link)
    assert fs.bin_path(link) == str(link)


def test_no_recycle_bin_on_usb_or_network_drives():
    assert fs.bin_refusal(3) == ""                                   # disque fixe
    assert "Corbeille" in fs.bin_refusal(2) and "Corbeille" in fs.bin_refusal(4)


def test_long_paths_get_extended_prefix():
    from supcleaner.core.fs import LONG_PATH, long_path, short_path
    deep = "C:\\Windows\\SoftwareDistribution\\Download\\" + "a" * 64 + "\\" + "b" * 200 + "\\f.dll"
    assert long_path(deep, platform="win32") == "\\\\?\\" + deep
    assert short_path(long_path(deep, platform="win32")) == deep
    assert long_path("C:\\court.txt", platform="win32") == "C:\\court.txt"          # inchangé
    assert long_path(deep, platform="linux") == deep                                # seulement Windows
    unc = "\\\\serveur\\partage\\" + "x" * LONG_PATH
    assert long_path(unc, platform="win32") == "\\\\?\\UNC\\serveur\\partage\\" + "x" * LONG_PATH
    assert short_path(long_path(unc, platform="win32")) == unc
    pre = long_path(deep, platform="win32")
    assert long_path(pre, platform="win32") == pre                                  # pas de double préfixe
    assert long_path("C:\\a\\..\\" + "b" * LONG_PATH, platform="win32") == "\\\\?\\C:\\" + "b" * LONG_PATH
