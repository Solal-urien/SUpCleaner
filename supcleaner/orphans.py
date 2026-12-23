"""Recherche de tous les restes de logiciels, sans avoir à connaître leur nom.

Un dossier est un reste possible s'il se trouve dans un emplacement d'installation (Program
Files, ProgramData, AppData) et qu'aucun programme installé ne le revendique : ni par son
dossier d'installation, ni par son nom, ni par son éditeur. Un dossier utilisé par un
processus en cours, un service, une entrée de démarrage ou le PATH (la liste des dossiers où
Windows cherche les commandes) n'est jamais proposé. Les raccourcis du menu Démarrer et du
Bureau qui pointent vers un fichier disparu sont aussi signalés.
"""
from __future__ import annotations

import ntpath
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from supcleaner.core import fsinfo
from supcleaner.core.log import log
from supcleaner.uninstaller import GENERIC, Program, _bases, _shortcut_dirs, compact, name_keys, norm

# Dossiers de Windows ou d'usage général qu'on ne propose jamais.
NEVER = {
    "microsoft", "windows", "common files", "internet explorer", "modifiablewindowsapps", "windowsapps",
    "packages", "temp", "tmp", "programs", "package cache", "microsoft.net", "dotnet", "reference assemblies",
    "msbuild", "uninstall information", "installshield installation information", "connecteddevicesplatform",
    "comms", "d3dscache", "crashdumps", "history", "virtualstore", "publishers", "placeholdertilelogofolder",
    "peerdistrepub", "usoshared", "usoprivate", "ssh", "regid.1991-06.com.microsoft", "desktop.ini",
    "windows defender", "windows defender advanced threat protection", "windows mail", "windows media player",
    "windows nt", "windows photo viewer", "windows portable devices", "windows security", "windows sidebar",
    "windowspowershell", "application data", "start menu", "templates", "soft", "default", "public",
    "pip", "pypa", "npm-cache", "nuget", "fontconfig", "squirreltemp", "identities", "crypto", "vault",
    "package", "llvm", "git", "assembly", "installer", "logs", "mozilla", "google", "apple", "oracle", "java",
    # composants partagés par plusieurs logiciels, ou noms trop génériques pour désigner un programme
    # (soliddocuments : conversion PDF intégrée à d'autres logiciels, recréée dès qu'ils s'en servent)
    "soliddocuments", "cef", "toastnotificationmanagercompat", "copilot", "backup", "backups", "cache", "data", "config", "settings",
}
# Fabricants de matériel : leurs dossiers servent aux pilotes, même sans programme listé.
OEM = ("hp", "hewlett", "intel", "nvidia", "amd", "ati ", "realtek", "synaptics", "elan", "conexant", "dolby",
       "waves", "lenovo", "dell", "asus", "acer", "qualcomm", "broadcom", "mediatek", "killer", "rivet",
       "microsoft", "msi", "samsung", "western digital", "wd ", "sandisk", "logitech", "razer", "oem", "driver",
       # effets audio fournis avec le pilote son (HP : Sound Research ; aussi DTS, Nahimic, MaxxAudio)
       "soundresearch", "sound research", "dts", "nahimic", "maxxaudio")
EXEC = (".exe", ".dll", ".sys", ".msi")
HIDDEN, SYSTEM = 0x2, 0x4      # attributs de fichier Windows


def special(entry: os.DirEntry) -> bool:
    """Jonction, lien, ou dossier caché + système : jamais un reste.

    Sous Windows en français, « Menu Démarrer » (ProgramData) et « Fichiers communs » (Program Files)
    sont des jonctions : des redirections de compatibilité vers « Start Menu » et « Common Files ».
    """
    if fsinfo.is_link(entry):
        return True
    try:
        a = fsinfo.attrs(entry.stat(follow_symlinks=False))
    except OSError:
        return True
    return a & (HIDDEN | SYSTEM) == (HIDDEN | SYSTEM)


@dataclass
class Orphan:
    path: str
    kind: str                 # "Dossier" ou "Raccourci cassé"
    base: str                 # emplacement lisible (Program Files, AppData...)
    size: int = 0
    files: int = 0
    has_exe: bool = False
    modified: float = 0.0     # dernière modification de son contenu
    confidence: str = ""      # « élevée », « moyenne », « faible »
    reason: str = ""

    @property
    def name(self) -> str:
        return ntpath.basename(self.path.rstrip("\\/")) or self.path


