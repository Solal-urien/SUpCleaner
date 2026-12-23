import os
import sqlite3
import time
from pathlib import Path

import pytest

from supcleaner.cleaning import browsers, engine
from supcleaner.cleaning.base import Context
from supcleaner.cleaning.file_rules import FileRule
from supcleaner.core import fs
from supcleaner.core.config import Settings
from supcleaner.core.history import History


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    (tmp_path / "local").mkdir()
    (tmp_path / "roaming").mkdir()
    return tmp_path


def make_files(root: Path, n=3, size=100, age_h=0):
    root.mkdir(parents=True, exist_ok=True)
    for i in range(n):
        p = root / f"f{i}.tmp"
        p.write_bytes(b"x" * size)
        if age_h:
            t = time.time() - age_h * 3600
            os.utime(p, (t, t))


def ctx(**kw):
    s = Settings(simulation=kw.pop("simulation", False), **kw)
    return Context(settings=s)


def test_file_rule_scan_and_clean(tmp_path):
    make_files(tmp_path / "local" / "Temp" / "sub", n=3, size=100, age_h=48)
    make_files(tmp_path / "local" / "Temp", n=2, size=50, age_h=0)  # récents : ignorés
    rule = FileRule({"id": "t", "name": "Temp", "targets": [
        {"path": "%LOCALAPPDATA%\\Temp".replace("\\", os.sep), "min_age_hours": "temp"}]}, "Windows")
    c = ctx()
    entry = rule.scan(c)
    assert entry.bytes == 300 and len(entry.files) == 3
    rep = engine.clean([rule], [entry], c)
    assert rep.bytes_freed == 300 and not rep.errors
    assert not (tmp_path / "local" / "Temp" / "sub").exists()  # dossier vide retiré
    assert len(list((tmp_path / "local" / "Temp").iterdir())) == 2


def test_simulation_deletes_nothing(tmp_path):
    make_files(tmp_path / "c", n=4, size=10)
    rule = FileRule({"id": "t", "name": "C", "targets": [{"path": str(tmp_path / "c")}]}, "Windows")
    c = ctx(simulation=True)
    rep = engine.clean([rule], [rule.scan(c)], c)
    assert rep.simulated and rep.bytes_freed == 40
    assert len(list((tmp_path / "c").iterdir())) == 4


def test_secure_delete(tmp_path):
    d = tmp_path / "s"; d.mkdir()
    p = d / "secret.txt"
    p.write_bytes(b"mot de passe" * 1000)
    assert fs.delete_file(p, passes=3) == 12000
    assert not any(d.iterdir())


def test_admin_rule_skipped_without_admin(tmp_path):
    rule = FileRule({"id": "a", "name": "A", "admin": True,
                     "targets": [{"path": str(tmp_path)}]}, "Windows")
    assert rule.scan(ctx()).skipped_reason


def _make_chrome(tmp_path) -> Path:
    prof = tmp_path / "local" / "Google" / "Chrome" / "User Data" / "Default"
    make_files(prof / "Cache" / "Cache_Data", n=5, size=1000)
    (prof / "Network").mkdir(parents=True)
    con = sqlite3.connect(prof / "Network" / "Cookies")
    con.execute("CREATE TABLE cookies (host_key TEXT, name TEXT, value BLOB)")
    con.executemany("INSERT INTO cookies VALUES (?,?,?)", [
        (".google.com", "SID", b"1"), ("accounts.google.com", "x", b"1"),
        (".tracker.net", "id", b"1"), ("ads.example.org", "id", b"1"), ("notgoogle.com", "z", b"1"),
    ])
    con.commit(); con.close()
    con = sqlite3.connect(prof / "History")
    con.executescript("""
        CREATE TABLE urls(id INTEGER PRIMARY KEY, url TEXT);
        CREATE TABLE visits(id INTEGER PRIMARY KEY, url INTEGER);
        CREATE TABLE keyword_search_terms(url_id INTEGER);
        CREATE TABLE segments(id INTEGER); CREATE TABLE segment_usage(id INTEGER);
        CREATE TABLE downloads(id INTEGER); CREATE TABLE downloads_url_chains(id INTEGER);
        INSERT INTO urls(url) VALUES ('a'),('b'); INSERT INTO visits(url) VALUES (1),(1),(2);
        INSERT INTO downloads VALUES (1);
    """)
    con.commit(); con.close()
    return prof


