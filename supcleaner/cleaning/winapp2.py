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
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from supcleaner.cleaning.base import Context, Rule
from supcleaner.core import fs
from supcleaner.core.models import CleanReport, ScanEntry
from supcleaner.core.paths import data_dir, expand

URL = "https://raw.githubusercontent.com/MoscaDotTo/Winapp2/master/Non-CCleaner/Winapp2.ini"
SECTION = "Winapp2 (communauté)"
LANGSEC = {"3021": "Applications", "3022": "Internet", "3023": "Multimédia",
           "3024": "Utilitaires", "3025": "Windows"}


def local_path() -> Path:
    return data_dir() / "winapp2.ini"


def download(timeout: float = 60) -> tuple[str, int]:
    """Télécharge la dernière version ; renvoie (version, nombre d'entrées)."""
    if not URL.startswith("https://"):
        raise ValueError("Adresse de téléchargement non sécurisée")
    req = urllib.request.Request(URL, headers={"User-Agent": "SUpCleaner"})
    # Sécurité (B310) : https vérifié ci-dessus
    with urllib.request.urlopen(req, timeout=timeout) as r:  # nosec B310
        data = r.read()
    text = data.decode("utf-8-sig", errors="replace")
    entries = parse(text)
    if len(entries) < 100:  # garde-fou : fichier tronqué ou page d'erreur
        raise ValueError(f"Fichier winapp2.ini invalide ({len(entries)} entrées)")
    tmp = local_path().with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, local_path())
    return version(text), len(entries)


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
        if "%" in p:  # variable inconnue : on ignore plutôt que de deviner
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


def _protected_roots() -> set[str]:
    """Dossiers qu'une règle ne doit jamais vider récursivement en entier."""
    env = os.environ
    home = env.get("USERPROFILE", str(Path.home()))
    cands = [env.get("SystemDrive", "C:") + "\\", home, env.get("WINDIR", r"C:\Windows"),
             env.get("ProgramFiles", ""), env.get("ProgramFiles(x86)", ""), env.get("ProgramData", ""),
             env.get("APPDATA", ""), env.get("LOCALAPPDATA", ""),
             os.path.join(home, "Documents"), os.path.join(home, "Desktop"),
             os.path.join(home, "Pictures"), os.path.join(home, "Downloads")]
    return {os.path.normcase(os.path.normpath(c)) for c in cands if c}


def too_broad(root: Path, protected: set[str]) -> bool:
    """Dossier protégé, ou dossier qui en contient un (ex. C:\\Users) : jamais vidé en entier."""
    r = os.path.normcase(os.path.normpath(str(root))).rstrip("\\/")
    return any(p.rstrip("\\/") == r or p.startswith(r + os.sep) for p in protected)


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
    (r"cookie", "Supprime TOUS les cookies du logiciel : la liste blanche ne s'applique qu'aux règles "
                "intégrées. Vous serez déconnecté des sites."),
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
        self.sensitive = sensitivity(e.name)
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
        protected = _protected_roots()
        seen: set[Path] = set()
        for path, pats, opt in self.e.filekeys:
            recursive = opt in ("RECURSE", "REMOVESELF")
            for root in _globs(path):
                if recursive and too_broad(root, protected):
                    entry.note = "Une cible trop large a été ignorée par sécurité"
                    continue
                for f, size in fs.iter_files(root, pats, recursive):
                    if ctx.cancel.is_set():
                        return entry
                    if f in seen or (excl and self._excluded(f, excl)):
                        continue
                    seen.add(f)
                    entry.add(f, size)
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
            protected = _protected_roots()
            for key_path, pats, opt in self.e.filekeys:
                if opt not in ("RECURSE", "REMOVESELF") or not fs.matches_all(pats):
                    continue
                for root in _globs(key_path):
                    if too_broad(root, protected):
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
