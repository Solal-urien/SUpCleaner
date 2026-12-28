"""Mise à jour de l'exécutable en un clic (jamais sans clic).

Windows interdit de remplacer un programme ouvert. L'échange se fait donc à trois :
1. l'application ouverte télécharge le zip, contrôle sa signature, le décompresse à côté d'elle
   dans « SUpCleaner.nouveau » et vérifie que cette nouvelle version démarre (autotest) ;
2. elle lance la nouvelle version avec --install-update, puis se ferme ;
3. la nouvelle version attend cette fermeture, renomme l'ancien dossier en « SUpCleaner.ancien », se
   copie à sa place et lance la copie. Au moindre échec, l'ancien dossier reprend sa place.

La signature (core/signature.py) est faite sur le PC de l'auteur avec une clé qui n'est pas sur GitHub : un compte
GitHub piraté ne suffit donc pas à faire installer un faux zip. Voir SECURITY.md pour les limites.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
# Sécurité (B404) : seul notre propre exécutable est lancé, par chemin complet
import subprocess  # nosec B404
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable

from supcleaner.core import signature
from supcleaner.core.log import log
from supcleaner.core.newversion import REPO, parse

INSTALL, UPDATED, FAILED = "--install-update", "--updated", "--update-failed"
NEW, OLD = ".nouveau", ".ancien"
ROOT = "SUpCleaner"                                   # dossier unique contenu dans le zip
KNOWN = {"supcleaner.exe", "supcleaner", "_internal", "license", "readme.md"}
MAX_ZIP, MAX_UNPACKED, NEEDED = 300 * 1024 ** 2, 1024 ** 3, 500 * 1024 ** 2
WAIT_S = 60


class Cancelled(Exception):
    """L'application se ferme pendant le téléchargement."""


# ------------------------------------------------------------------ Dossiers
def app_folder() -> Path | None:
    """Dossier de l'exécutable ; None quand l'application est lancée depuis les sources."""
    return Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else None


def _only_ours(folder: Path) -> bool:
    """Le dossier ne contient que nos fichiers : on peut le remplacer sans rien perdre d'autre."""
    return {p.name.lower() for p in folder.iterdir()} <= KNOWN


def _remove(folder: Path) -> None:
    """Supprime un de nos dossiers temporaires, jamais un dossier qui contient autre chose."""
    if folder.is_symlink() or getattr(folder, "is_junction", lambda: False)():
        raise ValueError(f"{folder.name} est un lien")
    if folder.is_dir():
        if not _only_ours(folder):
            raise ValueError(f"{folder.name} contient d'autres fichiers")
        shutil.rmtree(folder)


def refusal(folder: Path) -> str:
    """Raison de ne pas mettre à jour automatiquement, ou « »."""
    if not signature.public_keys():
        return "cette version ne contient pas la clé qui permet de vérifier la suivante"
    if not _only_ours(folder):
        return "le dossier de SUpCleaner contient d'autres fichiers, qui seraient déplacés avec lui"
    try:
        with tempfile.TemporaryDirectory(dir=folder.parent):
            pass
    except OSError:
        return "Windows refuse d'écrire à côté du dossier de SUpCleaner"
    if shutil.disk_usage(folder.parent).free < NEEDED:
        return "il faut au moins 500 Mo libres sur ce disque"
    return ""


# ------------------------------------------------------------------ 1. Préparer
def _open(url: str):
    if not url.startswith("https://"):
        raise ValueError("adresse non sécurisée")
    req = urllib.request.Request(url, headers={"User-Agent": "SUpCleaner"})
    # Sécurité (B310) : https vérifié ci-dessus, et de nouveau après les redirections de GitHub
    r = urllib.request.urlopen(req, timeout=30)  # nosec B310
    if not r.geturl().startswith("https://"):
        r.close()
        raise ValueError("redirection vers une adresse non sécurisée")
    return r


def _download(version: str, dest: Path, progress: Callable[[str], None], cancel: threading.Event) -> None:
    if parse(version) is None:
        raise ValueError("numéro de version invalide")
    v = version.removeprefix("v")
    url = f"https://github.com/{REPO}/releases/download/v{v}/SUpCleaner-{v}-windows.zip"
    with _open(url + ".sig") as r:
        signed = r.read(200).decode("ascii", errors="replace")
    digest, size = hashlib.sha256(), 0
    with _open(url) as r, dest.open("wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        while block := r.read(256 * 1024):
            if cancel.is_set():
                raise Cancelled
            size += len(block)
            if size > MAX_ZIP:
                raise ValueError("fichier anormalement gros")
            digest.update(block)
            f.write(block)
            if total:
                progress(f"Téléchargement : {min(100, size * 100 // total)} %")
    signature.verify(v, digest.hexdigest(), signed)       # avant toute ouverture du zip


def _unpack(archive: Path, staging: Path) -> None:
    """Décompresse SUpCleaner/... dans staging, après contrôle de chaque nom."""
    with zipfile.ZipFile(archive) as z:
        infos = z.infolist()
        for i in infos:
            parts = i.filename.rstrip("/").split("/")
            if (parts[0] != ROOT or ".." in parts or "" in parts or re.search(r'[\\:]', i.filename)
                    or (len(parts) > 1 and parts[1].lower() not in KNOWN)):
                raise ValueError("contenu inattendu dans le zip")
        if sum(i.file_size for i in infos) > MAX_UNPACKED:
            raise ValueError("contenu anormalement gros")
        with tempfile.TemporaryDirectory(dir=staging.parent) as tmp:     # même disque : simple renommage ensuite
            z.extractall(tmp)
            os.rename(Path(tmp) / ROOT, staging)


def _self_test(exe: Path) -> None:
    """La nouvelle version démarre-t-elle ? (sans fenêtre ni accès aux vrais réglages)"""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        command, folder = [str(exe), "--self-test"], exe.parent
        env = _clean_env(folder) | {"LOCALAPPDATA": tmp}
        # Sécurité (B603) : exécutable dont la signature vient d'être contrôlée, chemin complet
        code = subprocess.run(command, env=env, cwd=folder.parent, timeout=180).returncode  # nosec B603
    if code:
        raise ValueError(f"la nouvelle version ne démarre pas sur ce PC (code {code})")


def prepare(version: str, folder: Path, cancel: threading.Event, progress: Callable[[str], None]) -> Path:
    """Télécharge, contrôle et essaie la nouvelle version. Rien n'est encore changé dans folder."""
    staging = folder.with_name(folder.name + NEW)
    _remove(staging)
    try:
        with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
            archive = Path(tmp) / "nouvelle-version.zip"
            _download(version, archive, progress, cancel)
            progress("Décompression…")
            _unpack(archive, staging)
        progress("Essai de la nouvelle version…")
        _self_test(staging / Path(sys.executable).name)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)       # créé par nous à l'instant
        raise
    log.info("Mise à jour %s prête", version)
    return staging


