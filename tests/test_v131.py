"""1.3.1 : modules internes de Firefox."""
import json
from types import SimpleNamespace

from supcleaner import extensions as ex


def test_firefox_internal_modules_are_hidden_but_not_foreign_ones(tmp_path):
    places = ["app-builtin-addons", "app-builtin", "app-system-addons", "app-system-profile", "app-system-defaults",
              "app-profile", "app-global", "app-system-local", "app-temporary"]
    addons = [{"id": p, "type": "extension", "location": p, "active": True} for p in places]
    (tmp_path / "extensions.json").write_text(json.dumps({"addons": addons}), encoding="utf-8")
    found = ex.firefox_extensions(SimpleNamespace(key="firefox", name="Mozilla Firefox"), tmp_path)
    assert [e.id for e in found] == ["app-profile", "app-global", "app-system-local", "app-temporary"]
    assert not any(e.from_store for e in found)              # sans signature : toujours signalées
