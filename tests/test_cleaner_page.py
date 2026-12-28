"""Page Nettoyage : trois étapes, confirmation."""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from supcleaner.core.config import Settings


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


def test_nothing_personal_is_checked_by_default():
    from supcleaner.cleaning import engine
    rules = engine.all_rules(only_available=False, include_winapp2=False)
    chosen = {r.name for r in rules if r.default or engine.recommended(r)}
    assert not {n for n in chosen if "istorique" in n or "passe" in n or "ookie" in n or "Corbeille" in n}
    assert any("Cache Internet" in n for n in chosen)
