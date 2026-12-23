"""Opérations fichiers : parcours, suppression normale et sécurisée (20)."""
from __future__ import annotations

import fnmatch
import ntpath
import os
import secrets
import stat
import sys
import time
from pathlib import Path
from typing import Iterator

CHUNK = 1024 * 1024

# Au-delà d'environ 260 caractères (MAX_PATH), les fonctions classiques de Windows échouent
# sur un chemin (« fichier introuvable ») sauf avec le préfixe étendu \\?\, qui lève la limite.
# Cas typique : les dossiers très profonds de Windows Update.
LONG_PATH = 240
_EXT = "\\\\?\\"            # préfixe \\?\
_EXT_UNC = "\\\\?\\UNC\\"   # préfixe \\?\UNC\ (partages réseau)


def long_path(p: str | Path, platform: str = sys.platform) -> str:
    """Chemin utilisable par Windows quelle que soit sa longueur (inchangé s'il est court)."""
    s = str(p)
    if platform != "win32" or s.startswith(_EXT) or len(s) < LONG_PATH:
        return s
    s = ntpath.normpath(s)   # le préfixe exige des \ et aucun « .. »
    if s.startswith("\\\\"):
        return _EXT_UNC + s[2:]
    return _EXT + s


def short_path(s: str) -> str:
    """Retire le préfixe étendu (pour l'affichage et les comparaisons)."""
    if s.startswith(_EXT_UNC):
        return "\\\\" + s[len(_EXT_UNC):]
    return s[len(_EXT):] if s.startswith(_EXT) else s


def size_of(path: Path) -> int:
    return os.stat(long_path(path)).st_size


def mtime_of(path: Path) -> float:
    return os.stat(long_path(path)).st_mtime


def iter_files(root: Path, pattern: str | list[str] = "*", recursive: bool = True,
               min_age_hours: float = 0) -> Iterator[tuple[Path, int]]:
    """Fichiers sous root correspondant au(x) motif(s), avec leur taille.

    Ne suit pas les liens symboliques ni les jonctions (évite de sortir du dossier
    et de supprimer des choses ailleurs).
    """
    if not root.exists():
        return
    if root.is_file():
        try:
            st = root.stat()
            if _old_enough(st, min_age_hours):
                yield root, st.st_size
        except OSError:
            pass
        return
    cutoff = time.time() - min_age_hours * 3600
    pats = [p.lower() for p in ([pattern] if isinstance(pattern, str) else pattern)]
    match_all = matches_all(pats)
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(long_path(current)) as it:
                for e in it:
                    try:
                        if e.is_symlink() or _is_junction(e):
                            continue
                        if e.is_dir(follow_symlinks=False):
                            if recursive:
                                stack.append(Path(short_path(e.path)))
                            continue
                        if not match_all and not any(fnmatch.fnmatch(e.name.lower(), p) for p in pats):
                            continue
                        st = e.stat(follow_symlinks=False)
                        if min_age_hours and st.st_mtime > cutoff:
                            continue
                        yield Path(short_path(e.path)), st.st_size
                    except OSError:
                        continue
        except OSError:
            continue


def _old_enough(st: os.stat_result, hours: float) -> bool:
    return not hours or st.st_mtime <= time.time() - hours * 3600


def _is_junction(e: os.DirEntry) -> bool:
    try:
        return bool(getattr(e.stat(follow_symlinks=False), "st_file_attributes", 0)
                    & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))
    except OSError:
        return False


def delete_file(path: Path, passes: int = 0) -> int:
    """Supprime un fichier ; renvoie sa taille. passes>0 = écrasement avant suppression.

    Note SSD : à cause de la répartition de l'usure, l'écrasement n'est pas garanti
    sur un SSD. C'est fiable sur disque dur, « au mieux » sur SSD.
    """
    path = Path(long_path(path))
    st = path.stat()
    size = st.st_size
    # Lien physique : le même contenu porte un autre nom ailleurs (caches de pip, uv, npm...).
    # L'écraser détruirait aussi cet autre fichier : on retire seulement ce nom.
    if passes > 0 and st.st_nlink <= 1:
        path = secure_overwrite(path, passes, size)
    try:
        path.unlink()
    except PermissionError:
        os.chmod(path, stat.S_IWRITE)  # fichier en lecture seule
        path.unlink()
    return size


