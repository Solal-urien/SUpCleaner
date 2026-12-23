import json
from pathlib import Path

import pytest

from supcleaner import extensions as ex


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))


def jw(p: Path, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data), encoding="utf-8")


def test_chromium(tmp_path):
    prof = tmp_path / "local" / "Google" / "Chrome" / "User Data" / "Default"
    jw(prof / "Secure Preferences", {"extensions": {"settings": {
        "aaa": {"location": 1, "path": "aaa/1.0_0", "from_webstore": True},
        "bbb": {"location": 1, "path": "bbb/2.1_0", "disable_reasons": [1]},
        "ccc": {"location": 5, "manifest": {"name": "Composant"}},
        "ddd": {"location": 4, "path": str(tmp_path / "dev"), "manifest": {
            "name": "Dev", "version": "0.1", "permissions": ["debugger"]}},
    }}})
    jw(prof / "Extensions" / "aaa" / "1.0_0" / "manifest.json", {
        "name": "__MSG_appName__", "default_locale": "en", "version": "1.0",
        "permissions": ["storage", "cookies"], "host_permissions": ["<all_urls>"],
        "update_url": "https://clients2.google.com/service/update2/crx"})
    jw(prof / "Extensions" / "aaa" / "1.0_0" / "_locales" / "en" / "messages.json",
       {"appName": {"message": "Bloqueur"}})
    jw(prof / "Extensions" / "bbb" / "2.1_0" / "manifest.json", {"name": "Thème", "version": "2.1",
                                                                  "permissions": ["storage"]})
    got = {e.id: e for e in ex.collect()}
    assert set(got) == {"aaa", "bbb", "ddd"}
    a = got["aaa"]
    assert a.name == "Bloqueur" and a.enabled and a.from_store and a.risk == "élevé"
    assert "tous les sites" in a.risk_reasons and "cookies" in a.risk_reasons
    assert not got["bbb"].enabled and got["bbb"].risk == "faible"
    assert got["ddd"].unpacked and got["ddd"].risk == "élevé"
    assert ex.store_url(a).endswith("/aaa")


def test_firefox(tmp_path):
    prof = tmp_path / "roaming" / "Mozilla" / "Firefox" / "Profiles" / "x.default"
    (prof).mkdir(parents=True); (prof / "prefs.js").write_text("", encoding="utf-8")
    jw(prof / "extensions.json", {"addons": [
        {"id": "ublock@x", "type": "extension", "location": "app-profile", "active": True,
         "defaultLocale": {"name": "uBlock"}, "version": "1.6", "signedState": 2,
         "userPermissions": {"permissions": ["webRequest", "storage"], "origins": ["<all_urls>"]}},
        {"id": "builtin@mozilla", "type": "extension", "location": "app-builtin"},
        {"id": "theme@x", "type": "theme", "location": "app-profile"},
    ]})
    got = ex.collect()
    assert [e.name for e in got] == ["uBlock"]
    assert got[0].risk == "élevé" and got[0].from_store


def test_assess():
    assert ex.assess(["storage"], []) == ("faible", [])
    assert ex.assess(["tabs"], [])[0] == "moyen"
    assert ex.assess([], ["*://*/*"])[0] == "moyen"
