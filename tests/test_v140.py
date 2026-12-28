"""1.4.0 : nettoyage en trois étapes, restes de logiciels sans faux positifs."""
import json
import os
import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from supcleaner import orphans as orp
from supcleaner.cleaning import winapp2
from supcleaner.core.config import Settings
from supcleaner.core.models import CleanReport
from supcleaner.uninstaller import Program

OLD = time.time() - 90 * 86400


def folder(base, name, *files):
    d = base / name
    d.mkdir(parents=True)
    for f in files:
        p = d / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * 50)
        os.utime(p, (OLD, OLD))
    return d


def find(base, programs=(), services=()):
    ctx = orp.Context(list(programs), [], [], services=frozenset(services))
    return {o.name: o for o in orp.find_folders(ctx, [(base, "Program Files")])}


# ----------------------------------------------------------------------------- restes : capture du 28/12/2026
def test_windows_and_shared_folders_are_never_offered(tmp_path):
    for name in ("Whesvc", "SoftwareDistribution", "boost_interprocess", "WinSparkle", "Fortemedia", "Steinberg",
                 "VstPlugins"):
        folder(tmp_path, name, "a.dat")
    assert find(tmp_path) == {}


def test_folder_named_after_a_service_or_a_word_of_a_program(tmp_path):
    for name in ("vlc", "MonService", "Autre"):
        folder(tmp_path, name, "a.dat")
    vlc = Program("VLC media player", "VideoLAN")
    assert set(find(tmp_path, [vlc], ["monservice"])) == {"Autre"}
    assert set(find(tmp_path)) == {"vlc", "MonService", "Autre"}         # VLC désinstallé : vrai reste


@pytest.mark.parametrize("name, owner, services", [
    ("Cycling '74", Program("Ableton Live 12 Suite", "Ableton"), ()), ("Max 8", Program("Ableton Live 12", ""), ()),
    ("Piriform", Program("CCleaner Browser", "Gen Digital"), ()), ("Avast Software", Program("CCleaner", "X"), ()),
    ("iLok License Manager", None, ["pacelicensedservices"])])
def test_related_names(tmp_path, name, owner, services):
    folder(tmp_path, name, "a.dat")
    assert find(tmp_path, [owner] if owner else [], services) == {}
    assert name in find(tmp_path)


@pytest.mark.parametrize("name, files", [
    ("Plugin Alliance", ["reglages.dat"]), ("Inconnu Audio", ["x.vst3"]), ("Inconnu Audio", ["VST/x.dll"]),
    ("Inconnu Audio", ["x.vst3/Contents/a.bin"])])
def test_audio_modules_stay_at_low_confidence(tmp_path, name, files):
    folder(tmp_path, name, *files)
    o = find(tmp_path)[name]
    assert o.confidence == "faible" and "musique" in o.reason


def test_signer_removes_or_names_the_owner(tmp_path):
    for name in ("ErgonomicKBNotification", "XSense", "Gardien", "Faux"):
        folder(tmp_path, name, "app.exe", "petit.dll")
    signers = {"ErgonomicKBNotification": (True, "Microsoft Corporation"), "XSense": (True, "Société Inconnue"),
               "Gardien": (True, "VideoLAN"), "Faux": (False, "Microsoft Corporation")}
    programs = [Program("VLC media player", "VideoLAN")]
    found = list(find(tmp_path, programs).values())

    def describe(paths):
        return {p: SimpleNamespace(signed="Valide" if s else "Non signé", signer=w if s else "", company=w)
                for p in paths for s, w in [signers[os.path.basename(os.path.dirname(p))]]}
    kept = {o.name: o for o in orp.check_signers(found, programs, describe)}
    assert set(kept) == {"XSense", "Faux"}                               # un nom sans signature ne protège pas
    assert "éditeur : Société Inconnue" in kept["XSense"].reason


