"""(17) Recherche de doublons.

Trois étapes, de la moins coûteuse à la plus sûre :
1. même taille (les fichiers de 0 octet ne sont JAMAIS considérés comme doublons) ;
2. même empreinte partielle (début et fin du fichier) ;
3. même empreinte complète (BLAKE2b).

Précautions : jonctions et liens non suivis, liens physiques vers un même fichier fusionnés
(ce ne sont pas des copies), fichiers OneDrive « en ligne uniquement » ignorés (les lire
les téléchargerait), et au moins un exemplaire de chaque groupe est toujours conservé.
"""
from __future__ import annotations

import hashlib
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from supcleaner.core import fs, fsinfo

CHUNK = 1024 * 1024
PARTIAL = 64 * 1024

# Dossiers ignorés par défaut : système, données d'applications, environnements de développement.
# Supprimer un « doublon » dans un .git ou un .venv casserait le projet.
SKIP_DIRS = {"windows", "program files", "program files (x86)", "programdata", "appdata", "$recycle.bin",
             "system volume information", ".git", ".svn", ".hg", ".venv", "venv", "env", "node_modules",
             "__pycache__", "site-packages", ".tox", ".idea", ".vscode"}


@dataclass
class FileRef:
    path: str
    size: int
    mtime: float


@dataclass
class DupGroup:
    size: int
    digest: str
    files: list[FileRef] = field(default_factory=list)
    nfiles: int = 1          # mode dossiers : nombre de fichiers dans chaque copie

    @property
    def wasted(self) -> int:
        return self.size * (len(self.files) - 1)


@dataclass
class DupStats:
    scanned: int = 0
    candidates: int = 0
    hashed_bytes: int = 0
    skipped_small: int = 0
    skipped_empty: int = 0
    skipped_cloud: int = 0
    skipped_dirs: int = 0
    hardlinks: int = 0
    errors: int = 0
    duration: float = 0.0
    cancelled: bool = False


def default_roots() -> list[str]:
    home = Path(os.environ.get("USERPROFILE", str(Path.home())))
    names = ["Documents", "Pictures", "Downloads", "Desktop", "Videos", "Music"]
    out = [home / n for n in names]
    od = home / "OneDrive"
    out += [od / n for n in ("Documents", "Pictures", "Desktop", "Images", "Bureau")]
    return [str(p) for p in out if p.is_dir()]


def _hash(path: str, partial: bool, stats: DupStats, cancel: threading.Event | None) -> str | None:
    h = hashlib.blake2b(digest_size=20)
    try:
        with open(path, "rb") as f:
            if partial:
                head = f.read(PARTIAL)
                h.update(head)
                stats.hashed_bytes += len(head)
                size = os.fstat(f.fileno()).st_size
                if size > 2 * PARTIAL:
                    f.seek(-PARTIAL, os.SEEK_END)
                    tail = f.read(PARTIAL)
                    h.update(tail)
                    stats.hashed_bytes += len(tail)
            else:
                while chunk := f.read(CHUNK):
                    if cancel is not None and cancel.is_set():
                        return None
                    h.update(chunk)
                    stats.hashed_bytes += len(chunk)
    except OSError:
        stats.errors += 1
        return None
    return h.hexdigest()


