"""Redémarrage dans le BIOS."""
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from supcleaner import health
from supcleaner.health import repair


def test_restart_to_firmware(monkeypatch):
    calls, codes = [], [203, 0]
    monkeypatch.setattr(repair.stream, "run_capture",
                        lambda args, timeout: calls.append(args) or SimpleNamespace(returncode=codes[len(calls) - 1]))
    repair.restart_to_firmware()
    assert len(calls) == 2 and calls[0][1:] == ["/r", "/fw", "/t", "0"]
    calls.clear(); codes[:] = [203, 203]
    with pytest.raises(RuntimeError, match="203"):
        repair.restart_to_firmware()


@pytest.mark.parametrize("answer, asked", [(QMessageBox.No, 0), (QMessageBox.Yes, 1)])
def test_firmware_button_asks_first(monkeypatch, answer, asked):
    from supcleaner.gui import health_page
    app = QApplication.instance() or QApplication([])
    done, texts = [], []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: texts.append(a[2]) or answer)
    monkeypatch.setattr(health_page.workers, "start", lambda o, fn, **k: done.append(fn))
    p = health_page.HealthPage(True)
    p.checks = [health.Check("Sécurité", "Démarrage sécurisé", "warn", "désactivé", fix="firmware")]
    p._fill(p.checks)
    p.tree.setCurrentItem(p.tree.topLevelItem(0).child(0))
    p.btn_fix.click()
    assert len(done) == asked and "clé de récupération" in texts[0] and "Secure Boot" in texts[0]
    p.deleteLater(); app.processEvents()


@pytest.mark.parametrize("name, setting", [("Démarrage sécurisé", "Secure Boot"),
                                           ("Intégrité de la mémoire", "Virtualization Technology")])
def test_help_to_enter_the_bios(monkeypatch, name, setting):
    """Le réglage cité est celui de la ligne choisie (« Secure Boot » était annoncé pour la virtualisation en 1.5.4)."""
    from supcleaner.gui import health_page
    app = QApplication.instance() or QApplication([])
    shown = []
    monkeypatch.setattr(QMessageBox, "exec", lambda box: shown.append(box.text()))
    p = health_page.HealthPage(False)
    p._fill([health.Check("Sécurité", name, "warn", "désactivé", fix="firmware"), health.Check("Sécurité", "Autre", "ok", "")])
    p.tree.setCurrentItem(p.tree.topLevelItem(0).child(0))
    assert not p.btn_bios.isHidden() and not p.btn_fix.isEnabled()        # l'aide sert aussi sans droits administrateur
    p.btn_bios.click()
    assert "tapotez" in shown[0] and setting in shown[0].rsplit("Le réglage à changer", 1)[1]
    p.tree.setCurrentItem(p.tree.topLevelItem(0).child(1))
    assert p.btn_bios.isHidden()
    p.deleteLater(); app.processEvents()
