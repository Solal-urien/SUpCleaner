"""(10) Inventaire des extensions de navigateurs, avec une estimation du niveau d'accès.

Lecture seule : Chrome et Edge protègent leurs préférences par une signature
(une modification extérieure est annulée et signalée), et Firefox régénère ses fichiers.
La gestion (désactiver, supprimer) se fait donc dans le navigateur, que l'appli ouvre
directement sur la bonne page.
"""
from __future__ import annotations

import json
# Sécurité (B404) : lancement du navigateur choisi
import subprocess  # nosec B404
import sys
from dataclasses import dataclass, field
from pathlib import Path

from supcleaner.cleaning.browsers import BROWSERS, Browser, installed

BROAD_HOSTS = {"<all_urls>", "*://*/*", "http://*/*", "https://*/*", "*://*/"}
SENSITIVE = {
    "cookies": "cookies", "history": "historique", "webRequest": "trafic web",
    "webRequestBlocking": "trafic web", "tabs": "onglets", "debugger": "débogueur",
    "nativeMessaging": "programmes du PC", "proxy": "proxy", "management": "autres extensions",
    "clipboardRead": "presse-papiers", "downloads": "téléchargements", "privacy": "confidentialité",
    "desktopCapture": "capture d'écran", "webNavigation": "navigation", "scripting": "injection de scripts",
}
CRITICAL = {"debugger", "nativeMessaging", "proxy"}

MANAGE_URL = {"chrome": "chrome://extensions/?id={id}", "edge": "edge://extensions/?id={id}",
              "brave": "brave://extensions/?id={id}", "vivaldi": "vivaldi://extensions/?id={id}",
              "opera": "opera://extensions/?id={id}", "operagx": "opera://extensions/?id={id}",
              "firefox": "about:addons"}
STORE_URL = {"chrome": "https://chromewebstore.google.com/detail/{id}",
             "brave": "https://chromewebstore.google.com/detail/{id}",
             "vivaldi": "https://chromewebstore.google.com/detail/{id}",
             "edge": "https://microsoftedge.microsoft.com/addons/detail/{id}"}
EXE = {"chrome": "chrome.exe", "edge": "msedge.exe", "brave": "brave.exe", "vivaldi": "vivaldi.exe",
       "opera": "opera.exe", "operagx": "opera.exe", "firefox": "firefox.exe"}


@dataclass
class Extension:
    browser: str          # clé du navigateur
    browser_name: str
    profile: str
    id: str
    name: str
    version: str
    enabled: bool
    from_store: bool
    unpacked: bool = False
    permissions: list[str] = field(default_factory=list)
    hosts: list[str] = field(default_factory=list)
    risk: str = "faible"
    risk_reasons: list[str] = field(default_factory=list)


def assess(perms: list[str], hosts: list[str]) -> tuple[str, list[str]]:
    """Niveau d'accès estimé à partir des permissions déclarées (heuristique)."""
    broad = any(h in BROAD_HOSTS for h in hosts)
    sens = [p for p in perms if p in SENSITIVE]
    reasons = []
    if broad:
        reasons.append("tous les sites")
    reasons += sorted({SENSITIVE[p] for p in sens})
    if any(p in CRITICAL for p in sens) or (broad and sens):
        level = "élevé"
    elif broad or sens:
        level = "moyen"
    else:
        level = "faible"
    return level, reasons