def _walk(roots: list[str], min_size: int, skip_dev: bool, stats: DupStats,
          cancel: threading.Event | None, progress) -> dict[int, list[FileRef]]:
    by_size: dict[int, list[FileRef]] = {}
    seen_roots: set[str] = set()
    last = 0.0
    for root in roots:
        stack = [root]
        while stack:
            if cancel is not None and cancel.is_set():
                stats.cancelled = True
                return by_size
            d = stack.pop()
            key = os.path.normcase(os.path.realpath(d))
            if key in seen_roots:   # racines imbriquées ou lien vers un dossier déjà vu : pas deux fois
                continue
            seen_roots.add(key)
            try:
                it = os.scandir(d)
            except OSError:
                stats.errors += 1
                continue
            with it:
                entries = sorted(it, key=lambda x: x.name)  # ordre reproductible
            for e in entries:
                try:
                    if fsinfo.is_link(e):
                        continue
                    if e.is_dir(follow_symlinks=False):
                        if skip_dev and e.name.lower() in SKIP_DIRS:
                            stats.skipped_dirs += 1
                        else:
                            stack.append(e.path)
                        continue
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    stats.errors += 1
                    continue
                stats.scanned += 1
                if st.st_size == 0:
                    stats.skipped_empty += 1
                    continue
                if st.st_size < min_size:
                    stats.skipped_small += 1
                    continue
                if fsinfo.is_cloud_only(st):
                    stats.skipped_cloud += 1
                    continue
                by_size.setdefault(st.st_size, []).append(FileRef(e.path, st.st_size, st.st_mtime))
            now = time.perf_counter()
            if progress is not None and now - last > 0.25:
                last = now
                progress(f"Parcours : {stats.scanned:,} fichiers…".replace(",", " "))
    return by_size


def _merge_hardlinks(files: list[FileRef], stats: DupStats) -> list[FileRef]:
    """Deux chemins vers le même fichier physique ne sont pas des copies : on n'en garde qu'un."""
    seen: dict[tuple[int, int], FileRef] = {}
    out = []
    for f in files:
        fid = fsinfo.file_id(f.path)
        if fid is not None and fid in seen:
            stats.hardlinks += 1
            continue
        if fid is not None:
            seen[fid] = f
        out.append(f)
    return out


def find(roots: list[str], min_size: int = 1, skip_dev: bool = True,
         progress: Callable[[str], None] | None = None,
         cancel: threading.Event | None = None) -> tuple[list[DupGroup], DupStats]:
    t0 = time.perf_counter()
    stats = DupStats()
    min_size = max(1, min_size)  # 0 octet : jamais
    by_size = _walk(roots, min_size, skip_dev, stats, cancel, progress)
    groups: list[DupGroup] = []
    candidates = [fl for fl in by_size.values() if len(fl) > 1]
    stats.candidates = sum(len(fl) for fl in candidates)
    done = 0
    for files in sorted(candidates, key=lambda fl: -fl[0].size):
        if cancel is not None and cancel.is_set():
            stats.cancelled = True
            break
        files = _merge_hardlinks(files, stats)
        if len(files) < 2:
            continue
        size = files[0].size
        partial: dict[str, list[FileRef]] = {}
        for f in files:
            dg = _hash(f.path, True, stats, cancel)
            if dg is not None:
                partial.setdefault(dg, []).append(f)
        for dg, same_ends in partial.items():
            if len(same_ends) < 2:
                continue
            if size <= PARTIAL:  # la première lecture a couvert tout le fichier
                groups.append(DupGroup(size, dg, same_ends))
                continue
            full: dict[str, list[FileRef]] = {}
            for f in same_ends:
                dg2 = _hash(f.path, False, stats, cancel)
                if dg2 is not None:
                    full.setdefault(dg2, []).append(f)
            groups += [DupGroup(size, d, b) for d, b in full.items() if len(b) > 1]
        done += 1
        if progress is not None and done % 20 == 0:
            progress(f"Comparaison : {done}/{len(candidates)} groupes de même taille…")
    groups.sort(key=lambda g: -g.wasted)
    stats.duration = time.perf_counter() - t0
    return groups, stats


