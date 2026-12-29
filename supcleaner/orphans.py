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
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from supcleaner.core import fsinfo, registry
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
    # (winsparkle : mises à jour de nombreux logiciels ; boost_interprocess : échanges entre programmes ouverts)
    "winsparkle", "boost_interprocess", "steinberg", "vstplugins", "vst plugins", "vst", "vst3",
    # Windows : diagnostic des lenteurs (service whesvc) et Windows Update
    "whesvc", "softwaredistribution",
    "soliddocuments", "cef", "toastnotificationmanagercompat", "copilot", "backup", "backups", "cache", "data", "config", "settings",
}
# Fabricants de matériel : leurs dossiers servent aux pilotes, même sans programme listé.
OEM = ("hp", "hewlett", "intel", "nvidia", "amd", "ati ", "realtek", "synaptics", "elan", "conexant", "dolby",
       "waves", "lenovo", "dell", "asus", "acer", "qualcomm", "broadcom", "mediatek", "killer", "rivet",
       "microsoft", "msi", "samsung", "western digital", "wd ", "sandisk", "logitech", "razer", "oem", "driver",
       # effets audio fournis avec le pilote son (HP : Sound Research ; aussi DTS, Nahimic, MaxxAudio)
       "soundresearch", "sound research", "dts", "nahimic", "maxxaudio", "fortemedia")
EXEC = (".exe", ".dll", ".sys", ".msi")
PLUGIN = (".vst3", ".aaxplugin", ".clap")      # modules audio, chargés par un logiciel de musique

# Éditeurs de modules audio : leurs modules se chargent dans un autre logiciel (Ableton Live, Cubase...) et ne
# figurent pas toujours parmi les programmes installés. Jamais mieux que « faible ».
AUDIO = ("plugin alliance", "brainworx", "avid", "digidesign", "native instruments", "softube", "izotope", "fabfilter",
         "arturia", "ik multimedia", "line 6", "line6", "slate digital", "universal audio", "eventide", "soundtoys",
         "xfer", "spitfire", "toontrack", "antares", "celemony", "u-he", "valhalla", "presonus", "positive grid",
         "neural dsp", "cycling '74", "ilok", "pace")

# Dossier -> mots qui, dans un programme installé, prouvent qu'il sert encore alors que les noms diffèrent
RELATED = ((re.compile(r"^(cycling '?74|max \d+)$"), {"ableton", "max", "cycling"}),        # Max est livré avec Live
           (re.compile(r"^(piriform|avast software|avg|gen digital)$"), {"ccleaner", "piriform", "avast", "avg"}),
           (re.compile(r"^(ilok|pace)"), {"ilok", "pace"}))                                 # licences de modules audio
SERVICES = r"SYSTEM\CurrentControlSet\Services"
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
    has_plugin: bool = False
    main_exe: str = ""

    @property
    def name(self) -> str:
        return ntpath.basename(self.path.rstrip("\\/")) or self.path


@dataclass
class Context:
    programs: list[Program]
    owned: list[str]          # dossiers en service : installations, processus, services, démarrage, PATH
    cleaner_hits: list[str]   # logiciels repérés par la page Nettoyage
    now: float = 0.0
    services: frozenset[str] = frozenset()     # noms des services de Windows et des pilotes
    firefox: bool = True      # Firefox est installé, ou on ne sait pas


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


def _words(programs: list[Program]) -> set[str]:
    """Mots entiers des noms et des éditeurs : « vlc » est dans « VLC media player »."""
    return {w for p in programs for w in f"{norm(p.name)} {norm(p.publisher)}".split() if len(w) >= 3}


def in_use_elsewhere(folder_name: str, words: set[str], services: frozenset[str]) -> bool:
    """Le dossier sert à un programme ou à un service qui porte un autre nom que lui."""
    n = folder_name.casefold()
    if compact(n) in words or compact(n) in services:
        return True
    for pattern, owners in RELATED:
        if pattern.match(n) and (owners & words or any(s.startswith(tuple(owners)) for s in services)):
            return True
    return False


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


@dataclass
class Content:
    size: int = 0
    files: int = 0
    modified: float = 0.0
    has_exe: bool = False     # contient du code : programme, bibliothèque, pilote ou module audio
    has_plugin: bool = False  # contient des modules audio
    main_exe: str = ""        # plus gros .exe : sa signature dit de qui vient le dossier


