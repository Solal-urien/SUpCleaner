"""(16) Analyse du disque : taille des dossiers, répartition par type, plus gros fichiers.

Tailles « logiques » (ce que montre l'Explorateur). Ni les jonctions ni les liens
symboliques ne sont suivis, les liens physiques du dossier Windows ne sont comptés
qu'une fois, et les fichiers OneDrive « en ligne uniquement » sont mis à part car
ils n'occupent pas le disque.
"""
from __future__ import annotations

import heapq
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from supcleaner.core import fsinfo

CATEGORIES: dict[str, set[str]] = {
    "Vidéos": {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".webm", ".m4v", ".flv", ".mts", ".ts"},
    "Images": {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".heic", ".tif", ".tiff", ".raw", ".cr2",
               ".nef", ".dng", ".psd", ".svg", ".ico"},
    "Audio": {".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a", ".wma", ".opus"},
    "Documents": {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods", ".odp", ".txt",
                  ".rtf", ".md", ".csv", ".epub", ".one"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".zst", ".cab"},
    "Programmes et installeurs": {".exe", ".msi", ".msix", ".appx", ".msixbundle", ".appxbundle", ".bat", ".cmd"},
    "Images disque et machines virtuelles": {".iso", ".img", ".vhd", ".vhdx", ".vmdk", ".vdi", ".wim", ".esd"},
    "Code et développement": {".py", ".pyc", ".js", ".ts", ".java", ".c", ".cpp", ".h", ".cs", ".go", ".rs",
                              ".ipynb", ".json", ".yaml", ".yml", ".toml", ".whl", ".jar", ".r", ".rds"},
    "Bibliothèques système": {".dll", ".sys", ".mui", ".drv", ".ocx", ".cpl", ".pyd", ".so"},
    "Bases de données et journaux": {".db", ".sqlite", ".mdb", ".accdb", ".ldb", ".log", ".etl", ".evtx", ".edb"},
}
_EXT_TO_CAT = {ext: cat for cat, exts in CATEGORIES.items() for ext in exts}
OTHER = "Autres"


def category(name: str) -> str:
    return _EXT_TO_CAT.get(os.path.splitext(name)[1].lower(), OTHER)


@dataclass
class Node:
    name: str
    path: str
    size: int = 0           # total (sous-dossiers compris) après agrégation
    files: int = 0          # idem
    own_size: int = 0       # fichiers directement dans ce dossier
    own_files: int = 0
    children: dict[str, "Node"] = field(default_factory=dict)

    def sorted_children(self) -> list["Node"]:
        return sorted(self.children.values(), key=lambda n: -n.size)


@dataclass
class BigFile:
    size: int
    path: str
    mtime: float


@dataclass
class DiskReport:
    root: Node
    total: int = 0
    files: int = 0
    dirs: int = 0
    errors: int = 0
    links_skipped: int = 0
    hardlinks_merged: int = 0
    cloud_files: int = 0
    cloud_size: int = 0
    categories: dict[str, list[int]] = field(default_factory=dict)  # cat -> [taille, nombre]
    biggest: list[BigFile] = field(default_factory=list)
    duration: float = 0.0
    cancelled: bool = False


def analyze(root: str | Path, progress: Callable[[str], None] | None = None,
            cancel: threading.Event | None = None, top_n: int = 300) -> DiskReport:
    t0 = time.perf_counter()
    root = str(root)
    rep = DiskReport(root=Node(name=root, path=root))
    heap: list[tuple[int, str, float]] = []
    seen_ids: set[tuple[int, int]] = set()
    windir = os.path.normcase(os.environ.get("WINDIR", r"C:\Windows"))
    last = 0.0
    stack: list[Node] = [rep.root]
    while stack:
        if cancel is not None and cancel.is_set():
            rep.cancelled = True
            break
        node = stack.pop()
        rep.dirs += 1
        # Dans le dossier Windows, les liens physiques sont nombreux (WinSxS <-> System32)
        check_links = os.path.normcase(node.path).startswith(windir)
        try:
            it = os.scandir(node.path)
        except OSError:
            rep.errors += 1
            continue
        with it:
            for e in it:
                try:
                    if fsinfo.is_link(e):
                        rep.links_skipped += 1
                        continue
                    if e.is_dir(follow_symlinks=False):
                        child = Node(name=e.name, path=e.path)
                        node.children[e.name] = child
                        stack.append(child)
                        continue
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    rep.errors += 1
                    continue
                if fsinfo.is_cloud_only(st):
                    rep.cloud_files += 1
                    rep.cloud_size += st.st_size
                    continue
                if check_links:
                    fid = fsinfo.file_id(e.path)
                    if fid is not None:
                        if fid in seen_ids:
                            rep.hardlinks_merged += 1
                            continue
                        seen_ids.add(fid)
                size = st.st_size
                node.own_size += size
                node.own_files += 1
                cat = rep.categories.setdefault(category(e.name), [0, 0])
                cat[0] += size
                cat[1] += 1
                if len(heap) < top_n:
                    heapq.heappush(heap, (size, e.path, st.st_mtime))
                elif size > heap[0][0]:
                    heapq.heapreplace(heap, (size, e.path, st.st_mtime))
        rep.files += node.own_files
        now = time.perf_counter()
        if progress is not None and now - last > 0.25:
            last = now
            progress(f"{rep.files:,} fichiers, {rep.dirs:,} dossiers…".replace(",", " "))
    _aggregate(rep.root)
    rep.total = rep.root.size
    rep.biggest = [BigFile(s, p, m) for s, p, m in sorted(heap, reverse=True)]
    rep.duration = time.perf_counter() - t0
    return rep


def _aggregate(root: Node) -> None:
    """Additionne les tailles des sous-dossiers (parcours itératif : pas de limite de récursion)."""
    order: list[Node] = []
    stack = [root]
    while stack:
        n = stack.pop()
        order.append(n)
        stack.extend(n.children.values())
    for n in reversed(order):
        n.size = n.own_size + sum(c.size for c in n.children.values())
        n.files = n.own_files + sum(c.files for c in n.children.values())


def remove_file(rep: DiskReport, path: str, size: int) -> None:
    """Met à jour le rapport après l'envoi d'un fichier à la Corbeille."""
    rep.biggest = [b for b in rep.biggest if b.path != path]
    rep.total -= size
    rep.files -= 1
    cat = rep.categories.get(category(path))
    if cat:
        cat[0] -= size
        cat[1] -= 1
    # mise à jour des dossiers parents
    rel = os.path.relpath(os.path.dirname(path), rep.root.path)
    node = rep.root
    chain = [node]
    if rel != ".":
        for part in Path(rel).parts:
            nxt = node.children.get(part)
            if nxt is None:
                return
            node = nxt
            chain.append(node)
    chain[-1].own_size -= size
    chain[-1].own_files -= 1
    for n in chain:
        n.size -= size
        n.files -= 1