# ---------------------------------------------------------------------------
# Chromium
# ---------------------------------------------------------------------------
def _read_json(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def _localize(name: str, ext_dir: Path, manifest: dict) -> str:
    if not name.startswith("__MSG_"):
        return name
    key = name[6:-2].lower()
    for loc in (manifest.get("default_locale"), "fr", "en", "en_US"):
        if not loc:
            continue
        msgs = _read_json(ext_dir / "_locales" / loc / "messages.json")
        for k, v in msgs.items():
            if k.lower() == key and isinstance(v, dict) and v.get("message"):
                return v["message"]
    return name


def _chromium_manifest(profile: Path, ext_id: str, info: dict) -> tuple[dict, Path]:
    m = info.get("manifest")
    rel = info.get("path") or ""
    ext_dir = profile / "Extensions" / rel if rel and not Path(rel).is_absolute() else Path(rel)
    if not m:
        cand = ext_dir / "manifest.json"
        if not cand.exists():
            versions = sorted((profile / "Extensions" / ext_id).glob("*/manifest.json"))
            cand = versions[-1] if versions else cand
            ext_dir = cand.parent
        m = _read_json(cand)
    return m or {}, ext_dir


def _chromium_enabled(info: dict) -> bool:
    dr = info.get("disable_reasons")
    if dr:  # entier (masque) ou liste selon la version
        return False
    if "state" in info:
        return info["state"] == 1
    return True


def chromium_extensions(b: Browser, profile: Path) -> list[Extension]:
    settings: dict = {}
    for f in ("Preferences", "Secure Preferences"):
        settings.update(_read_json(profile / f).get("extensions", {}).get("settings", {}))
    out = []
    for ext_id, info in settings.items():
        if not isinstance(info, dict):
            continue
        loc = info.get("location")
        if loc in (5, 10) or info.get("was_installed_by_default") or info.get("was_installed_by_oem"):
            continue  # composants intégrés au navigateur
        manifest, ext_dir = _chromium_manifest(profile, ext_id, info)
        if not manifest or manifest.get("theme"):
            continue
        name = _localize(manifest.get("name", ext_id), ext_dir, manifest)
        perms = [p for p in manifest.get("permissions", []) if isinstance(p, str)]
        hosts = [p for p in perms if "/" in p or p == "<all_urls>"]
        hosts += [h for h in manifest.get("host_permissions", []) if isinstance(h, str)]
        for cs in manifest.get("content_scripts", []) or []:
            hosts += [h for h in cs.get("matches", []) if isinstance(h, str)]
        perms = [p for p in perms if p not in hosts]
        update = manifest.get("update_url", "")
        from_store = bool(info.get("from_webstore")) or "clients2.google.com" in update or \
            "edge.microsoft.com" in update
        level, reasons = assess(perms, hosts)
        out.append(Extension(b.key, b.name, profile.name, ext_id, name, manifest.get("version", ""),
                             _chromium_enabled(info), from_store, unpacked=loc == 4,
                             permissions=sorted(set(perms)), hosts=sorted(set(hosts)),
                             risk=level, risk_reasons=reasons))
    return out


# ---------------------------------------------------------------------------
# Firefox
# ---------------------------------------------------------------------------
# Emplacements réservés à Mozilla : modules livrés avec Firefox ou mis à jour par lui, absents de sa page
# « Extensions ». Les dossiers communs à tout le PC (app-global, app-system-local...) restent affichés :
# un autre logiciel peut y déposer une extension.
FIREFOX_INTERNAL = {"app-system-defaults", "app-builtin", "app-builtin-addons", "app-system-addons",
                    "app-system-profile"}


def firefox_extensions(b: Browser, profile: Path) -> list[Extension]:
    data = _read_json(profile / "extensions.json")
    out = []
    for a in data.get("addons", []):
        if a.get("type") != "extension" or a.get("location") in FIREFOX_INTERNAL:
            continue
        up = a.get("userPermissions") or {}
        perms = [p for p in up.get("permissions", []) if isinstance(p, str)]
        hosts = [h for h in up.get("origins", []) if isinstance(h, str)]
        level, reasons = assess(perms, hosts)
        name = (a.get("defaultLocale") or {}).get("name") or a.get("id", "?")
        out.append(Extension(b.key, b.name, profile.name, a.get("id", ""), name, a.get("version", ""),
                             bool(a.get("active")) and not a.get("userDisabled"),
                             from_store=(a.get("signedState") or 0) >= 2,
                             unpacked=a.get("location") == "app-temporary",
                             permissions=sorted(set(perms)), hosts=sorted(set(hosts)),
                             risk=level, risk_reasons=reasons))
    return out


def collect() -> list[Extension]:
    out = []
    for b in BROWSERS:
        for prof in b.profiles():
            try:
                out += firefox_extensions(b, prof) if b.engine == "firefox" else chromium_extensions(b, prof)
            except Exception:  # un profil illisible ne bloque pas les autres, mais on le note
                from supcleaner.core.log import log
                log.warning(f"Extensions illisibles : {b.name}, profil {prof.name}", exc_info=True)
    gone = {b.key for b in BROWSERS if any(e.browser == b.key for e in out) and not installed(b)}
    for e in out:
        if e.browser in gone:            # données laissées par un navigateur retiré : l'extension ne tourne plus
            e.browser_name += " (désinstallé)"
    out.sort(key=lambda e: (e.browser_name, e.profile, e.name.lower()))
    return out


# ---------------------------------------------------------------------------
# Ouverture dans le navigateur
# ---------------------------------------------------------------------------
def _browser_exe(key: str) -> str:
    exe = EXE[key]
    if sys.platform == "win32":
        from supcleaner.core import registry
        # HKLM d'abord : une entrée HKCU peut être écrite par n'importe quel programme sans droits
        for hive in ("HKLM", "HKCU"):
            p = registry.REG.values(hive, rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{exe}").get("")
            if p:
                return p
    return exe


def open_manage_page(ext: Extension) -> None:
    url = MANAGE_URL[ext.browser].format(id=ext.id)
    args = [_browser_exe(ext.browser)]
    if ext.browser != "firefox" and ext.browser not in ("opera", "operagx"):
        args.append(f"--profile-directory={ext.profile}")
    # Sécurité (B603) : exécutable du navigateur (App Paths), URL interne fixe
    subprocess.Popen(args + [url])  # nosec B603


def store_url(ext: Extension) -> str:
    tpl = STORE_URL.get(ext.browser)
    return tpl.format(id=ext.id) if tpl and ext.from_store else ""