def measure(path: str, limit: int = 200_000) -> Content:
    c = Content()
    biggest = -1
    stack = [path]
    while stack and c.files < limit:
        folder = stack.pop()
        in_vst = ntpath.basename(folder).lower().startswith("vst")
        try:
            with os.scandir(folder) as it:
                for e in it:
                    try:
                        if fsinfo.is_link(e):
                            continue
                        name = e.name.lower()
                        # un module VST3 ou AAX peut être un fichier ou un dossier
                        c.has_plugin = c.has_plugin or name.endswith(PLUGIN) or (in_vst and name.endswith(".dll"))
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                            continue
                        st = e.stat(follow_symlinks=False)
                        c.size += st.st_size
                        c.files += 1
                        c.modified = max(c.modified, st.st_mtime)
                        c.has_exe = c.has_exe or name.endswith(EXEC + PLUGIN)
                        if name.endswith(".exe") and st.st_size > biggest:
                            biggest, c.main_exe = st.st_size, e.path
                    except OSError:
                        continue
        except OSError:
            continue
    return c


def confidence(o: Orphan, cleaner_hit: str, now: float) -> tuple[str, str]:
    days = (now - o.modified) / 86400 if o.modified else 9999
    reasons = ["aucun programme installé ne correspond"]
    if cleaner_hit:
        reasons.append(f"repéré par la page Nettoyage (« {cleaner_hit} »)")
    if o.has_plugin or o.name.casefold().startswith(AUDIO):
        return "faible", "; ".join(reasons + ["modules audio ou leurs réglages : un logiciel de musique s'en sert "
                                              "peut-être, à vérifier dans celui-ci"])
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
    keys, words = _keys(ctx.programs), _words(ctx.programs)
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
            # Dossier partagé par les logiciels de Mozilla : proposé seulement quand il n'en reste aucun
            mozilla = e.name.casefold() == "mozilla"
            if mozilla:
                if ctx.firefox or words & {"firefox", "thunderbird", "seamonkey"}:
                    continue
            elif never(e.name) or claimed(e.name, keys) or in_use_elsewhere(e.name, words, ctx.services):
                continue
            if any(_related(e.path, o) for o in ctx.owned):
                continue
            o = Orphan(e.path, "Dossier", label)
            m = measure(e.path)
            o.size, o.files, o.has_exe, o.modified = m.size, m.files, m.has_exe, m.modified
            o.has_plugin, o.main_exe = m.has_plugin, m.main_exe
            c = compact(e.name)
            hit = next((h for k, h in hits.items() if k in c or c in k), "")
            o.confidence, o.reason = confidence(o, hit, now)
            if mozilla:                  # jamais « élevée » : des données personnelles, qu'on peut vouloir garder
                o.confidence = "faible" if o.confidence == "faible" else "moyenne"
                o.reason += ("; Firefox n'est plus installé, mais ses favoris et mots de passe sont peut-être encore ici : "
                             "le réinstaller permettrait de les retrouver")
            out.append(o)
    return out


def check_signers(found: list[Orphan], programs: list[Program], describe=None) -> list[Orphan]:
    """Retire les dossiers dont le programme vient de Windows, du matériel ou d'un éditeur encore présent.

    La signature d'un programme (sceau numérique de son éditeur) le dit même quand le dossier porte un nom
    inconnu. Les autres dossiers affichent leur éditeur, pour aider à décider.
    """
    exes = [o.main_exe for o in found if o.main_exe]
    if not exes:
        return found
    if describe is None:
        from supcleaner.core.winfiles import describe
    info, keys = describe(exes), _keys(programs)
    out = []
    for o in found:
        fi = info.get(o.main_exe)
        who = (fi.signer or fi.company) if fi else ""
        if fi and who:
            first = compact(norm(who).split(" ")[0]) if norm(who) else ""
            if fi.signed == "Valide" and (never(who) or (len(first) >= 3 and first in keys)):
                continue
            o.reason += f"; éditeur : {who}"
        out.append(o)
    return out


def service_names() -> frozenset[str]:
    return frozenset(compact(s) for s in registry.REG.subkeys("HKLM", SERVICES) if len(compact(s)) >= 3)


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
        programs += uninstaller.list_store_apps(hidden=True)
    except Exception as e:
        log.warning("Restes : applications du Store illisibles (%s)", e)
    from supcleaner.cleaning import browsers
    firefox = next(b for b in browsers.BROWSERS if b.key == "firefox")
    ctx = Context(programs, owned_paths(programs), cleaner_hits(programs), services=service_names(),
                  firefox=browsers.installed(firefox))
    found = find_folders(ctx)
    try:
        found = check_signers(found, programs)
    except Exception as e:
        log.warning("Restes : signatures illisibles (%s)", e)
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
