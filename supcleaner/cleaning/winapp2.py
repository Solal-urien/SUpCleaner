"""Import des règles communautaires winapp2.ini.

Source : https://github.com/MoscaDotTo/Winapp2 (projet Winapp2, licence CC BY-SA 4.0).
On utilise la variante « Non-CCleaner », qui contient aussi les entrées que CCleaner
gère en interne (nous n'avons pas ses règles intégrées).

Pris en charge : Detect / DetectFile (détection), FileKey (chemin|motifs|RECURSE ou
REMOVESELF), ExcludeKey (FILE| et PATH|), Warning. Les RegKey (registre) sont ignorées
volontairement : elles ne libèrent presque rien et peuvent effacer des réglages. Leur nombre figure en remarque.
"""
from __future__ import annotations

import fnmatch
import glob
import os
import re
import sys
import time
import urllib.request
from dataclasses import dataclass, field
from http.client import HTTPException
from pathlib import Path

from supcleaner.cleaning import guard
from supcleaner.cleaning.base import Context, Rule
from supcleaner.core import fs
from supcleaner.core.log import log
from supcleaner.core.models import CleanReport, ScanEntry
from supcleaner.core.paths import data_dir, expand

HOST = "https://raw.githubusercontent.com/"
URL = HOST + "MoscaDotTo/Winapp2/master/Non-CCleaner/Winapp2.ini"
MAX_BYTES = 20_000_000         # le vrai fichier fait environ 2 Mo
MIN_ENTRIES = 1000             # le vrai fichier en contient environ 4000
EVERY_S = 7 * 24 * 3600        # une mise à jour automatique par semaine au plus
SECTION = "Winapp2 (communauté)"
LANGSEC = {"3021": "Applications", "3022": "Internet", "3023": "Multimédia",
           "3024": "Utilitaires", "3025": "Windows"}


def local_path() -> Path:
    return data_dir() / "winapp2.ini"


def download(timeout: float = 60) -> tuple[str, int]:
    """Télécharge la dernière version, la contrôle et l'installe ; renvoie (version, nombre d'entrées)."""
    if not URL.startswith("https://"):
        raise ValueError("Adresse de téléchargement non sécurisée")
    req = urllib.request.Request(URL, headers={"User-Agent": "SUpCleaner"})
    # Sécurité (B310) : https vérifié ci-dessus, et de nouveau après une éventuelle redirection
    with urllib.request.urlopen(req, timeout=timeout) as r:  # nosec B310
        if not r.geturl().startswith(HOST):
            raise ValueError("Téléchargement redirigé vers une autre adresse")
        data = r.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("Fichier winapp2.ini anormalement gros")
    text = data.decode("utf-8-sig", errors="replace").replace("\r\n", "\n")
    entries = check(text, installed_text())
    tmp = local_path().with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, local_path())
    return version(text), len(entries)


def check(text: str, installed: str = "") -> list[W2Entry]:
    """Contrôle un fichier reçu avant qu'il remplace l'ancien. Refusé en bloc : ValueError.

    Le projet Winapp2 ne signe pas son fichier : on peut vérifier qu'il est cohérent, pas qui l'a écrit. Ce qu'une
    règle peut supprimer est limité ensuite, à chaque analyse et quel que soit le fichier (voir guard.py).
    """
    number = version(text)
    if not re.fullmatch(r"\d{6}", number):
        raise ValueError("Fichier winapp2.ini invalide (numéro de version absent)")
    entries = parse(text)
    if len(entries) < MIN_ENTRIES:  # fichier tronqué ou page d'erreur
        raise ValueError(f"Fichier winapp2.ini invalide ({len(entries)} entrées)")
    if installed:
        before, old = len(parse(installed)), version(installed)
        if len(entries) < before / 2:
            raise ValueError(f"Fichier winapp2.ini suspect : {len(entries)} entrées au lieu de {before}")
        if re.fullmatch(r"\d{6}", old) and number < old:
            raise ValueError(f"Fichier winapp2.ini plus ancien ({number}) que celui installé ({old})")
    for e in entries:
        for path in (*(k[0] for k in e.filekeys), *e.detect_files):
            if guard.outside(path) in ("adresse réseau", "chemin qui remonte (..)"):
                raise ValueError(f"Fichier winapp2.ini dangereux : chemin interdit dans « {e.name} »")
    return entries


def installed_text() -> str:
    try:
        return local_path().read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def due() -> bool:
    """Mise à jour automatique : jamais téléchargé, ou téléchargé il y a une semaine ou plus."""
    try:
        age = time.time() - local_path().stat().st_mtime
    except OSError:
        return True
    return not 0 <= age < EVERY_S


