"""Journal : anonymisation, erreurs de la version en cours, messages de Qt."""
import sys
from pathlib import Path

import pytest

from supcleaner.core import log as logmod


@pytest.mark.parametrize("text, secrets", [
    (r"Échec : C:\Users\Jean Dupont\Mes Documents\bilan secret.docx introuvable", ["Dupont", "Documents", "secret"]),
    (r"'C:\\Users\\Jean Dupont\\AppData\\x.log'", ["Dupont", "AppData"]),
    (r"D:\Photos de famille\Noël : accès refusé", ["famille", "Noël"]),
])
def test_paths_with_spaces_are_fully_hidden(text, secrets):
    out = logmod.sanitize(text)
    assert not [s for s in secrets if s in out], out
    assert "<chemin>" in out


def test_text_after_a_path_stays_readable():
    assert "accès refusé" in logmod.sanitize(r"D:\Photos de famille\Noël : accès refusé")


def test_log_only_shows_errors_of_the_current_version():
    from supcleaner import __version__
    logmod.log_path().write_text(
        "2026-12-13 01:26:22 ERROR [x] Échec ancien\nTraceback\n"
        f"2026-12-22 10:00:00 INFO [x] Démarrage de SUpCleaner {__version__}, administrateur : True\n"
        "2026-12-22 10:01:00 WARNING [x] Nouveau\n", encoding="utf-8")
    lines, hidden = logmod.recent()
    assert len(lines) == 1 and "Nouveau" in lines[0] and hidden == 1


def test_sanitize(monkeypatch):
    monkeypatch.setenv("USERNAME", "camille")
    monkeypatch.setenv("COMPUTERNAME", "PC-TEST")
    txt = r'Échec : C:\Users\camille\AppData\x.db verrouillé ; PC PC-TEST ; \\serveur\partage\f'
    out = logmod.sanitize(txt)
    assert "camille" not in out.lower() and "AppData" not in out and "serveur" not in out
    assert out.count("<chemin>") == 2

    proj = str(Path(logmod.__file__).resolve().parents[2])
    assert logmod.sanitize(f'File "{proj}/supcleaner/gui/workers.py"') == 'File "<projet>/supcleaner/gui/workers.py"'


def test_no_qt_message_crash_without_console(monkeypatch):
    from supcleaner.core import log as logmod
    from PySide6.QtCore import qInstallMessageHandler, qWarning
    logmod.install_qt_handler()
    monkeypatch.setattr(sys, "stderr", None)
    try:
        qWarning("essai")
    finally:
        qInstallMessageHandler(None)
