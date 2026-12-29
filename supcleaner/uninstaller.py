"""(15) Désinstalleur : programmes (registre Uninstall), applications du Store, restes.

La désinstallation lance le désinstalleur officiel de chaque programme.
La recherche de restes est volontairement prudente : correspondance exacte du nom,
jamais un dossier utilisé par un autre programme ; les dossiers partent à la Corbeille
et les clés de registre sont exportées en .reg avant suppression.
"""
from __future__ import annotations

import ntpath
import os
import re
# Sécurité (B404) : lancement du désinstalleur officiel
import subprocess  # nosec B404
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from supcleaner.core import fs, ps, registry
from supcleaner.core.paths import data_dir, expand_vars
from supcleaner.core.winfiles import exe_from_command

if TYPE_CHECKING:
    from supcleaner.startup import StartupItem

UNINSTALL = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
SKIP_RELEASE = {"update", "hotfix", "security update", "service pack"}


@dataclass
class Program:
    name: str
    publisher: str = ""
    version: str = ""
    install_date: str = ""       # AAAA-MM-JJ
    size_kb: int = 0
    location: str = ""
    uninstall: str = ""
    quiet_uninstall: str = ""
    msi: bool = False
    hive: str = ""
    key: str = ""                # sous-clé dans Uninstall
    view: int = 64
    store: bool = False          # application du Microsoft Store
    package: str = ""            # PackageFullName (Store)
    sideloaded: bool = False     # même format qu'une application du Store, mais installée sans passer par lui
    hidden: bool = False         # absente du menu Démarrer : peut-être un morceau d'un autre programme

    @property
    def uid(self) -> str:
        return f"{self.hive}|{self.view}|{self.key}|{self.package}"

    @property
    def scope(self) -> str:
        if self.store:
            return "Hors Store" if self.sideloaded else "Store"
        return "Utilisateur" if self.hive == "HKCU" else ("32 bits" if self.view == 32 else "64 bits")


def _date(raw) -> str:
    s = str(raw or "")
    if re.fullmatch(r"\d{8}", s):
        return f"{s[:4]}-{s[4:6]}-{s[6:]}"
    return ""


def list_programs() -> list[Program]:
    R = registry.REG
    out: dict[tuple, Program] = {}
    for hive, view in (("HKLM", 64), ("HKLM", 32), ("HKCU", 64)):
        for sub in R.subkeys(hive, UNINSTALL, view):
            v = R.values(hive, f"{UNINSTALL}\\{sub}", view)
            name = (v.get("DisplayName") or "").strip()
            if not name or v.get("SystemComponent") == 1 or v.get("ParentKeyName"):
                continue
            if str(v.get("ReleaseType", "")).lower() in SKIP_RELEASE:
                continue
            msi = v.get("WindowsInstaller") == 1
            uninst = v.get("UninstallString") or ""
            if msi and re.fullmatch(r"\{[0-9A-Fa-f-]{36}\}", sub):
                uninst = f"MsiExec.exe /X{sub}"
            if not uninst:
                continue
            p = Program(name=name, publisher=(v.get("Publisher") or "").strip(),
                        version=str(v.get("DisplayVersion") or ""), install_date=_date(v.get("InstallDate")),
                        size_kb=int(v.get("EstimatedSize") or 0),
                        location=(v.get("InstallLocation") or "").strip().strip('"'),
                        uninstall=uninst, quiet_uninstall=v.get("QuietUninstallString") or "",
                        msi=msi, hive=hive, key=sub, view=view)
            out.setdefault((name.lower(), p.version), p)  # doublons 32/64 bits
    return sorted(out.values(), key=lambda p: p.name.lower())