def update() -> bool:
    """Au démarrage : télécharge si besoin. True si les règles ont changé. Un échec garde les règles en place."""
    if not due():
        return False
    before = installed_text()
    try:
        download()
    except (OSError, ValueError, HTTPException) as e:
        log.info("Règles winapp2 non mises à jour : %s", e if isinstance(e, ValueError) else type(e).__name__)
        return False
    return installed_text() != before


def version(text: str | None = None) -> str:
    if text is None:
        if not local_path().exists():
            return ""
        text = local_path().read_text(encoding="utf-8", errors="replace")[:500]
    m = re.search(r"^;\s*Version:\s*(\S+)", text, re.M)
    return m.group(1) if m else "?"


# ---------------------------------------------------------------------------
# Analyse du fichier
# ---------------------------------------------------------------------------
@dataclass
class W2Entry:
    name: str
    section: str = ""
    detects: list[str] = field(default_factory=list)       # clés de registre
    detect_files: list[str] = field(default_factory=list)
    filekeys: list[tuple[str, list[str], str]] = field(default_factory=list)  # chemin, motifs, option
    excludes: list[tuple[str, str, list[str]]] = field(default_factory=list)  # FILE/PATH, dossier, motifs
    regkeys: int = 0
    warning: str = ""


def parse(text: str) -> list[W2Entry]:
    entries: list[W2Entry] = []
    cur: W2Entry | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            cur = W2Entry(name=line[1:-1].removesuffix(" *").strip())
            entries.append(cur)
            continue
        if cur is None or "=" not in line:
            continue
        key, val = line.split("=", 1)
        k = re.sub(r"\d+$", "", key).lower()
        if k == "langsecref" and not cur.section:
            cur.section = LANGSEC.get(val, "Divers")
        elif k == "section":
            cur.section = val
        elif k == "detect":
            cur.detects.append(val)
        elif k == "detectfile":
            cur.detect_files.append(val)
        elif k == "filekey":
            parts = val.split("|")
            path = parts[0]
            pats = [p for p in (parts[1] if len(parts) > 1 else "*").split(";") if p] or ["*"]
            opt = parts[2].upper() if len(parts) > 2 else ""
            cur.filekeys.append((path, pats, opt))
        elif k == "excludekey":
            parts = val.split("|")
            if len(parts) >= 2 and parts[0].upper() in ("FILE", "PATH"):
                pats = (parts[2] if len(parts) > 2 else "*").split(";")
                cur.excludes.append((parts[0].upper(), parts[1].rstrip("\\/"), pats))
        elif k == "regkey":
            cur.regkeys += 1
        elif k == "warning":
            cur.warning = val
    for e in entries:
        e.section = e.section or "Divers"
    return entries


# ---------------------------------------------------------------------------
# Variables d'environnement propres à winapp2
# ---------------------------------------------------------------------------
def _special_vars() -> dict[str, list[str]]:
    env = os.environ
    home = env.get("USERPROFILE", str(Path.home()))
    pf = [env.get("ProgramFiles", r"C:\Program Files"), env.get("ProgramFiles(x86)", r"C:\Program Files (x86)")]
    cpf = [env.get("CommonProgramFiles", r"C:\Program Files\Common Files"),
           env.get("CommonProgramFiles(x86)", r"C:\Program Files (x86)\Common Files")]
    return {
        "%programfiles%": list(dict.fromkeys(pf)),
        "%commonprogramfiles%": list(dict.fromkeys(cpf)),
        "%locallowappdata%": [os.path.join(home, "AppData", "LocalLow")],
        "%documents%": [os.path.join(home, "Documents")],
        "%commonappdata%": [env.get("ProgramData", r"C:\ProgramData")],
    }


def expand_all(path: str) -> list[str]:
    """Un chemin winapp2 peut donner plusieurs chemins (Program Files 32 et 64 bits)."""
    variants = [path]
    for var, values in _special_vars().items():
        nxt = []
        for v in variants:
            idx = v.lower().find(var)
            if idx < 0:
                nxt.append(v)
            else:
                nxt += [v[:idx] + val + v[idx + len(var):] for val in values]
        variants = nxt
    return [expand(v) for v in variants]


def _globs(path: str) -> list[Path]:
    out = []
    for p in expand_all(path):
        if "%" in p or guard.outside(p):  # variable inconnue, réseau, autre disque : on ignore plutôt que de deviner
            continue
        if any(c in p for c in "*?["):
            out += [Path(x) for x in glob.glob(p)]
        else:
            out.append(Path(p))
    return out


def _reg_exists(spec: str) -> bool:
    if sys.platform != "win32":
        return False
    import winreg
    hive_name, _, sub = spec.partition("\\")
    hive = {"HKCU": winreg.HKEY_CURRENT_USER, "HKLM": winreg.HKEY_LOCAL_MACHINE,
            "HKCR": winreg.HKEY_CLASSES_ROOT, "HKU": winreg.HKEY_USERS}.get(hive_name.upper())
    if hive is None:
        return False
    for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            winreg.CloseKey(winreg.OpenKey(hive, sub, 0, winreg.KEY_READ | view))
            return True
        except OSError:
            continue
    return False


