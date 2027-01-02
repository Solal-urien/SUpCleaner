"""Page Nettoyage : trois étapes, confirmation."""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from supcleaner.core.config import Settings
from supcleaner.core.models import CleanReport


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
    assert "3.9 Ko récupérables au total, dont 2.9 Ko" in page.summary.text()          # Beta, décochée, est mesurée aussi
    tick(page, "Beta", True)                                             # cocher suffit, sans nouvelle analyse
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


def test_common_files_go_to_the_ticked_rule(tmp_path):
    """Tout est analysé : une règle décochée ne doit pas garder pour elle un fichier qu'une règle cochée supprime."""
    from supcleaner.cleaning import engine
    from supcleaner.core.models import ScanEntry
    both, only = tmp_path / "commun", tmp_path / "seul"
    a, b, c = (ScanEntry(n, n, "Windows") for n in "abc")
    a.add(both, 10); a.add(only, 5); b.add(both, 10); c.add(both, 10)
    engine.dedupe([a, b, c])
    assert (a.bytes, b.bytes, c.bytes) == (15, 0, 0) and b.overlap_files == 1 and b.overlap_bytes == 10
    engine.allot([a, b, c], {"b", "c"})
    assert (a.files, b.files, c.files) == ([only], [both], []) and (a.bytes, b.bytes, a.overlap_bytes) == (5, 10, 10)
    engine.allot([a, b, c], {"a", "b"})
    assert (a.files, b.files) == ([only, both], []) and (a.sizes, a.bytes, a.overlap_files) == ([5, 10], 15, 0)


def test_open_browser_matters_only_if_ticked(page, monkeypatch):
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or QMessageBox.No)
    beta = page.rule_by_id["Beta"]
    monkeypatch.setattr(beta, "processes", ["navigateur.exe"], raising=False)
    monkeypatch.setattr(beta, "scan", lambda ctx: SimpleNamespace(
        rule_id="Beta", skipped_reason="navigateur.exe est ouvert", note="", files=[], sizes=[], bytes=0, count=0, shared=[]))
    page.btn_scan.click()
    assert not asked
    tick(page, "Beta", True)
    page.btn_scan.click()
    assert len(asked) == 1 and "fermer" in asked[0]


def test_sizes_are_coloured_by_space_to_free(page):
    from supcleaner.gui.common import BAD, GOOD, WARN, size_color
    mb = 1024 ** 2
    assert [size_color(n) for n in (0, 1, 100 * mb - 1, 100 * mb, 1024 * mb - 1, 1024 * mb)] \
        == [None, GOOD, GOOD, WARN, WARN, BAD]
    page.btn_scan.click()
    colors = {i.text(0): i.foreground(1).color().name() for i in page._rule_items() if i.text(1)}
    assert colors == {"Alpha": GOOD.name(), "Beta": GOOD.name()}          # « Vide » n'a ni taille ni couleur
    page._clean_done(CleanReport(simulated=False))
    assert not [i for i in page._rule_items() if i.text(1)] and page.last_clean is not None


def test_a_cancelled_scan_is_not_used_by_the_diagnostic(page):
    page.start_scan()
    assert len(page.last_scan) == 3
    page.ctx.cancel.set()
    page._scan_done(list(page.entries.values())[:1])
    tick(page, "Beta", True)
    assert page.last_scan == [] and "relancez" in page.status.text()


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


def test_rules_updated_in_the_background_never_erase_an_analysis(page):
    rules = page.rules[:1]
    page.btn_scan.click()
    page.offer_rules(rules)
    assert len(page.rules) == 3 and page.entries             # analyse affichée : au prochain lancement
    page.entries.clear()
    page.settings.winapp2_enabled = False
    page.offer_rules(rules)
    assert len(page.rules) == 3
    page.settings.winapp2_enabled = True
    page.offer_rules(rules)
    assert page.rules == rules and [i.text(0) for i in page._rule_items()] == ["Alpha"]


def test_number_of_passes_is_chosen_next_to_the_clean_button(page, monkeypatch):
    """Enregistré dès le choix, utilisé par le nettoyage, rappelé avant de supprimer et figé pendant le travail."""
    from supcleaner.gui.cleaner_page import CleanerPage
    assert page.passes.currentData() == page.settings.secure_passes == 0
    page.passes.setCurrentIndex(page.passes.findData(3))
    assert Settings.load().secure_passes == 3
    again = CleanerPage(Settings.load(), page.history, True)
    assert again.passes.currentData() == 3
    again.close()

    page.start_scan()
    asked = []
    monkeypatch.setattr(QMessageBox, "exec", lambda box: asked.append(box.informativeText()) or 0)
    page._confirm(list(page.entries.values()))
    assert "3 passe(s)" in asked[0]
    page._busy(True)
    assert not page.passes.isEnabled()
    page._busy(False)
    assert page.passes.isEnabled()