# « Developer » et « Enterprise » : application au format du Store (MSIX) mais installée par son éditeur, comme le
# nouvel Outlook. Sans entrée dans le menu Démarrer, c'est le plus souvent un morceau d'un programme classique (menu
# du clic droit, par exemple), à ne pas retirer seul : « hidden », montré seulement si winget le propose aussi.
# Un même paquet peut contenir plusieurs applications (Calendar, Files et People de Microsoft 365).
_STORE_PS = r"""
$names = @{}
Get-StartApps | ForEach-Object { if ($_.AppID -like '*!*') { $names[$_.AppID.Split('!')[0]] += @($_.Name) } }
Get-AppxPackage | Where-Object { -not $_.IsFramework -and -not $_.NonRemovable -and
  $_.SignatureKind -in 'Store','Developer','Enterprise' } |
ForEach-Object {
  [pscustomobject]@{ Names = @($names[$_.PackageFamilyName] | Where-Object { $_ }); Name = $_.Name;
    Full = $_.PackageFullName; Kind = [string]$_.SignatureKind; Version = [string]$_.Version;
    Publisher = ($_.Publisher -replace '^CN=([^,]+).*','$1'); Location = [string]$_.InstallLocation }
}
"""


def _store_app(a: dict) -> Program:
    raw = a.get("Names") or []
    names = sorted({str(n) for n in (raw if isinstance(raw, list) else [raw])}, key=str.lower)
    name = names[0] if len(names) == 1 else f"{', '.join(names)} ({a['Name']})" if names else a["Name"]
    kind = a.get("Kind", "Store")
    return Program(name=name, publisher=a.get("Publisher") or "", version=a.get("Version") or "",
                   location=a.get("Location") or "", store=True, package=a["Full"], sideloaded=kind != "Store",
                   hidden=kind != "Store" and not names)


def list_store_apps(hidden: bool = False) -> list[Program]:
    """hidden : ajoute les paquets installés hors du Store et absents du menu Démarrer."""
    apps = [_store_app(a) for a in ps.run_json(_STORE_PS)]
    return sorted((p for p in apps if hidden or not p.hidden), key=lambda p: p.name.lower())


def _id_key(name: str) -> str:
    """« Microsoft.365CompanionApps » (winget) et « Microsoft.M365Companions » (Windows) : même logiciel."""
    c = compact(name).replace("m365", "365")
    return c.removesuffix("apps").removesuffix("app").removesuffix("s")


def find_installed(name: str, pkg_id: str, version: str, programs: list[Program]) -> Program | None:
    """Retrouve dans la liste du Désinstalleur un logiciel annoncé par winget. None : absent."""
    wanted = name.strip().casefold()
    tests: list[Callable[[Program], bool]] = [
        lambda p: p.name.casefold() == wanted,
        lambda p: p.store and _id_key(p.package.split("_")[0]) == _id_key(pkg_id),
        lambda p: len(wanted) >= 12 and p.name.casefold().startswith(wanted),      # winget coupe les noms trop longs
        lambda p: bool(norm(name)) and norm(p.name) == norm(name)]
    for test in tests:
        found = [p for p in programs if test(p)]
        if found:
            return next((p for p in found if p.version == version), found[0])      # 32 et 64 bits : même nom
    return None


def uninstall(p: Program) -> int:
    """Lance le désinstalleur officiel et attend la fin. Renvoie le code de sortie."""
    if p.store:
        ps.run(f"Remove-AppxPackage -Package {ps.quote(p.package)}", timeout=600)
        return 0
    # Commande lue dans le registre : affichée et sa signature vérifiée avant confirmation (voir la page).
    command = expand_vars(p.uninstall)     # certaines commandes contiennent %ProgramFiles%
    proc = subprocess.Popen(command)  # nosec B603
    return proc.wait()


def uninstaller_missing(p: Program) -> bool:
    """Vrai si le programme est encore inscrit mais que son désinstalleur n'est plus sur le disque."""
    if p.store:
        return False
    exe = exe_from_command(expand_vars(p.uninstall))
    # sans chemin complet (« MsiExec.exe /X... »), c'est Windows qui trouve l'outil
    return bool(ntpath.dirname(exe)) and not os.path.exists(exe)


def still_installed(p: Program) -> bool:
    if p.store:
        return bool(ps.run(f"Get-AppxPackage | Where-Object PackageFullName -eq {ps.quote(p.package)}").strip())
    return registry.REG.exists(p.hive, f"{UNINSTALL}\\{p.key}", p.view)


# ---------------------------------------------------------------------------
# Restes
# ---------------------------------------------------------------------------
GENERIC = {"microsoft", "windows", "common files", "google", "intel", "nvidia", "amd", "apple", "adobe",
           "packages", "programs", "temp", "cache", "data", "app", "apps", "update", "updater",
           "microsoft corporation", "mozilla", "oracle", "hp", "dell", "lenovo", "asus", "x64", "x86",
           "bin", "lib", "tools", "software", "system", "users", "program files", "programdata"}