# ---------------------------------------------------------------------------
# Sécurité : processus à fermer, règles sensibles, doublons
# ---------------------------------------------------------------------------
# Logiciel (mot entier dans le groupe ou le nom de la règle) -> processus qui doivent être fermés.
PROCESS_KEYWORDS = [
    (r"\bchrome\b", ["chrome.exe"]), (r"\bedge\b", ["msedge.exe"]), (r"\bopera\b", ["opera.exe"]),
    (r"\bfirefox\b", ["firefox.exe"]), (r"\bbrave\b", ["brave.exe"]), (r"\bvivaldi\b", ["vivaldi.exe"]),
    (r"\bthunderbird\b", ["thunderbird.exe"]), (r"\bsteam\b", ["steam.exe", "steamwebhelper.exe"]),
    (r"\bdiscord\b", ["Discord.exe"]), (r"\b(vs code|visual studio code)\b", ["Code.exe"]),
    (r"\bspotify\b", ["Spotify.exe"]), (r"\bzoom\b", ["Zoom.exe"]), (r"\bteams\b", ["ms-teams.exe", "Teams.exe"]),
    (r"\boutlook\b", ["olk.exe", "OUTLOOK.EXE"]), (r"\bslack\b", ["slack.exe"]),
    (r"\bclipchamp\b", ["Clipchamp.exe"]), (r"\bonedrive\b", ["OneDrive.exe"]),
    (r"\bmicrosoft office\b", ["WINWORD.EXE", "EXCEL.EXE", "POWERPNT.EXE", "OUTLOOK.EXE"]),
    (r"\bwindows notepad\b", ["Notepad.exe"]),
    (r"\bclipchamp\b", ["Clipchamp.exe"]),
    (r"\bwhatsapp\b", ["WhatsApp.exe", "WhatsApp.Root.exe"]),
]

# Mots-clés -> avertissement. Ces règles demandent une confirmation avant un nettoyage réel.
SENSITIVE = [
    (r"password|credential", "Supprime des identifiants ou mots de passe enregistrés."),
    (r"cookie", "Supprime TOUS les cookies du logiciel : les sites à conserver (Paramètres) ne sont respectés que "
                "par les règles intégrées. Vous serez déconnecté des sites."),
    (r"autofill|sync data|session|history|bookmark",
     "Données personnelles (historique, session, favoris ou formulaires) : vérifiez que c'est voulu."),
    (r"event log|windows logs",
     "Efface des journaux de diagnostic de Windows (utiles en cas de panne et pour le bilan de santé)."),
    (r"\.net framework", "Contient le cache d'installation de .NET, utile pour réparer .NET."),
    (r"windows update", "À faire seulement après le redémarrage qui termine une mise à jour Windows."),
    (r"windows notepad", "Supprime les onglets du Bloc-notes, y compris les notes jamais enregistrées."),
    (r"clipchamp", "Vide un espace où l'éditeur vidéo peut garder des projets ou des médias."),
    (r"ableton live", "Supprime aussi les données de récupération après un plantage de Live : enregistrez vos projets."),
    (r"windows clock", "Supprime les alarmes et les minuteurs de l'application Horloge."),
    (r"web storage", "Supprime les données gardées par les sites : déconnexions, brouillons et réglages perdus."),
    (r"unsaved|autorecover|recovery", "Supprime les copies de récupération de documents non enregistrés."),
]

# Entrées en double avec une règle intégrée plus sûre.
DUPLICATES = {"windows recycle bin"}


def processes_for(text: str) -> list[str]:
    t = text.lower()
    out: list[str] = []
    for pattern, procs in PROCESS_KEYWORDS:
        if re.search(pattern, t):
            out += [p for p in procs if p not in out]
    return out


# Fichiers personnels des navigateurs : signalés même si le nom de la règle n'en dit rien
SENSITIVE_FILES = [
    (r"login data|logins(-backup)?\.json|key[34]\.db|signons", "Supprime des mots de passe enregistrés."),
    (r"^bookmarks|places\.sqlite", "Supprime des favoris ou un historique."),
]


def file_sensitivity(patterns: list[str]) -> str:
    for pattern, msg in SENSITIVE_FILES:
        if any(re.search(pattern, p, re.I) for p in patterns):
            return msg
    return ""


def sensitivity(name: str) -> str:
    n = name.lower()
    for pattern, msg in SENSITIVE:
        if re.search(pattern, n):
            return msg
    return ""