@dataclass
class Context:
    programs: list[Program]
    owned: list[str]          # dossiers en service : installations, processus, services, démarrage, PATH
    cleaner_hits: list[str]   # logiciels repérés par la page Nettoyage
    now: float = 0.0


# ---------------------------------------------------------------------------- outils
def _norm_path(p: str) -> str:
    return ntpath.normcase(ntpath.normpath(p)).rstrip("\\")


def _related(a: str, b: str) -> bool:
    """a contient b, b contient a, ou les deux sont égaux."""
    a, b = _norm_path(a), _norm_path(b)
    return a == b or a.startswith(b + "\\") or b.startswith(a + "\\")


def _keys(programs: list[Program]) -> set[str]:
    out: set[str] = set()
    for p in programs:
        out |= {compact(k) for k in name_keys(p)}
        if p.publisher:
            first = norm(p.publisher).split(" ")[0]
            if len(first) >= 3:
                out.add(compact(first))
        if p.package:   # « SpotifyAB.SpotifyMusic_… » -> « spotifymusic »
            out.add(compact(p.package.split("_")[0].split(".")[-1]))
    return {k for k in out if len(k) >= 3}


def claimed(folder_name: str, keys: set[str]) -> bool:
    c = compact(folder_name)
    if len(c) < 3:
        return True                      # nom trop court pour conclure : on ne propose pas
    for k in keys:
        if k == c or (len(k) >= 4 and k in c) or (len(c) >= 4 and c in k):
            return True
    return False


def never(folder_name: str) -> bool:
    n = folder_name.casefold()
    return (n in NEVER or n.startswith((".", "microsoft", "windows", "{")) or n in GENERIC
            or any(n.startswith(o) for o in OEM))


def measure(path: str, limit: int = 200_000) -> tuple[int, int, bool, float]:
    """(taille, nombre de fichiers, contient des exécutables, dernière modification)."""
    size = files = 0
    exe = False
    newest = 0.0
    stack = [path]
    while stack and files < limit:
        try:
            with os.scandir(stack.pop()) as it:
                for e in it:
                    try:
                        if fsinfo.is_link(e):
                            continue
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                            continue
                        st = e.stat(follow_symlinks=False)
                        size += st.st_size
                        files += 1
                        newest = max(newest, st.st_mtime)
                        exe = exe or e.name.lower().endswith(EXEC)
                    except OSError:
                        continue
        except OSError:
            continue
    return size, files, exe, newest


def confidence(o: Orphan, cleaner_hit: str, now: float) -> tuple[str, str]:
    days = (now - o.modified) / 86400 if o.modified else 9999
    reasons = ["aucun programme installé ne correspond"]
    if cleaner_hit:
        reasons.append(f"repéré par la page Nettoyage (« {cleaner_hit} »)")
    if days < 7:
        return "faible", "; ".join(reasons + [f"modifié il y a {days:.0f} j : quelque chose s'en sert peut-être"])
    if o.files == 0:
        return "élevée", "; ".join(reasons + ["dossier vide"])
    if cleaner_hit or (not o.has_exe and days > 30):
        return "élevée", "; ".join(reasons + ([] if o.has_exe else ["que des données, pas de programme"]))
    return "moyenne", "; ".join(reasons + (["contient des programmes"] if o.has_exe else []))


# ---------------------------------------------------------------------------- recherche
def base_labels() -> list[tuple[Path, str]]:
    env = os.environ
    labels = {env.get("ProgramFiles", ""): "Program Files", env.get("ProgramFiles(x86)", ""): "Program Files (x86)",
              env.get("ProgramData", ""): "ProgramData", env.get("APPDATA", ""): "AppData\\Roaming",
              env.get("LOCALAPPDATA", ""): "AppData\\Local"}
    return [(b, labels.get(str(b), b.name)) for b in _bases()]


def find_folders(ctx: Context, bases: list[tuple[Path, str]] | None = None) -> list[Orphan]:
    keys = _keys(ctx.programs)
    hits = {compact(h): h for h in ctx.cleaner_hits if len(compact(h)) >= 4}
    now = ctx.now or time.time()
    out = []
    for base, label in bases if bases is not None else base_labels():
        try:
            entries = list(os.scandir(base))
        except OSError:
            continue
        for e in entries:
            try:
                if not e.is_dir(follow_symlinks=False) or special(e):
                    continue
            except OSError:
                continue
            if never(e.name) or claimed(e.name, keys):
                continue
            if any(_related(e.path, o) for o in ctx.owned):
                continue
            o = Orphan(e.path, "Dossier", label)
            o.size, o.files, o.has_exe, o.modified = measure(e.path)
            c = compact(e.name)
            hit = next((h for k, h in hits.items() if k in c or c in k), "")
            o.confidence, o.reason = confidence(o, hit, now)
            out.append(o)
    return out