def secure_overwrite(path: Path, passes: int, size: int | None = None) -> Path:
    """Écrase le contenu puis renomme le fichier ; renvoie le nouveau chemin."""
    size = path.stat().st_size if size is None else size
    if not os.access(path, os.W_OK):
        os.chmod(path, stat.S_IWRITE)
    with open(path, "r+b", buffering=0) as f:
        for p in range(passes):
            f.seek(0)
            remaining = size
            # Dernière passe en zéros (comme DoD 5220.22-M), les autres aléatoires
            zero = p == passes - 1 and passes > 1
            while remaining > 0:
                n = min(CHUNK, remaining)
                f.write(b"\0" * n if zero else secrets.token_bytes(n))
                remaining -= n
            os.fsync(f.fileno())
    # Renomme pour effacer aussi le nom d'origine dans la table du disque
    new = path.with_name(secrets.token_hex(8))
    os.replace(path, new)
    return new


def matches_all(patterns: str | list[str]) -> bool:
    pats = [patterns] if isinstance(patterns, str) else patterns
    return "*" in pats or "*.*" in pats


def remove_empty_dirs(root: Path) -> None:
    """Supprime les sous-dossiers vides (sans supprimer root lui-même).

    À réserver aux règles qui vident tout un dossier : avec un motif (« *.log »), les
    sous-dossiers vides n'ont rien à voir avec la règle et un programme peut en avoir besoin.
    """
    if not root.is_dir():
        return
    top = long_path(root)
    for dirpath, _dirs, _files in os.walk(top, topdown=False):
        if dirpath == top:
            continue
        try:
            os.rmdir(dirpath)
        except OSError:
            pass


def bin_path(path: Path) -> str:
    """Chemin absolu SANS suivre les liens : c'est le lien qu'on retire, jamais ce qu'il désigne."""
    return os.path.abspath(path)


def bin_refusal(drive_type: int) -> str:
    """Raison de refuser l'envoi à la Corbeille selon le type de lecteur (GetDriveTypeW), ou « ».

    Windows n'a pas de Corbeille sur une clé USB (2) ni sur le réseau (4) : il supprimerait
    définitivement, sans le dire, alors que SUpCleaner promet une suppression récupérable.
    """
    where = {2: "une clé USB ou une carte mémoire", 4: "un lecteur réseau"}.get(drive_type)
    return f"pas de Corbeille sur {where} : supprimez-le depuis l'Explorateur" if where else ""


def send_to_recycle_bin(path: Path) -> None:
    """Envoie un fichier ou dossier à la Corbeille (récupérable)."""
    if sys.platform != "win32":  # hors Windows (tests) : déplacement dans un dossier « corbeille »
        import shutil
        from supcleaner.core.paths import data_dir
        dest = data_dir() / "_corbeille"
        dest.mkdir(exist_ok=True)
        shutil.move(str(path), dest / f"{secrets.token_hex(4)}_{path.name}")
        return
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                    ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort),
                    ("fAnyOperationsAborted", wintypes.BOOL), ("hNameMappings", ctypes.c_void_p),
                    ("lpszProgressTitle", wintypes.LPCWSTR)]

    target = bin_path(path)
    refusal = bin_refusal(ctypes.windll.kernel32.GetDriveTypeW(os.path.splitdrive(target)[0] + "\\"))
    if refusal:
        raise OSError(refusal)
    FO_DELETE = 3
    # ALLOWUNDO | NOCONFIRMATION | SILENT | NOERRORUI | WANTNUKEWARNING (Windows prévient si l'élément
    # est trop gros pour la Corbeille, donc supprimé définitivement)
    flags = 0x40 | 0x10 | 0x04 | 0x400 | 0x4000
    op = SHFILEOPSTRUCTW(None, FO_DELETE, target + "\0", None, flags, False, None, None)
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if rc != 0 or op.fAnyOperationsAborted:
        raise OSError(f"Envoi à la Corbeille impossible (code {rc:#x})")


def write_json(path, data, indent: int | None = 1) -> None:
    """Écrit un JSON d'un coup : fichier temporaire puis remplacement atomique, jamais de fichier à moitié écrit."""
    import json
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=indent), encoding="utf-8")
    os.replace(tmp, path)
