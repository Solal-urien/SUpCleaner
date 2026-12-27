"""1.2.1 : règles communautaires qui touchent des données personnelles, et cas trouvés par la mutation."""
import sys

import pytest

from supcleaner.cleaning import winapp2
from supcleaner.core import updater as up


@pytest.mark.parametrize("name, word", [
    ("Windows Notepad", "jamais enregistrées"), ("Windows Clock", "alarmes"),
    ("Google Chrome Web Storage", "déconnexions"), ("Microsoft Edge Web Storage", "déconnexions")])
def test_rules_with_personal_data_ask_first(name, word):
    entry = winapp2.parse(f"[{name} *]\nLangSecRef=3025\nFileKey1=%LocalAppData%\\X|*\n")[0]
    assert word in winapp2.Winapp2Rule(entry, "x").sensitive


def test_notepad_must_be_closed():
    assert winapp2.processes_for("Windows Windows Notepad") == ["Notepad.exe"]
    assert winapp2.sensitivity("Windows Calculator") == "" and winapp2.processes_for("Windows Calculator") == []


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
