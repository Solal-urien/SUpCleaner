"""Navigateur encore installé, ou seulement ses données laissées sur le PC."""
import json
import os
from pathlib import Path

import pytest

from supcleaner import extensions
from supcleaner.cleaning import browsers
from supcleaner.core import registry

FIREFOX = next(b for b in browsers.BROWSERS if b.key == "firefox")
APP_PATH = r"Software\Microsoft\Windows\CurrentVersion\App Paths\firefox.exe"
CLIENT = r"Software\Clients\StartMenuInternet\Firefox-308046B0AF4A39CB\shell\open\command"


@pytest.fixture
def reg(monkeypatch):
    fake = registry.FakeRegistry()
    monkeypatch.setattr(registry, "REG", fake)
    return fake


@pytest.mark.parametrize("hive, key", [("HKLM", APP_PATH), ("HKCU", APP_PATH), ("HKLM", CLIENT)])
def test_registered_browser_must_still_be_on_disk(reg, tmp_path, hive, key):
    exe = tmp_path / "Mozilla Firefox" / "firefox.exe"        # jamais le vrai dossier : Firefox est installé sur GitHub Actions
    assert not browsers.installed(FIREFOX)
    reg.put(hive, key, {"": f'"{exe}"'})
    assert not browsers.installed(FIREFOX)                 # inscription oubliée par une désinstallation
    exe.parent.mkdir()
    exe.touch()
    assert browsers.installed(FIREFOX)


def test_store_version_is_recognized(reg):
    alias = Path(os.environ["LOCALAPPDATA"], "Microsoft", "WindowsApps", "firefox.exe")
    alias.parent.mkdir(parents=True)
    alias.touch()
    assert browsers.installed(FIREFOX)


def test_extensions_say_when_the_browser_is_gone(reg, monkeypatch):
    prof = Path(os.environ["APPDATA"], "Mozilla", "Firefox", "Profiles", "abc.default")
    prof.mkdir(parents=True)
    (prof / "prefs.js").touch()
    (prof / "extensions.json").write_text(json.dumps({"addons": [
        {"id": "x@y", "type": "extension", "location": "app-profile", "active": True}]}), encoding="utf-8")
    assert [e.browser_name for e in extensions.collect()] == ["Mozilla Firefox (désinstallé)"]
    monkeypatch.setattr(extensions, "installed", lambda _b: True)
    assert [e.browser_name for e in extensions.collect()] == ["Mozilla Firefox"]


def test_cleaner_page_says_when_the_browser_is_gone(reg, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from supcleaner.core.config import Settings
    from supcleaner.core.history import History
    from supcleaner.gui.cleaner_page import CleanerPage
    app = QApplication.instance() or QApplication([])
    prof = Path(os.environ["APPDATA"], "Mozilla", "Firefox", "Profiles", "abc.default")
    prof.mkdir(parents=True)
    (prof / "prefs.js").touch()
    page = CleanerPage(Settings(), History(), True)
    assert page.tree.findItems("Mozilla Firefox (désinstallé, données restantes)",
                               Qt.MatchExactly | Qt.MatchRecursive)
    page.deleteLater()
    app.processEvents()