def _norm_once(s: str) -> str:
    s = s.lower()
    s = re.sub(r"\([^)]*\)", " ", s)              # (x64 fr), (64-bit)...
    s = re.sub(r"\b(x64|x86|64[- ]?bit|32[- ]?bit)\b", " ", s)
    s = re.sub(r"\bv?\d+(\.\d+)*\b", " ", s)       # numéros de version
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split())


def norm(s: str) -> str:
    """Nom normalisé pour comparer (minuscules, sans version ni architecture).

    Appliqué jusqu'à stabilité : norm(norm(x)) == norm(x) pour toute entrée
    (cas trouvé par Hypothesis : « 0² » donnait « 0 », puis « »).
    """
    for _ in range(5):
        nxt = _norm_once(s)
        if nxt == s:
            break
        s = nxt
    return s


CHANNELS = ("stable", "beta", "dev", "developer", "nightly", "canary", "browser", "edition")


def name_keys(p: Program) -> set[str]:
    base = norm(p.name)
    keys = {base}
    words = base.split()
    while len(words) > 1 and words[-1] in CHANNELS:  # « Opera GX Stable » -> « opera gx »
        words = words[:-1]
        keys.add(" ".join(words))
    pub = norm(p.publisher).split(" ")[0] if p.publisher else ""
    for k in list(keys):
        if pub and k.startswith(pub + " "):  # « Mozilla Firefox » -> « firefox »
            keys.add(k[len(pub) + 1:])
    return {k for k in keys if k and k not in GENERIC and len(k) >= 3}


def strip_channels(n: str) -> str:
    """« opera gx stable » -> « opera gx » (nom normalisé)."""
    words = n.split()
    while len(words) > 1 and words[-1] in CHANNELS:
        words = words[:-1]
    return " ".join(words)


