"""(2) Nettoyage des navigateurs et (4) sites dont les cookies sont conservés.

Chromium (Chrome, Edge, Brave, Opera, Vivaldi) et Firefox.
Les données SQLite (cookies, historique...) ne sont modifiées que navigateur fermé,
et chaque base est sauvegardée avant modification dans %LOCALAPPDATA%\\SUpCleaner\\backups.
"""
from __future__ import annotations

import ntpath
import os
import shutil
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from supcleaner.cleaning.base import Context, Rule
from supcleaner.core import fs, registry
from supcleaner.core.models import CleanReport, ScanEntry
from supcleaner.core.paths import data_dir, expand
from supcleaner.core.winfiles import exe_from_command


# ---------------------------------------------------------------------------
# Détection des navigateurs et profils
# ---------------------------------------------------------------------------
@dataclass
class Browser:
    key: str
    name: str
    engine: str             # "chromium" | "firefox"
    root: str               # dossier des profils
    processes: list[str]
    single_profile: bool = False  # Opera : le dossier racine EST le profil
    local_root: str = ""    # Firefox : cache dans LOCALAPPDATA

    def profiles(self) -> list[Path]:
        root = Path(expand(self.root))
        if not root.is_dir():
            return []
        if self.single_profile:
            return [root]
        if self.engine == "firefox":
            return sorted(p for p in root.iterdir() if (p / "prefs.js").exists())
        return sorted(p for p in root.iterdir()
                      if p.is_dir() and (p.name == "Default" or p.name.startswith("Profile ")))

    def local_profile(self, profile: Path) -> Path:
        """Pour Firefox, le cache est dans un dossier miroir sous LOCALAPPDATA."""
        if self.local_root:
            return Path(expand(self.local_root)) / profile.name
        return profile


