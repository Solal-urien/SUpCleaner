"""Garde-fou des règles communautaires : ce qu'une règle winapp2 ne peut jamais supprimer, quoi qu'elle demande.

winapp2.ini est écrit par des bénévoles et n'est pas signé : une erreur ou un compte piraté pourrait y glisser une
règle dangereuse. Deux contrôles, indépendants du contenu du fichier :
- le dossier visé (refusal) : adresse réseau, dossier de Windows ou dossier personnel entier ;
- chaque fichier trouvé (protected) : programmes de Windows, documents personnels, clés et mots de passe.
"""
from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path

PROGRAM_EXT = {".exe", ".dll", ".sys", ".mui", ".cat", ".cpl", ".ocx", ".drv", ".efi", ".mum", ".manifest", ".msc",
               ".nls", ".ttf", ".ttc", ".otf", ".fon", ".inf", ".pnf", ".ps1", ".psd1", ".psm1", ".com", ".bat", ".cmd"}
PERSONAL_EXT = {".doc", ".docx", ".docm", ".odt", ".rtf", ".pdf", ".xls", ".xlsx", ".xlsm", ".ods", ".csv", ".ppt",
                ".pptx", ".odp", ".one", ".pub", ".epub",
                ".jpg", ".jpeg", ".png", ".heic", ".tif", ".tiff", ".gif", ".webp", ".raw", ".cr2", ".cr3", ".nef",
                ".arw", ".dng", ".psd", ".ai", ".svg",
                ".mp4", ".mov", ".avi", ".mkv", ".wmv", ".m4v", ".mp3", ".flac", ".wav", ".m4a", ".ogg", ".wma",
                ".zip", ".7z", ".rar"}
SECRET_EXT = {".kdbx", ".kdb", ".pst", ".ost", ".pfx", ".p12", ".wallet"}     # mots de passe, courrier, certificats
# Sous-dossiers de Program Files où un programme (.exe, .dll) n'est qu'un reste : installateur, mise à jour, cache
LEFTOVER = re.compile(r"te?mp|cache|log|updat|upgrad|install|setup|redist|crash|dump|backup|download|\{?[0-9a-f]{8}-", re.I)
SECRET_DIRS = {".ssh", ".gnupg", ".aws", ".azure", ".kube"}
# Dossier system32\config : la base de registre de Windows s'y trouve, sans extension (SYSTEM, SAM, SOFTWARE...)
RESIDUE = re.compile(r"\.(log|txt|tmp|bak|old|dmp|etl|evt|evtx)$|_tureg_(new\.log\d*|old)$", re.I)


def outside(path: str) -> str:
    """Raison de refuser un chemin sans même le regarder, ou « ».

    Ouvrir une adresse réseau (\\\\serveur\\partage) suffit pour que Windows envoie à ce serveur une preuve de
    connexion du compte : elle est donc refusée avant tout accès.
    """
    if path.startswith(("\\\\", "//")):
        return "adresse réseau"
    if ".." in re.split(r"[\\/]", path):
        return "chemin qui remonte (..)"
    if not os.path.isabs(path):
        return "chemin incomplet"
    drive = os.path.splitdrive(path)[0].lower()
    ours = {os.path.splitdrive(os.environ.get(v, ""))[0].lower()
            for v in ("SystemDrive", "USERPROFILE", "ProgramFiles", "ProgramData", "LOCALAPPDATA", "PUBLIC")}
    return "autre disque" if drive and drive not in ours else ""