def compact(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def compact_strip(c: str) -> str:
    """« operagxstable » -> « operagx »."""
    for ch in CHANNELS:
        if c.endswith(ch) and len(c) - len(ch) >= 5:
            return c[: -len(ch)]
    return c


def matches(name: str, keys: set[str]) -> bool:
    n = norm(name)
    return n in keys or strip_channels(n) in keys


def orphan(name: str, publisher: str = "") -> "Program":
    """Programme fictif pour chercher les restes d'un logiciel déjà désinstallé."""
    return Program(name=name.strip(), publisher=publisher.strip(), hive="", key=f"orphelin:{name}")


def installed_matches(name: str, programs: list["Program"]) -> list["Program"]:
    keys = name_keys(orphan(name))
    return [p for p in programs if keys & name_keys(p)]


@dataclass
class Leftover:
    kind: str              # "Dossier" ou "Registre"
    path: str
    size: int = 0
    preselected: bool = False
    hive: str = ""
    view: int = 64
    reason: str = ""
    item: "StartupItem | None" = None  # pour les tâches planifiées et entrées de démarrage


def _bases() -> list[Path]:
    env = os.environ
    home = env.get("USERPROFILE", str(Path.home()))
    local = env.get("LOCALAPPDATA") or os.path.join(home, "AppData", "Local")
    raw = [env.get("ProgramFiles"), env.get("ProgramFiles(x86)"), env.get("ProgramData"),
           env.get("APPDATA"), local, os.path.join(local, "Programs"), os.path.join(home, "AppData", "LocalLow")]
    return [Path(r) for r in dict.fromkeys(x for x in raw if x)]


def _shortcut_dirs() -> list[Path]:
    env = os.environ
    home = env.get("USERPROFILE", str(Path.home()))
    sm = r"Microsoft\Windows\Start Menu\Programs".replace("\\", os.sep)
    raw = [os.path.join(env.get("APPDATA", ""), sm), os.path.join(env.get("ProgramData", ""), sm),
           os.path.join(home, "Desktop"), os.path.join(home, "OneDrive", "Desktop"),
           os.path.join(env.get("PUBLIC", os.path.join(os.path.dirname(home), "Public")), "Desktop")]
    return [Path(r) for r in dict.fromkeys(raw) if r and os.path.isabs(r)]


def _protected() -> set[str]:
    env = os.environ
    home = env.get("USERPROFILE", str(Path.home()))
    cands = [str(b) for b in _bases()] + [home, env.get("WINDIR", r"C:\Windows"),
                                          env.get("SystemDrive", "C:") + "\\",
                                          env.get("CommonProgramFiles"), env.get("CommonProgramFiles(x86)")]
    cands += [os.path.join(home, d) for d in ("Documents", "Desktop", "Downloads", "Pictures", "Music",
                                              "Videos", "OneDrive")]
    return {os.path.normcase(os.path.normpath(c)) for c in cands if c}


def forbidden(path: str, protected: set[str]) -> bool:
    """Dossier à ne jamais proposer, même si un programme le déclare comme son emplacement.

    Certains programmes déclarent « D:\\ », Documents ou un dossier de Windows : on refuse les
    dossiers protégés, tout dossier qui en contient un, les racines de disque et le dossier Windows.
    """
    p = os.path.normcase(os.path.normpath(path))
    if os.path.dirname(p) == p or _inside(p, os.environ.get("WINDIR", r"C:\Windows")):
        return True
    return any(_inside(x, p) for x in protected)


def _inside(child: str, parent: str) -> bool:
    c, p = os.path.normcase(os.path.normpath(child)), os.path.normcase(os.path.normpath(parent))
    return c == p or c.startswith(p.rstrip("\\/") + os.sep)


def find_leftovers(p: Program, others: list[Program], startup_items: list | None = None) -> list[Leftover]:
    """startup_items : éléments de démarrage et tâches (module startup) à examiner aussi."""
    keys = name_keys(p)
    if not keys:
        return []
    other_locs = [o.location for o in others if o.location and o.uid != p.uid]
    protected = _protected()
    found: dict[str, Leftover] = {}

    def add_dir(d: Path, pre: bool, reason: str) -> None:
        sd = str(d)
        if not d.is_dir() or forbidden(sd, protected):
            return
        if any(_inside(sd, loc) or _inside(loc, sd) for loc in other_locs):
            return  # utilisé par un autre programme installé
        size = sum(s for _, s in fs.iter_files(d))
        found.setdefault(os.path.normcase(sd), Leftover("Dossier", sd, size, pre, reason=reason))

    if p.key and uninstaller_missing(p) and still_installed(p):
        path = f"{p.hive}\\{UNINSTALL}\\{p.key}"
        found[path.lower()] = Leftover("Registre", path, hive=p.hive, view=p.view,
                                       reason="inscription dans la liste des programmes, sans désinstalleur")
    if p.location:
        add_dir(Path(p.location), True, "dossier d'installation")
    pub = norm(p.publisher)
    # Sans éditeur connu (programme déjà désinstallé) : « Opera GX » -> dossiers « Opera Software »,
    # « Opera » ; on n'y retient de toute façon que les sous-dossiers au nom exact du programme.
    first = sorted(keys, key=len, reverse=True)[0].split()[0] if keys else ""
    pub_like = {first, f"{first} software", f"{first} inc", f"{first} corporation"} if not pub and first \
        and first not in GENERIC else set()
    for base in _bases():
        if not base.is_dir():
            continue
        try:
            children = sorted(base.iterdir())
        except OSError:
            continue
        for c in children:
            n = norm(c.name)
            if matches(c.name, keys):
                add_dir(c, False, "même nom que le programme")
            elif c.is_dir() and ((pub and n == pub) or n in pub_like):  # dossier de l'éditeur
                try:
                    for cc in sorted(c.iterdir()):
                        if matches(cc.name, keys):
                            add_dir(cc, False, "dossier de l'éditeur")
                except OSError:
                    pass

    # Raccourcis du menu Démarrer et du Bureau
    for sdir in _shortcut_dirs():
        try:
            children = sorted(sdir.iterdir()) if sdir.is_dir() else []
        except OSError:
            continue
        for c in children:
            stem = c.stem if c.is_file() else c.name
            if c.is_file() and c.suffix.lower() not in (".lnk", ".url"):
                continue
            if matches(stem, keys):
                key = os.path.normcase(str(c))
                if c.is_dir():
                    add_dir(c, False, "dossier du menu Démarrer")
                else:
                    found.setdefault(key, Leftover("Raccourci", str(c), c.stat().st_size, False,
                                                   reason="raccourci du programme"))

    R = registry.REG
    for hive in ("HKCU", "HKLM"):
        for view in (64, 32):
            if hive == "HKCU" and view == 32:
                continue
            for sub in R.subkeys(hive, "Software", view):
                n = norm(sub)
                if matches(sub, keys):
                    path = f"Software\\{sub}"
                    found.setdefault(f"{hive}{view}{path}".lower(), Leftover(
                        "Registre", f"{hive}\\{path}", hive=hive, view=view, reason="même nom"))
                elif (pub and n == pub) or n in pub_like:
                    for sub2 in R.subkeys(hive, f"Software\\{sub}", view):
                        if matches(sub2, keys):
                            path = f"Software\\{sub}\\{sub2}"
                            found.setdefault(f"{hive}{view}{path}".lower(), Leftover(
                                "Registre", f"{hive}\\{path}", hive=hive, view=view, reason="clé de l'éditeur"))

    # Associations de fichiers (ProgID « OperaGXStable », « OperaGXStable.HTML »...) et
    # inscription comme navigateur. Correspondance exacte du nom compacté uniquement.
    ckeys = {compact(k) for k in keys if len(compact(k)) >= 5}
    ckeys |= {compact_strip(c) for c in ckeys}
    for hive in ("HKCU", "HKLM"):
        for parent in (r"Software\Classes", r"Software\Clients\StartMenuInternet"):
            for sub in R.subkeys(hive, parent):
                ck = compact(sub.split(".")[0])
                if ck in ckeys or compact_strip(ck) in ckeys:
                    path = f"{parent}\\{sub}"
                    found.setdefault(f"{hive}64{path}".lower(), Leftover(
                        "Registre", f"{hive}\\{path}", hive=hive, view=64,
                        reason="association de fichiers" if "Classes" in parent else "navigateur inscrit"))

    # Tâches planifiées et démarrage qui lancent un exécutable du programme
    roots = [r for r in [p.location] + [l.path for l in found.values() if l.kind == "Dossier"] if r]
    for it in startup_items or []:
        if it.kind == "Service":
            continue  # un service se retire par son désinstalleur, pas ici
        kind = "Tâche planifiée" if it.kind == "Tâche planifiée" else "Démarrage"
        exe = getattr(it, "exe", "") or ""
        if exe and any(_inside(exe, r) for r in roots):
            found.setdefault(f"{kind}{it.uid}", Leftover(
                kind, f"{it.display} ({it.location})", preselected=True, item=it,
                reason="lance un exécutable du programme"))
            continue
        for label in {it.name, it.display}:
            n = norm(label)
            if any(n == k or n.startswith(k + " ") for k in keys if len(k.split()) >= 2 or len(k) >= 6):
                found.setdefault(f"{kind}{it.uid}", Leftover(
                    kind, f"{it.display} ({it.location})", preselected=False, item=it,
                    reason="porte le nom du programme"))
                break
    return sorted(found.values(), key=lambda l: (l.kind, l.path.lower()))


def remove_leftover(l: Leftover) -> None:
    if l.item is not None:  # tâche planifiée ou entrée de démarrage : sauvegardée, restaurable
        from supcleaner import startup
        startup.delete(l.item)
        return
    if l.kind in ("Dossier", "Raccourci"):
        fs.send_to_recycle_bin(Path(l.path))
    else:
        hive, _, path = l.path.partition("\\")
        dest = data_dir() / "backups" / "registry"
        dest.mkdir(parents=True, exist_ok=True)
        # ruche et vue dans le nom : la même clé existe souvent en HKCU, en 64 et en 32 bits
        fname = dest / (f"{datetime.now():%Y%m%d-%H%M%S-%f}_{hive}{l.view}_"
                        f"{re.sub(r'[^A-Za-z0-9]+', '_', path)[-60:]}.reg")
        if not registry.REG.export_key(hive, path, str(fname), l.view):
            raise OSError("Sauvegarde .reg impossible : suppression annulée")
        registry.REG.delete_tree(hive, path, l.view)
