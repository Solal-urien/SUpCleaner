"""Lecture des bases des navigateurs."""
import os
import sqlite3

from supcleaner.cleaning import browsers


def test_database_opens_with_special_characters_in_the_path(tmp_path):
    d = tmp_path / "C# 100% ?" if os.name != "nt" else tmp_path / "C# 100%25"
    d.mkdir()
    db = d / "History"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE visits (id)")
    con.commit(); con.close()
    con = browsers._connect(db)
    assert browsers._table_exists(con, "visits")
    con.close()


def test_temporary_cookie_copy_is_always_removed(monkeypatch, tmp_path):
    from supcleaner.core.paths import data_dir
    prof = tmp_path / "Default"
    prof.mkdir()
    (prof / "Cookies").write_text("pas une base", encoding="utf-8")
    b = browsers.Browser("chrome", "Chrome", "chromium", str(tmp_path), ["chrome.exe"])
    monkeypatch.setattr(browsers, "BROWSERS", [b])
    assert browsers.cookie_domains() == {}
    assert not list(data_dir().glob("_cookies_tmp*"))
