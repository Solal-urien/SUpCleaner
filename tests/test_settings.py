"""Réglages illisibles ou écrits par une ancienne version."""
import json

from supcleaner.core.config import Settings


def test_unreadable_settings_fall_back_to_defaults():
    Settings.path().write_text("[1, 2]", encoding="utf-8")
    assert Settings.load() == Settings()


def test_old_settings_with_simulation_still_load():
    Settings.path().write_text(json.dumps({"simulation": True, "theme": "light"}), encoding="utf-8")
    assert Settings.load().theme == "light"