# ------------------------------------------------------------------ 2. Passer la main
def _clean_env(folder: Path) -> dict[str, str]:
    """Environnement d'une application indépendante : sans les réglages ni les dossiers de celle-ci."""
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    own = [os.path.normcase(str(d)) for d in (app_folder(), folder) if d]
    env["PATH"] = os.pathsep.join(p for p in env.get("PATH", "").split(os.pathsep)
                                  if not any(os.path.normcase(p).startswith(o) for o in own))
    return env


def _spawn(exe: Path, *args: str) -> None:
    # Dossier de travail : le parent, car Windows refuse de renommer le dossier de travail d'un programme
    command, folder = [str(exe), *args], exe.parent
    env = _clean_env(folder)
    # Sécurité (B603) : notre exécutable, chemin complet, arguments fixes
    subprocess.Popen(command, cwd=folder.parent, env=env)  # nosec B603


def hand_over(staging: Path) -> None:
    """Lance la nouvelle version, qui attendra la fermeture de celle-ci."""
    _spawn(staging / Path(sys.executable).name, INSTALL, str(os.getpid()))


# ------------------------------------------------------------------ 3. Échanger
def _retry(action: Callable[[], object], seconds: float = 30) -> None:
    """Un antivirus peut garder un fichier ouvert quelques secondes : on insiste un peu."""
    end = time.monotonic() + seconds
    while True:
        try:
            action()
            return
        except OSError:
            if time.monotonic() >= end:
                raise
            time.sleep(0.5)


def _wait_closed(pid: int, seconds: float = WAIT_S) -> bool:
    import psutil
    end = time.monotonic() + seconds
    while psutil.pid_exists(pid):
        if time.monotonic() >= end:
            return False
        time.sleep(0.2)
    return True


def swap(staging: Path, target: Path, seconds: float = 30) -> None:
    """Remplace target par une copie de staging ; remet l'ancien dossier en place si la copie échoue."""
    old = target.with_name(target.name + OLD)
    if not _only_ours(target):
        raise ValueError("le dossier de l'application contient d'autres fichiers")
    _remove(old)
    _retry(lambda: os.rename(target, old), seconds)
    try:
        shutil.copytree(staging, target, symlinks=True)
    except BaseException:
        shutil.rmtree(target, ignore_errors=True)        # copie incomplète, créée par nous à l'instant
        _retry(lambda: os.rename(old, target), seconds)
        raise


def _reopen(exe: Path, flag: str, code: int) -> int:
    """Rouvre SUpCleaner. On essaie directement, sans demander d'abord si le fichier existe : pendant un
    contrôle antivirus, Windows peut répondre « non » pour un fichier bien présent."""
    try:
        _retry(lambda: _spawn(exe, flag))
    except OSError as e:
        log.error("SUpCleaner n'a pas pu être rouvert : %s", e)
        return 1
    return code


def install(argv: list[str]) -> int:
    """Exécuté par la nouvelle version, depuis « SUpCleaner.nouveau »."""
    staging = app_folder()
    try:
        pid = int(argv[argv.index(INSTALL) + 1])
    except (ValueError, IndexError):
        pid = 0
    # La cible se déduit de notre propre emplacement : aucun chemin n'est accepté de l'extérieur
    if staging is None or not staging.name.endswith(NEW) or pid <= 0:
        log.error("Mise à jour : lancement inattendu")
        return 1
    target = staging.with_name(staging.name.removesuffix(NEW))
    exe = target / Path(sys.executable).name
    if not _wait_closed(pid):
        log.error("Mise à jour abandonnée : l'ancienne version ne s'est pas fermée")
        return 1
    try:
        swap(staging, target)
    except (OSError, ValueError, shutil.Error) as e:
        log.error("Mise à jour impossible, ancienne version conservée : %s", e)
        return _reopen(exe, FAILED, 1)
    log.info("Mise à jour installée")
    return _reopen(exe, UPDATED, 0)


def clean_up() -> None:
    """Au démarrage normal : retire les dossiers laissés par la mise à jour précédente."""
    folder = app_folder()
    if folder is None or folder.name.endswith(NEW):
        return
    for suffix in (NEW, OLD):
        leftover = folder.with_name(folder.name + suffix)
        try:
            _retry(lambda d=leftover: _remove(d), 20)     # type: ignore[misc]
        except (OSError, ValueError) as e:
            log.info("Dossier de mise à jour non retiré : %s", type(e).__name__)