# ----------------------------------------------------------------------------- nettoyage
@pytest.fixture
def page(monkeypatch, tmp_path):
    from supcleaner.cleaning.file_rules import FileRule
    from supcleaner.core.history import History
    from supcleaner.gui import cleaner_page
    app = QApplication.instance() or QApplication([])
    rules = []
    for name, size in (("Alpha", 3000), ("Beta", 1000), ("Vide", 0)):
        d = tmp_path / name; d.mkdir()
        if size:
            (d / "f").write_bytes(b"x" * size)
        rules.append(FileRule({"id": name, "group": "G", "name": name, "default": name != "Beta",
                               "targets": [{"path": str(d)}]}, "Windows"))
    monkeypatch.setattr(cleaner_page.engine, "all_rules", lambda include_winapp2=True: rules)

    def start(owner, fn, *a, on_done, **k):
        out = fn(*a)
        QApplication.instance().processEvents()
        on_done(out)
        return SimpleNamespace(progress=SimpleNamespace(emit=lambda t: None))
    monkeypatch.setattr(cleaner_page.workers, "start", start)
    p = cleaner_page.CleanerPage(Settings(), History(), True)
    p.folder = tmp_path
    yield p
    p.deleteLater(); app.processEvents()


def tick(page, name, on):
    it = next(i for i in page._rule_items() if i.text(0) == name)
    it.setCheckState(0, Qt.Checked if on else Qt.Unchecked)


def test_three_steps(page, monkeypatch):
    assert not page.btn_clean.isEnabled() and page.btn_scan.objectName() == "primary"
    page.btn_scan.click()
    assert (page.folder / "Alpha" / "f").exists()                        # analyser ne supprime rien
    assert page.btn_clean.isEnabled() and "2.9 Ko" in page.btn_clean.text() and page.btn_scan.objectName() == ""
    tick(page, "Beta", True)
    assert "relancez" in page.status.text() and "2.9 Ko" in page.btn_clean.text()
    page.btn_scan.click()
    assert "3.9 Ko" in page.btn_clean.text()
    tick(page, "Alpha", False)                                           # décocher suffit, sans nouvelle analyse
    assert "1000 o" in page.btn_clean.text()
    monkeypatch.setattr(page, "_confirm", lambda entries: False)
    page.btn_clean.click()
    assert (page.folder / "Beta" / "f").exists()
    monkeypatch.setattr(page, "_confirm", lambda entries: [e.rule_id for e in entries] == ["Beta"])
    page.btn_clean.click()
    assert (page.folder / "Alpha" / "f").exists() and not (page.folder / "Beta" / "f").exists()
    assert not page.btn_clean.isEnabled() and page.btn_clean.text() == "Nettoyer"
    assert page.history.total_freed() == 1000


def test_confirmation_defaults_to_cancel(page, monkeypatch):
    page.btn_scan.click()
    seen = []

    def fake_exec(box):
        seen.append((box.defaultButton().text(), box.text(), box.informativeText()))
        return 0
    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    assert page._confirm(page._to_clean()) is False
    default, text, details = seen[0]
    assert default == "Annuler" and "2.9 Ko" in text and "Alpha" in details


def test_old_settings_with_simulation_still_load():
    Settings.path().write_text(json.dumps({"simulation": True, "theme": "light"}), encoding="utf-8")
    assert Settings.load().theme == "light"


def test_creative_software_asks_first():
    assert "projets" in winapp2.sensitivity("Microsoft Clipchamp") and "Live" in winapp2.sensitivity("Ableton Live")


def test_old_simulations_stay_out_of_the_total():
    from supcleaner.core.history import History
    h = History()
    h.add(CleanReport(simulated=True, bytes_freed=500), module="cleaner")
    assert h.total_freed() == 0


def test_nothing_personal_is_checked_by_default():
    from supcleaner.cleaning import engine
    rules = engine.all_rules(only_available=False, include_winapp2=False)
    chosen = {r.name for r in rules if r.default or engine.recommended(r)}
    assert not {n for n in chosen if "istorique" in n or "passe" in n or "ookie" in n or "Corbeille" in n}
    assert any("Cache Internet" in n for n in chosen)