# ---------------------------------------------------------------------------
# Règle
# ---------------------------------------------------------------------------
_ADMIN_VARS = ("%windir%", "%programfiles%", "%commonprogramfiles%", "%systemdrive%")


class Winapp2Rule(Rule):
    section = SECTION
    default = False
    origin = "winapp2"

    def __init__(self, e: W2Entry, rule_id: str):
        self.e = e
        self.id = rule_id
        self.name = e.name
        self.group = e.section
        self.sensitive = sensitivity(e.name) or file_sensitivity([p for fk in e.filekeys for p in fk[1]])
        self.warning = " ".join(x for x in (self.sensitive, e.warning) if x)
        self.processes = processes_for(f"{e.section} {e.name}")
        self.admin = any(fk[0].lower().startswith(_ADMIN_VARS) for fk in e.filekeys)
        self._available: bool | None = None

    def available(self) -> bool:
        if self._available is None:
            self._available = self._detect() and any(r.exists() for fk in self.e.filekeys
                                                     for r in _globs(fk[0]))
        return self._available

    def _detect(self) -> bool:
        if not self.e.detects and not self.e.detect_files:
            return True
        if any(_reg_exists(d) for d in self.e.detects):
            return True
        return any(p.exists() for d in self.e.detect_files for p in _globs(d))

    def _excluded(self, path: Path, excl: list[tuple[str, list[str], list[str]]]) -> bool:
        d = os.path.normcase(str(path.parent))
        name = path.name.lower()
        for kind, dirs, pats in excl:
            for dg in dirs:
                in_dir = fnmatch.fnmatch(d, dg) or (kind == "PATH" and fnmatch.fnmatch(d, dg + os.sep + "*"))
                # « *.* » veut dire « tous les fichiers », y compris sans extension (comme sous Windows)
                if in_dir and (fs.matches_all(pats) or any(fnmatch.fnmatch(name, p.lower()) for p in pats)):
                    return True
        return False

    def scan(self, ctx: Context) -> ScanEntry:
        entry = self.new_entry()
        if self.admin and not ctx.is_admin:
            entry.skipped_reason = "Droits administrateur requis"
            return entry
        proc = self.blocking_process(ctx)
        if proc:
            entry.skipped_reason = f"{proc} est en cours d'exécution"
            return entry
        excl = [(k, [os.path.normcase(x) for x in expand_all(d)], pats) for k, d, pats in self.e.excludes]
        keep = guard.current()
        kept = 0
        seen: set[Path] = set()
        for path, pats, opt in self.e.filekeys:
            recursive = opt in ("RECURSE", "REMOVESELF")
            wide = guard.generic(pats)
            for root in _globs(path):
                if reason := keep.refusal(root, recursive or guard.takes_all(pats)):
                    entry.note = f"Une cible a été ignorée par sécurité ({reason})"
                    continue
                # Un lien vers un autre dossier est jugé là où il mène
                real = os.path.realpath(root)
                for f, size in fs.iter_files(root, pats, recursive):
                    if ctx.cancel.is_set():
                        return entry
                    if f in seen or (excl and self._excluded(f, excl)):
                        continue
                    if keep.protected(real + str(f)[len(str(root)):], wide):
                        kept += 1
                        continue
                    seen.add(f)
                    entry.add(f, size)
        if kept and not entry.note:
            entry.note = f"{kept} fichier(s) protégé(s) gardé(s) par sécurité"
        if self.e.regkeys and not entry.note:
            entry.note = f"{self.e.regkeys} clé(s) de registre ignorée(s) volontairement"
        return entry

    def clean(self, entry: ScanEntry, ctx: Context, report: CleanReport) -> None:
        freed = 0
        for path in entry.files:
            if ctx.cancel.is_set():
                break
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
            keep = guard.current()
            for key_path, pats, opt in self.e.filekeys:
                if opt not in ("RECURSE", "REMOVESELF") or not fs.matches_all(pats):
                    continue
                for root in _globs(key_path):
                    if keep.refusal(root, True):
                        continue
                    fs.remove_empty_dirs(root)
                    if opt == "REMOVESELF":
                        try:
                            root.rmdir()
                        except OSError:
                            pass
        report.bytes_freed += freed
        report.per_rule[self.label] = freed


def load_rules() -> list[Rule]:
    p = local_path()
    if not p.exists():
        return []
    entries = parse(p.read_text(encoding="utf-8", errors="replace"))
    rules: list[Rule] = []
    used: set[str] = set()
    for e in entries:
        if not e.filekeys or e.name.lower() in DUPLICATES:
            continue
        base = "w2_" + re.sub(r"[^a-z0-9]+", "_", e.name.lower()).strip("_")
        rid, n = base, 2
        while rid in used:
            rid, n = f"{base}_{n}", n + 1
        used.add(rid)
        rules.append(Winapp2Rule(e, rid))
    return rules