# ---------------------------------------------------------------------------
# Sélection et suppression
# ---------------------------------------------------------------------------
def auto_select(group: DupGroup, keep: str = "oldest", prefer_dir: str = "") -> list[FileRef]:
    """Renvoie les fichiers à supprimer en en gardant exactement un.

    keep : « oldest » (le plus ancien), « newest », « shortest » (chemin le plus court),
    ou « dir » (celui qui se trouve dans prefer_dir, sinon le plus ancien).
    """
    files = list(group.files)
    if keep == "newest":
        kept = max(files, key=lambda f: f.mtime)
    elif keep == "shortest":
        kept = min(files, key=lambda f: (len(f.path), f.path))
    elif keep == "dir" and prefer_dir:
        pd = os.path.normcase(os.path.abspath(prefer_dir))
        inside = [f for f in files if os.path.normcase(f.path).startswith(pd + os.sep)]
        kept = min(inside or files, key=lambda f: f.mtime)
    else:
        kept = min(files, key=lambda f: f.mtime)
    return [f for f in files if f is not kept]


def check_selection(groups: list[DupGroup], selected: set[str]) -> list[str]:
    """Groupes où TOUS les exemplaires seraient supprimés (interdit) : renvoie leurs noms."""
    bad = []
    for g in groups:
        if all(f.path in selected for f in g.files):
            bad.append(os.path.basename(g.files[0].path))
    return bad


def _unchanged(f: FileRef) -> bool:
    try:
        st = os.stat(f.path)
    except OSError:
        return False
    return st.st_size == f.size and abs(st.st_mtime - f.mtime) <= 2


def delete(groups: list[DupGroup], selected: set[str]) -> tuple[int, int, list[str]]:
    """Envoie la sélection à la Corbeille. Renvoie (fichiers, octets, erreurs).

    Refuse tout si un groupe perdrait tous ses exemplaires. Chaque fichier est revérifié
    (taille et date inchangées depuis l'analyse) juste avant la suppression, ainsi que la
    présence d'au moins une copie gardée : elle a pu être supprimée ou modifiée entre-temps.
    """
    bad = check_selection(groups, selected)
    if bad:
        raise ValueError("Au moins un exemplaire doit être gardé pour : " + ", ".join(bad[:5]))
    n = freed = 0
    errors: list[str] = []
    for g in groups:
        chosen = [f for f in g.files if f.path in selected]
        if chosen and not any(_unchanged(f) for f in g.files if f.path not in selected):
            errors += [f"{f.path} : la copie à garder a disparu ou changé, ignoré" for f in chosen]
            continue
        for f in chosen:
            try:
                if not _unchanged(f):
                    errors.append(f"{f.path} : modifié depuis l'analyse, ignoré")
                    continue
                fs.send_to_recycle_bin(Path(f.path))
                g.files.remove(f)
                n += 1
                freed += f.size
            except OSError as e:
                errors.append(f"{f.path} : {e}")
    return n, freed, errors


# ---------------------------------------------------------------------------
# Dossiers entiers en double
# ---------------------------------------------------------------------------
@dataclass
class _Dir:
    path: str
    parent: "_Dir | None"
    files: list[tuple[str, int, float]] = field(default_factory=list)   # nom, taille, date
    subdirs: list["_Dir"] = field(default_factory=list)
    size: int = 0
    nfiles: int = 0
    mtime: float = 0.0
    shape: str = ""          # signature de structure (noms + tailles, sans lire le contenu)
    incomplete: bool = False  # une partie n'a pas pu être comparée : jamais proposé