BROWSERS = [
    Browser("chrome", "Google Chrome", "chromium", r"%LOCALAPPDATA%\Google\Chrome\User Data", ["chrome.exe"]),
    Browser("edge", "Microsoft Edge", "chromium", r"%LOCALAPPDATA%\Microsoft\Edge\User Data", ["msedge.exe"]),
    Browser("brave", "Brave", "chromium", r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\User Data", ["brave.exe"]),
    Browser("vivaldi", "Vivaldi", "chromium", r"%LOCALAPPDATA%\Vivaldi\User Data", ["vivaldi.exe"]),
    Browser("opera", "Opera", "chromium", r"%APPDATA%\Opera Software\Opera Stable", ["opera.exe"],
            single_profile=True, local_root=r"%LOCALAPPDATA%\Opera Software"),
    Browser("operagx", "Opera GX", "chromium", r"%APPDATA%\Opera Software\Opera GX Stable", ["opera.exe"],
            single_profile=True, local_root=r"%LOCALAPPDATA%\Opera Software"),
    Browser("firefox", "Mozilla Firefox", "firefox", r"%APPDATA%\Mozilla\Firefox\Profiles", ["firefox.exe"],
            local_root=r"%LOCALAPPDATA%\Mozilla\Firefox\Profiles"),
]


def installed(b: Browser) -> bool:
    """Le programme est-il encore là ? Ses profils (favoris, mots de passe) restent après une désinstallation.

    Windows note l'emplacement des navigateurs à deux endroits du registre ; ceux du Store ont un alias.
    """
    exe = b.processes[0]
    alias = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WindowsApps", exe)
    if os.path.lexists(alias):
        return True
    clients = r"Software\Clients\StartMenuInternet"
    for hive, view in (("HKLM", 64), ("HKLM", 32), ("HKCU", 64)):
        keys = [rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{exe}"]
        keys += [rf"{clients}\{k}\shell\open\command" for k in registry.REG.subkeys(hive, clients, view)]
        for key in keys:
            path = exe_from_command(str(registry.REG.values(hive, key, view).get("") or ""))
            if ntpath.basename(path).casefold() == exe and os.path.exists(path):
                return True
    return False


# ---------------------------------------------------------------------------
# Sites dont les cookies sont conservés
# ---------------------------------------------------------------------------
COOKIES_WARNING = ("Vous serez déconnecté de tous les sites, sauf ceux choisis dans Paramètres > Sites où rester "
                   "connecté (aucun au départ).")


def normalize_domain(d: str) -> str:
    d = d.strip().lower()
    for prefix in ("https://", "http://"):
        if d.startswith(prefix):
            d = d[len(prefix):]
    return d.split("/")[0].lstrip(".")


def is_whitelisted(host: str, whitelist: list[str]) -> bool:
    h = normalize_domain(host)
    for w in whitelist:
        w = normalize_domain(w)
        if w and (h == w or h.endswith("." + w)):
            return True
    return False


# ---------------------------------------------------------------------------
# Accès SQLite
# ---------------------------------------------------------------------------
def _connect(db: Path) -> sqlite3.Connection:
    # as_uri() code les caractères spéciaux du chemin (« # », « % », « ? »), sinon mal interprétés
    con = sqlite3.connect(db.absolute().as_uri() + "?mode=rw", uri=True, timeout=2)
    con.create_function("pcc_whitelisted", 2, lambda h, wl: int(is_whitelisted(h or "", wl.split("|"))))
    return con


def _table_exists(con: sqlite3.Connection, table: str) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def _backup(db: Path, browser: str) -> None:
    dest_dir = data_dir() / "backups" / browser / datetime.now().strftime("%Y%m%d-%H%M%S")
    dest_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(db, dest_dir / f"{db.parent.name}_{db.name}")
    _prune_backups(data_dir() / "backups" / browser, keep=5)


def _prune_backups(folder: Path, keep: int) -> None:
    runs = sorted((p for p in folder.iterdir() if p.is_dir()), reverse=True)
    for old in runs[keep:]:
        shutil.rmtree(old, ignore_errors=True)


@dataclass
class SqlOp:
    """Opération SQLite : une base, une requête de comptage, des requêtes de suppression."""
    db: str                  # chemin relatif au profil (premier existant parmi « a|b »)
    table: str               # table qui doit exister
    count: str
    deletes: list[str]
    uses_whitelist: bool = False


# ---------------------------------------------------------------------------
# Règles
# ---------------------------------------------------------------------------
class BrowserRule(Rule):
    section = "Navigateurs"

    def __init__(self, browser: Browser, key: str, name: str, *, default: bool = True,
                 warning: str = "", files: list[tuple[str, str]] | None = None,
                 root_files: list[str] | None = None, local: bool = False,
                 sql: list[SqlOp] | None = None):
        self.browser = browser
        self.id = f"{browser.key}_{key}"
        self.name = name
        self.group = browser.name
        self.default = default
        self.warning = warning
        self.processes = browser.processes
        self.files = files or []          # (chemin relatif au profil, motif)
        self.root_files = root_files or []  # chemins relatifs au dossier racine (hors profils)
        self.local = local                # Firefox : fichiers dans le profil local
        self.sql = sql or []
        if key in ("passwords", "cookies", "autofill", "session"):
            self.sensitive = warning or "Données personnelles : vérifiez que c'est voulu."

    def available(self) -> bool:
        return bool(self.browser.profiles())

    # -- analyse --------------------------------------------------------------
    def _file_roots(self) -> list[tuple[Path, str]]:
        out = []
        for prof in self.browser.profiles():
            base = self.browser.local_profile(prof) if self.local else prof
            out += [(base / rel, pat) for rel, pat in self.files]
        root = Path(expand(self.browser.root))
        out += [(root / rel, "*") for rel in self.root_files]
        return out

    def _db_paths(self, op: SqlOp) -> list[Path]:
        res = []
        for prof in self.browser.profiles():
            for cand in op.db.split("|"):
                p = prof / cand
                if p.exists():
                    res.append(p)
                    break
        return res

    def scan(self, ctx: Context) -> ScanEntry:
        entry = self.new_entry()
        proc = self.blocking_process(ctx)
        if proc:  # supprimer à chaud peut abîmer l'index du cache : on demande de fermer
            entry.skipped_reason = f"{self.browser.name} est ouvert ({proc})"
            return entry
        for root, pat in self._file_roots():
            for path, size in fs.iter_files(root, pat):
                entry.add(path, size)
        wl = "|".join(ctx.settings.cookie_whitelist)
        for op in self.sql:
            for db in self._db_paths(op):
                try:
                    con = _connect(db)
                    try:
                        if _table_exists(con, op.table):
                            q = op.count.replace(":wl", "?") if op.uses_whitelist else op.count
                            args = (wl,) if op.uses_whitelist else ()
                            entry.items += con.execute(q, args).fetchone()[0]
                    finally:
                        con.close()
                except sqlite3.Error as e:
                    entry.note = f"Base illisible ({db.name}) : {e}"
        return entry

    # -- nettoyage ------------------------------------------------------------
    def clean(self, entry: ScanEntry, ctx: Context, report: CleanReport) -> None:
        freed = 0
        for path in entry.files:
            try:
                if report.simulated:
                    freed += fs.size_of(path)
                else:
                    freed += fs.delete_file(path, ctx.settings.secure_passes)
                report.files_deleted += 1
            except FileNotFoundError:
                pass
            except OSError as e:
                report.errors.append(f"{path} : {e.strerror or e}")
        if not report.simulated:
            for root, _ in self._file_roots():
                fs.remove_empty_dirs(root)

        if self.sql:
            if report.simulated:
                report.items_deleted += entry.items
            else:
                freed += self._clean_sql(ctx, report)
        report.bytes_freed += freed
        report.per_rule[self.label] = freed

    def _clean_sql(self, ctx: Context, report: CleanReport) -> int:
        freed = 0
        wl = "|".join(ctx.settings.cookie_whitelist)
        for op in self.sql:
            for db in self._db_paths(op):
                try:
                    before = db.stat().st_size
                    _backup(db, self.browser.key)
                    con = _connect(db)
                    try:
                        if not _table_exists(con, op.table):
                            continue
                        n_before = con.total_changes
                        for q in op.deletes:
                            if op.uses_whitelist:
                                con.execute(q.replace(":wl", "?"), (wl,))
                            else:
                                con.execute(q)
                        con.commit()
                        report.items_deleted += con.total_changes - n_before
                        con.execute("VACUUM")
                    finally:
                        con.close()
                    freed += max(0, before - db.stat().st_size)
                except (sqlite3.Error, OSError) as e:
                    report.errors.append(f"{self.browser.name} {db.name} : {e}")
        return freed


def _chromium_rules(b: Browser) -> list[Rule]:
    return [
        BrowserRule(b, "cache", "Cache Internet", local=True, files=[
            ("Cache", "*"), ("Code Cache", "*"), ("GPUCache", "*"),
            ("Service Worker/CacheStorage", "*"), ("Service Worker/ScriptCache", "*"),
            ("DawnGraphiteCache", "*"), ("DawnWebGPUCache", "*"),
        ], root_files=["ShaderCache", "GrShaderCache", "GraphiteDawnCache"]),
        BrowserRule(b, "history", "Historique", default=False, sql=[
            SqlOp("History", "visits", "SELECT COUNT(*) FROM visits",
                  ["DELETE FROM visits", "DELETE FROM urls", "DELETE FROM keyword_search_terms",
                   "DELETE FROM segment_usage", "DELETE FROM segments"]),
        ], files=[("Visited Links", "*"), ("Top Sites", "*")]),
        BrowserRule(b, "downloads", "Historique des téléchargements", default=False, sql=[
            SqlOp("History", "downloads", "SELECT COUNT(*) FROM downloads",
                  ["DELETE FROM downloads_url_chains", "DELETE FROM downloads"]),
        ]),
        BrowserRule(b, "cookies", "Cookies (sauf sites conservés)", default=False,
                    warning=COOKIES_WARNING,
                    sql=[SqlOp("Network/Cookies|Cookies", "cookies",
                               "SELECT COUNT(*) FROM cookies WHERE pcc_whitelisted(host_key, :wl)=0",
                               ["DELETE FROM cookies WHERE pcc_whitelisted(host_key, :wl)=0"],
                               uses_whitelist=True)]),
        BrowserRule(b, "session", "Session (onglets à restaurer)", default=False,
                    files=[("Sessions", "*"), ("Current Session", "*"), ("Current Tabs", "*"),
                           ("Last Session", "*"), ("Last Tabs", "*")]),
        BrowserRule(b, "autofill", "Saisie automatique des formulaires", default=False, sql=[
            SqlOp("Web Data", "autofill", "SELECT COUNT(*) FROM autofill", ["DELETE FROM autofill"]),
        ]),
        BrowserRule(b, "passwords", "Mots de passe enregistrés", default=False,
                    warning="Supprime DÉFINITIVEMENT les mots de passe enregistrés dans ce navigateur "
                            "(une sauvegarde de la base est conservée, mais chiffrée pour votre session).",
                    sql=[SqlOp("Login Data", "logins", "SELECT COUNT(*) FROM logins",
                               ["DELETE FROM logins"])]),
    ]


def _firefox_rules(b: Browser) -> list[Rule]:
    return [
        BrowserRule(b, "cache", "Cache Internet", local=True,
                    files=[("cache2", "*"), ("startupCache", "*"), ("thumbnails", "*")]),
        BrowserRule(b, "history", "Historique", default=False, sql=[
            SqlOp("places.sqlite", "moz_historyvisits", "SELECT COUNT(*) FROM moz_historyvisits",
                  ["DELETE FROM moz_historyvisits", "DELETE FROM moz_inputhistory",
                   # Garde les URL des favoris (foreign_count > 0)
                   "DELETE FROM moz_places WHERE foreign_count = 0"]),
        ]),
        BrowserRule(b, "downloads", "Historique des téléchargements", default=False, sql=[
            SqlOp("places.sqlite", "moz_annos",
                  "SELECT COUNT(*) FROM moz_annos WHERE anno_attribute_id IN "
                  "(SELECT id FROM moz_anno_attributes WHERE name LIKE 'downloads/%')",
                  ["DELETE FROM moz_annos WHERE anno_attribute_id IN "
                   "(SELECT id FROM moz_anno_attributes WHERE name LIKE 'downloads/%')"]),
        ]),
        BrowserRule(b, "cookies", "Cookies (sauf sites conservés)", default=False,
                    warning=COOKIES_WARNING,
                    sql=[SqlOp("cookies.sqlite", "moz_cookies",
                               "SELECT COUNT(*) FROM moz_cookies WHERE pcc_whitelisted(host, :wl)=0",
                               ["DELETE FROM moz_cookies WHERE pcc_whitelisted(host, :wl)=0"],
                               uses_whitelist=True)]),
        BrowserRule(b, "session", "Session (onglets à restaurer)", default=False,
                    files=[("sessionstore.jsonlz4", "*"), ("sessionstore-backups", "*")]),
        BrowserRule(b, "autofill", "Saisie automatique des formulaires", default=False, sql=[
            SqlOp("formhistory.sqlite", "moz_formhistory", "SELECT COUNT(*) FROM moz_formhistory",
                  ["DELETE FROM moz_formhistory"]),
        ]),
        BrowserRule(b, "passwords", "Mots de passe enregistrés", default=False,
                    warning="Supprime DÉFINITIVEMENT les mots de passe enregistrés dans Firefox.",
                    files=[("logins.json", "*"), ("logins-backup.json", "*")]),
    ]


def browser_rules() -> list[Rule]:
    rules: list[Rule] = []
    for b in BROWSERS:
        rules += _chromium_rules(b) if b.engine == "chromium" else _firefox_rules(b)
    return rules


def cookie_domains(limit_browsers: list[str] | None = None) -> dict[str, int]:
    """Domaines présents dans les cookies (pour choisir ceux à conserver)."""
    out: dict[str, int] = {}
    for b in BROWSERS:
        if limit_browsers and b.key not in limit_browsers:
            continue
        db_rel, query = (("Network/Cookies|Cookies", "SELECT host_key, COUNT(*) FROM cookies GROUP BY host_key")
                         if b.engine == "chromium"
                         else ("cookies.sqlite", "SELECT host, COUNT(*) FROM moz_cookies GROUP BY host"))
        for prof in b.profiles():
            for cand in db_rel.split("|"):
                db = prof / cand
                if not db.exists():
                    continue
                # Copie temporaire : lisible même navigateur ouvert, toujours effacée ensuite
                tmp = data_dir() / "_cookies_tmp.sqlite"
                try:
                    shutil.copy2(db, tmp)
                    con = sqlite3.connect(tmp)
                    try:
                        for host, n in con.execute(query):
                            d = normalize_domain(host)
                            out[d] = out.get(d, 0) + n
                    finally:
                        con.close()
                except (sqlite3.Error, OSError):
                    pass
                finally:
                    tmp.unlink(missing_ok=True)
                break
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))
