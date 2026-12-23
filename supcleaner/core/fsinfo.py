"""Attributs de fichiers Windows utiles à l'analyse du disque et aux doublons."""
from __future__ import annotations

import os

OFFLINE = 0x1000                       # FILE_ATTRIBUTE_OFFLINE
RECALL_ON_OPEN = 0x40000               # FILE_ATTRIBUTE_RECALL_ON_OPEN
RECALL_ON_DATA_ACCESS = 0x400000       # FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS (OneDrive « en ligne »)
CLOUD_ONLY = OFFLINE | RECALL_ON_OPEN | RECALL_ON_DATA_ACCESS


def attrs(st: os.stat_result) -> int:
    return getattr(st, "st_file_attributes", 0) or 0


def is_link(entry: os.DirEntry) -> bool:
    """Lien symbolique ou jonction : ne pas suivre (sinon double comptage, voire boucle)."""
    # Les dossiers OneDrive sont aussi des « points d'analyse » : on ne vise que les vraies
    # jonctions (is_junction, Python 3.12+) et les liens symboliques.
    try:
        return entry.is_symlink() or entry.is_junction()
    except OSError:
        return True


def is_cloud_only(st: os.stat_result) -> bool:
    """Fichier OneDrive « disponible en ligne uniquement » : pas sur le disque, et le lire le télécharge."""
    return bool(attrs(st) & CLOUD_ONLY)


def file_id(path: str) -> tuple[int, int] | None:
    """(volume, numéro de fichier) : identique pour deux liens physiques vers le même fichier.

    Sous Windows, os.scandir ne fournit pas ce numéro : il faut un os.stat complet (plus lent),
    réservé donc aux fichiers où c'est utile.
    """
    try:
        st = os.stat(path)
    except OSError:
        return None
    if not st.st_ino:
        return None
    return st.st_dev, st.st_ino