def _scan_tree(roots: list[str], skip_dev: bool, stats: DupStats, cancel, progress) -> list[_Dir]:
    """Arborescence complète des racines (sans suivre liens ni jonctions)."""
    tops: list[_Dir] = []
    seen: set[str] = set()
    last = 0.0
    for root in roots:
        key = os.path.normcase(os.path.realpath(root))
        if key in seen:
            continue
        top = _Dir(root, None)
        tops.append(top)
        stack = [top]
        while stack:
            if cancel is not None and cancel.is_set():
                stats.cancelled = True
                return tops
            d = stack.pop()
            seen.add(os.path.normcase(os.path.realpath(d.path)))
            try:
                with os.scandir(d.path) as it:
                    entries = sorted(it, key=lambda x: x.name)
            except OSError:
                stats.errors += 1
                d.incomplete = True
                continue
            for e in entries:
                try:
                    if fsinfo.is_link(e):
                        d.incomplete = True   # contenu ailleurs, non comparé
                        continue
                    if e.is_dir(follow_symlinks=False):
                        if skip_dev and e.name.lower() in SKIP_DIRS:
                            stats.skipped_dirs += 1
                            d.incomplete = True  # ex. deux .git différents : copies NON identiques
                            continue
                        if os.path.normcase(os.path.realpath(e.path)) in seen:
                            d.incomplete = True
                            continue
                        sub = _Dir(e.path, d)
                        d.subdirs.append(sub)
                        stack.append(sub)
                        continue
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    stats.errors += 1
                    d.incomplete = True
                    continue
                stats.scanned += 1
                if fsinfo.is_cloud_only(st):
                    stats.skipped_cloud += 1
                    d.incomplete = True
                    continue
                d.files.append((e.name, st.st_size, st.st_mtime))
            now = time.perf_counter()
            if progress is not None and now - last > 0.25:
                last = now
                progress(f"Parcours : {stats.scanned:,} fichiers…".replace(",", " "))
    return tops


def _all_dirs(tops: list[_Dir]) -> list[_Dir]:
    out, stack = [], list(tops)
    while stack:
        d = stack.pop()
        out.append(d)
        stack.extend(d.subdirs)
    return out


def _shapes(dirs: list[_Dir]) -> None:
    """Signature de structure calculée de bas en haut (les enfants avant les parents)."""
    for d in sorted(dirs, key=lambda x: -x.path.count(os.sep)):
        h = hashlib.blake2b(digest_size=16)
        d.size = sum(s for _, s, _ in d.files)
        d.nfiles = len(d.files)
        d.mtime = max([m for _, _, m in d.files] + [0.0])
        for name, size, _ in d.files:
            h.update(f"f\0{name}\0{size}\n".encode("utf-8", "surrogatepass"))
        for sub in sorted(d.subdirs, key=lambda x: os.path.basename(x.path)):
            d.incomplete = d.incomplete or sub.incomplete
            d.size += sub.size
            d.nfiles += sub.nfiles
            d.mtime = max(d.mtime, sub.mtime)
            h.update(f"d\0{os.path.basename(sub.path)}\0{sub.shape}\n".encode("utf-8", "surrogatepass"))
        d.shape = h.hexdigest()


def _content_digest(d: _Dir, stats: DupStats, cancel) -> str | None:
    """Empreinte du contenu complet (chemin relatif + empreinte de chaque fichier)."""
    h = hashlib.blake2b(digest_size=20)
    stack = [(d, "")]
    items: list[tuple[str, str]] = []
    while stack:
        cur, rel = stack.pop()
        for name, size, _ in cur.files:
            fd = "vide"
            if size > 0:
                digest = _hash(os.path.join(cur.path, name), False, stats, cancel)
                if digest is None:
                    return None
                fd = digest
            items.append((f"{rel}{name}", fd))
        for sub in cur.subdirs:
            stack.append((sub, f"{rel}{os.path.basename(sub.path)}/"))
    for rel, fd in sorted(items):
        h.update(f"{rel}\0{fd}\n".encode("utf-8", "surrogatepass"))
    return h.hexdigest()