def test_whitelist_matching():
    wl = ["google.com"]
    assert browsers.is_whitelisted(".google.com", wl)
    assert browsers.is_whitelisted("accounts.google.com", wl)
    assert not browsers.is_whitelisted("notgoogle.com", wl)
    assert browsers.normalize_domain("https://www.Site.fr/page") == "www.site.fr"


def test_chrome_cookies_whitelist_and_history(tmp_path):
    prof = _make_chrome(tmp_path)
    rules = {r.id: r for r in browsers.browser_rules() if r.available()}
    assert "chrome_cache" in rules and "edge_cache" not in rules
    c = ctx(cookie_whitelist=["google.com"])
    c._procs = set()  # aucun navigateur ouvert
    picked = [rules["chrome_cookies"], rules["chrome_history"], rules["chrome_cache"]]
    entries = [r.scan(c) for r in picked]
    assert entries[0].items == 3 and entries[1].items == 3 and entries[2].bytes == 5000
    rep = engine.clean(picked, entries, c)
    assert not rep.errors, rep.errors
    con = sqlite3.connect(prof / "Network" / "Cookies")
    left = sorted(h for (h,) in con.execute("SELECT host_key FROM cookies"))
    con.close()
    assert left == [".google.com", "accounts.google.com"]
    con = sqlite3.connect(prof / "History")
    assert con.execute("SELECT COUNT(*) FROM visits").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM downloads").fetchone()[0] == 1  # règle non cochée
    con.close()
    assert any((tmp_path / "local" / "SUpCleaner" / "backups" / "chrome").iterdir())


def test_browser_open_blocks_sql(tmp_path):
    _make_chrome(tmp_path)
    rule = next(r for r in browsers.browser_rules() if r.id == "chrome_cookies")
    c = ctx(); c._procs = {"chrome.exe"}
    assert "ouvert" in rule.scan(c).skipped_reason


def test_firefox(tmp_path):
    prof = tmp_path / "roaming" / "Mozilla" / "Firefox" / "Profiles" / "abc.default-release"
    prof.mkdir(parents=True)
    (prof / "prefs.js").write_text("", encoding="utf-8")
    make_files(tmp_path / "local" / "Mozilla" / "Firefox" / "Profiles" / prof.name / "cache2" / "entries", n=2)
    con = sqlite3.connect(prof / "cookies.sqlite")
    con.execute("CREATE TABLE moz_cookies(host TEXT)")
    con.executemany("INSERT INTO moz_cookies VALUES (?)", [(".github.com",), (".pub.com",)])
    con.commit(); con.close()
    rules = {r.id: r for r in browsers.browser_rules() if r.available()}
    c = ctx(cookie_whitelist=["github.com"]); c._procs = set()
    picked = [rules["firefox_cache"], rules["firefox_cookies"]]
    entries = [r.scan(c) for r in picked]
    assert entries[0].bytes == 200 and entries[1].items == 1
    rep = engine.clean(picked, entries, c)
    assert not rep.errors


def test_history(tmp_path):
    from supcleaner.core.models import CleanReport
    h = History(tmp_path / "h.db")
    h.add(CleanReport(simulated=False, bytes_freed=1000, files_deleted=3))
    h.add(CleanReport(simulated=True, bytes_freed=5000))
    assert h.total_freed() == 1000 and len(h.all()) == 2


def test_all_rules_load():
    rules = engine.all_rules(only_available=False)
    ids = [r.id for r in rules]
    assert len(ids) == len(set(ids)), "identifiants de règles en double"
    assert {"win_temp_user", "chrome_cookies", "firefox_history", "discord_cache"} <= set(ids)