def broken_shortcuts(targets: dict[str, str], exists=os.path.exists) -> list[Orphan]:
    """targets : raccourci -> cible. Une cible locale absente = raccourci cassé."""
    out = []
    for lnk, target in targets.items():
        t = (target or "").strip()
        if len(t) < 3 or t[1:3] != ":\\" or exists(t):
            continue                     # vide (application du Store), réseau, ou présente
        out.append(Orphan(lnk, "Raccourci cassé", ntpath.basename(ntpath.dirname(lnk)), confidence="élevée",
                          reason=f"la cible n'existe plus ({ntpath.basename(t)})"))
    return out


def _shortcut_targets() -> dict[str, str]:
    from supcleaner.core import ps
    dirs = [str(d) for d in _shortcut_dirs() if d.exists()]
    if not dirs:
        return {}
    script = ("$sh = New-Object -ComObject WScript.Shell; "
              f"Get-ChildItem -LiteralPath {','.join(ps.quote(d) for d in dirs)} -Filter *.lnk -Recurse "
              "-ErrorAction SilentlyContinue | ForEach-Object { [pscustomobject]@{L=$_.FullName; "
              "T=$sh.CreateShortcut($_.FullName).TargetPath} }")
    return {r["L"]: r.get("T") or "" for r in ps.run_json(script)}


def owned_paths(programs: list[Program]) -> list[str]:
    """Dossiers en service, à ne jamais proposer."""
    import psutil
    out = [p.location for p in programs if p.location]
    for proc in psutil.process_iter(["exe"]):
        exe = proc.info.get("exe")
        if exe:
            out.append(ntpath.dirname(exe))
    try:
        from supcleaner import startup
        items, _ = startup.collect(with_signatures=False)
        out += [ntpath.dirname(i.exe) for i in items if i.exe]
    except Exception as e:   # sans PowerShell : processus et PATH suffisent
        log.warning("Restes : éléments de démarrage illisibles (%s)", e)
    out += [d for d in os.environ.get("PATH", "").split(os.pathsep) if d]
    out += [sys.prefix, sys.base_prefix, str(Path(__file__).resolve().parents[1])]
    from supcleaner.core.paths import data_dir
    out.append(str(data_dir()))          # réglages, historique et journal de SUpCleaner lui-même
    return [o for o in out if o and len(_norm_path(o)) > 3]


def cleaner_hits(programs: list[Program]) -> list[str]:
    """Noms des logiciels que la page Nettoyage détecte alors qu'aucun programme installé ne correspond."""
    from supcleaner.cleaning import engine
    keys = _keys(programs)
    names = []
    for r in engine.all_rules(include_winapp2=True):
        name = r.group if r.origin != "winapp2" else r.name
        if not claimed(name, keys) and not never(name):
            names.append(name)
    return names


def scan() -> list[Orphan]:
    from supcleaner import uninstaller
    programs = uninstaller.list_programs()
    try:
        programs += uninstaller.list_store_apps()
    except Exception as e:
        log.warning("Restes : applications du Store illisibles (%s)", e)
    ctx = Context(programs, owned_paths(programs), cleaner_hits(programs))
    found = find_folders(ctx)
    try:
        found += broken_shortcuts(_shortcut_targets())
    except Exception as e:
        log.warning("Restes : raccourcis illisibles (%s)", e)
    rank = {"élevée": 0, "moyenne": 1, "faible": 2}
    return sorted(found, key=lambda o: (rank.get(o.confidence, 3), -o.size))


def remove(o: Orphan) -> int:
    """Envoie à la Corbeille après une dernière vérification ; renvoie la taille libérée."""
    from supcleaner.core.fs import send_to_recycle_bin
    p = Path(o.path)
    if not p.exists():
        return 0
    if o.kind == "Dossier":
        if p.is_symlink() or getattr(p, "is_junction", lambda: False)():
            raise ValueError("jonction ou lien : ce n'est pas un vrai dossier, il n'est jamais retiré")
        bases = [_norm_path(str(b)) for b, _ in base_labels()]
        if _norm_path(str(p.parent)) not in bases:
            raise ValueError("emplacement inattendu : seul un dossier directement sous un emplacement "
                             "d'installation peut être retiré")
    send_to_recycle_bin(p)
    return o.size