def find_folders(roots: list[str], min_size: int = 1, skip_dev: bool = True,
                 progress: Callable[[str], None] | None = None,
                 cancel: threading.Event | None = None) -> tuple[list[DupGroup], DupStats]:
    """Dossiers dont tout le contenu (noms, arborescence, octets) est identique.

    Le nom du dossier lui-même n'est pas comparé (« Photos » et « Photos - Copie »).
    Seuls les dossiers « les plus hauts » sont gardés : pas les sous-dossiers d'une copie.
    """
    t0 = time.perf_counter()
    stats = DupStats()
    min_size = max(1, min_size)
    tops = _scan_tree(roots, skip_dev, stats, cancel, progress)
    dirs = _all_dirs(tops)
    _shapes(dirs)
    by_shape: dict[str, list[_Dir]] = {}
    for d in dirs:
        if d.parent is None or d.size < min_size or d.nfiles == 0 or d.incomplete:
            continue  # ni racines, ni dossiers vides, trop petits ou incomplètement comparés
        by_shape.setdefault(d.shape, []).append(d)
    confirmed: list[list[_Dir]] = []
    candidates = [g for g in by_shape.values() if len(g) > 1]
    stats.candidates = sum(len(g) for g in candidates)
    # les plus gros d'abord : leurs sous-dossiers seront écartés sans être relus
    covered: set[int] = set()
    # parents avant enfants à taille égale (profondeur croissante)
    order = sorted(candidates, key=lambda g: (-g[0].size, g[0].path.count(os.sep)))
    for i, g in enumerate(order):
        if cancel is not None and cancel.is_set():
            stats.cancelled = True
            break
        g = [d for d in g if not _has_ancestor_in(d, covered)]
        if len(g) < 2:
            continue
        buckets: dict[str, list[_Dir]] = {}
        for d in g:
            dg = _content_digest(d, stats, cancel)
            if dg is not None:
                buckets.setdefault(dg, []).append(d)
        for same in buckets.values():
            if len(same) > 1:
                confirmed.append(same)
                covered.update(id(d) for d in same)
        if progress is not None and i % 10 == 0:
            progress(f"Vérification du contenu : {i}/{len(candidates)} groupes…")
    groups = [DupGroup(same[0].size, same[0].shape, [FileRef(d.path, d.size, d.mtime) for d in same],
                       nfiles=same[0].nfiles) for same in confirmed]
    groups.sort(key=lambda grp: -grp.wasted)
    stats.duration = time.perf_counter() - t0
    return groups, stats


def _has_ancestor_in(d: _Dir, covered: set[int]) -> bool:
    p = d.parent
    while p is not None:
        if id(p) in covered:
            return True
        p = p.parent
    return False


def folder_size(path: str) -> tuple[int, int]:
    """(taille totale, nombre de fichiers) d'un dossier, pour revérifier avant suppression."""
    total = n = 0
    stack = [path]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                entries = list(it)
        except OSError:
            continue
        for e in entries:
            try:
                if fsinfo.is_link(e):
                    continue
                if e.is_dir(follow_symlinks=False):
                    stack.append(e.path)
                else:
                    total += e.stat(follow_symlinks=False).st_size
                    n += 1
            except OSError:
                pass
    return total, n


def delete_folders(groups: list[DupGroup], selected: set[str]) -> tuple[int, int, list[str]]:
    """Envoie des dossiers en double à la Corbeille, en gardant au moins une copie par groupe.

    Chaque dossier est revérifié (taille totale et nombre de fichiers inchangés).
    """
    bad = check_selection(groups, selected)
    if bad:
        raise ValueError("Au moins une copie doit être gardée pour : " + ", ".join(bad[:5]))
    n = freed = 0
    errors: list[str] = []
    for g in groups:
        chosen = [f for f in g.files if f.path in selected]
        if chosen and not any(folder_size(f.path) == (f.size, g.nfiles) for f in g.files
                              if f.path not in selected):
            errors += [f"{f.path} : la copie à garder a disparu ou changé, ignoré" for f in chosen]
            continue
        for f in chosen:
            if folder_size(f.path) != (f.size, g.nfiles):
                errors.append(f"{f.path} : modifié depuis l'analyse, ignoré")
                continue
            try:
                fs.send_to_recycle_bin(Path(f.path))
                g.files.remove(f)
                n += 1
                freed += f.size
            except OSError as e:
                errors.append(f"{f.path} : {e}")
    return n, freed, errors
