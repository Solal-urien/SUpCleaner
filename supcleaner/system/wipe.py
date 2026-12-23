"""Effacement de l'espace libre d'un volume (19), avec l'outil officiel cipher /w.

Supprimer un fichier ne fait que libérer sa place : son contenu reste sur le disque jusqu'à
être recouvert, et un logiciel de récupération peut le retrouver. « cipher /w » écrit dans
tout l'espace libre trois passes (des 0, des 1 puis des valeurs aléatoires), ce qui rend
irrécupérables les fichiers déjà supprimés. Les fichiers existants ne sont pas touchés.

Sur un SSD, c'est déconseillé : le contrôleur du SSD répartit les écritures sur d'autres
cellules (« répartition de l'usure »), donc l'effacement n'atteint pas forcément les
anciennes, tout en usant le disque. Sur un SSD, TRIM fait déjà effacer les blocs libérés.
"""
from __future__ import annotations

import os
import re
import shutil
import threading
from typing import Callable

from supcleaner.core.stream import OEM, run_stream
from supcleaner.core.sysbin import CIPHER
from supcleaner.system.disks import Volume

PASSES = ("0x00", "0xFF", "aléatoire")


def args_for(letter: str) -> list[str]:
    if not re.fullmatch(r"[A-Za-z]", letter):
        raise ValueError("lettre de lecteur invalide")
    return [CIPHER, f"/w:{letter.upper()}:\\"]


def passe(text: str) -> int | None:
    """Numéro de passe (1 à 3) annoncé dans un morceau de sortie de cipher, quelle que soit la langue."""
    found = None
    for line in text.splitlines():
        low = line.lower()
        if "0x00" in low:
            found = 1
        elif "0xff" in low:
            found = 2
        elif ("random" in low or "aléatoire" in low or "aleatoire" in low) and len(low) < 120:
            found = 3
    return found


def warning_for(v: Volume) -> str:
    if v.media == "SSD":
        return ("Ce volume est sur un SSD : l'effacement de l'espace libre y est peu efficace (le SSD écrit "
                "ailleurs que sur les anciennes cellules) et ajoute de l'usure. TRIM, déjà actif sous "
                "Windows, fait effacer les blocs libérés par le SSD lui-même.")
    if not v.media:
        return "Type de disque inconnu : si c'est un SSD ou une clé USB, l'effacement sera peu efficace."
    return ""


def wipe_free_space(v: Volume, on_progress: Callable[[str], None],
                    cancel: threading.Event | None = None) -> int:
    """Lance cipher /w sur le volume ; on_progress reçoit des messages lisibles. Renvoie le code de sortie."""
    state = {"current": 0}

    def on_text(t: str) -> None:
        p = passe(t)
        if p and p != state["current"]:
            state["current"] = p
            on_progress(f"Passe {p} sur 3 (écriture {PASSES[p - 1]})…")
    on_progress("Préparation…")
    code = run_stream(args_for(v.letter), on_text, cancel, encoding=OEM)
    if code == -1:
        # cipher interrompu : il laisse son dossier de remplissage à la racine du volume
        tmp = os.path.join(f"{v.letter}:\\", "EFSTMPWP")
        if os.path.isdir(tmp):
            shutil.rmtree(tmp, ignore_errors=True)
    return code