def _norm(path: str | Path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def _inside(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip("\\/") + os.sep)


class Guard:
    """Dossiers et fichiers protégés de ce PC (voir current)."""

    def __init__(self) -> None:
        env = os.environ
        home = env.get("USERPROFILE", str(Path.home()))
        win = env.get("WINDIR", r"C:\Windows")
        public = env.get("PUBLIC", "")
        data = [env.get(v, "") for v in ("ProgramData", "APPDATA", "LOCALAPPDATA")]
        programs = [env.get(v, "") for v in ("ProgramFiles", "ProgramFiles(x86)")]
        if env.get("LOCALAPPDATA"):                      # logiciels installés pour un seul compte
            programs.append(os.path.join(env["LOCALAPPDATA"], "Programs"))
        cloud = [env.get(v, "") for v in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")]
        personal = [os.path.join(base, n) for base in (home, public, *cloud) if base
                    for n in ("Documents", "Desktop", "Pictures", "Downloads", "Music", "Videos")]
        system = [os.path.join(win, d) for d in ("System32", "SysWOW64")]
        core = [*system, *(os.path.join(win, d) for d in (
            "WinSxS", "servicing", "Boot", "Fonts", "INF", "SystemApps", "SystemResources", "ImmersiveControlPanel"))]
        self.home, self.win = self._forms(home), self._forms(win)
        self.programs, self.core = self._forms(*programs), self._forms(*core)
        self.appdata = self._forms(*data, os.path.join(home, "AppData"))
        # Compte interne de Windows : ses caches se nettoient comme ceux d'un compte ordinaire
        self.service_profile = self._forms(*(os.path.join(s, "config", "systemprofile") for s in system))
        self.registry = self._forms(*(os.path.join(s, "config") for s in system))
        self.exact = self._forms(*(os.path.join(s, d) for s in system for d in ("Tasks", "drivers", "GroupPolicy")))
        self.temp = self._forms(env.get("TEMP", ""), env.get("TMP", ""))
        self.roots = self._forms(
            env.get("SystemDrive", "C:") + "\\", home, public, win, *core, *data, *programs, *cloud, *personal,
            os.path.join(home, "AppData"), os.path.join(home, "AppData", "LocalLow"),
            *(os.path.join(d, "Microsoft") for d in data if d),
            os.path.join(env.get("LOCALAPPDATA", ""), "Packages") if env.get("LOCALAPPDATA") else "")
        self.roots |= self.registry | self.exact | self.service_profile

    @staticmethod
    def _forms(*paths: str) -> set[str]:
        """Chaque dossier, tel qu'il est écrit et tel qu'il est vraiment (Documents déplacé, lien, nom court)."""
        return {_norm(f) for p in paths if p for f in (p, os.path.realpath(p))}

    def refusal(self, root: Path, whole: bool) -> str:
        """Raison de refuser un dossier, ou « ». whole : la règle descend dans les sous-dossiers, ou prend tout."""
        for form in {_norm(root), _norm(os.path.realpath(root))}:
            if whole and any(_inside(p, form) for p in self.roots):
                return "cible trop large"
            if any(_inside(form, p) for p in self.exact) and whole:
                return "dossier de Windows"
        return ""

    def protected(self, path: str, generic: bool = False) -> bool:
        """Ce fichier doit-il être gardé ? path : chemin réel. generic : motif qui prend n'importe quel programme."""
        p = _norm(path)
        folder, name = os.path.split(p)
        ext = os.path.splitext(name)[1].lower()
        parts = set(p.lower().split(os.sep))
        if ext in SECRET_EXT or name.lower() == "wallet.dat" or parts & SECRET_DIRS:
            return True
        if self._in(p, self.win):
            if self._in(p, self.service_profile):
                return False
            if self._in(p, self.registry | self.exact):
                return not RESIDUE.search(name)
            return ext in PROGRAM_EXT and (folder in self.win or self._in(p, self.core))
        if ext in PROGRAM_EXT and generic:               # sans son programme, un logiciel ne marcherait plus
            base = next((b for b in self.programs if _inside(p, b)), None)
            if base is not None:
                return not LEFTOVER.search(folder[len(base):])
        if ext in PERSONAL_EXT:
            if self._in(p, self.appdata | self.programs | self.temp):
                return False
            home = next((h for h in self.home if _inside(p, h)), None)
            # Dossiers « .nom » du profil : réglages et caches de logiciels, pas des documents
            return home is None or not p[len(home):].lstrip("\\/").startswith(".")
        return False

    @staticmethod
    def _in(path: str, folders: set[str]) -> bool:
        return any(_inside(path, f) for f in folders)


def takes_all(patterns: list[str]) -> bool:
    """« * », « *.* », « ?* »... : tous les fichiers."""
    return any(not p.strip("*?.") for p in patterns)


def generic(patterns: list[str]) -> bool:
    """« * », « *.* » ou « *.exe » : un motif qui ne nomme rien de précis."""
    return any(not os.path.splitext(p)[0].strip("*?.") for p in patterns)


def current() -> Guard:
    """Garde-fou de ce PC, gardé en mémoire tant que les dossiers de Windows ne changent pas."""
    return _build(tuple(sorted(os.environ.items())))


@lru_cache(maxsize=1)
def _build(_env: tuple[tuple[str, str], ...]) -> Guard:
    return Guard()
