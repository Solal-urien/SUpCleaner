"""Mises à jour des logiciels (12) avec winget, le gestionnaire de paquets officiel de Microsoft.

winget connaît des milliers de logiciels (son « dépôt ») et sait, pour chacun, télécharger
l'installateur officiel de l'éditeur et vérifier son empreinte avant de l'exécuter.
« winget upgrade » liste les logiciels installés pour lesquels une version plus récente existe.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
from dataclasses import dataclass
from datetime import date
from typing import Callable

from supcleaner.core.paths import data_dir
from supcleaner.core.stream import run_capture, run_stream

COMMON = ["--accept-source-agreements", "--disable-interactivity"]
LAST_RAW = ""          # dernière sortie brute de winget (pour signaler un format non reconnu)


def winget_path() -> str:
    """Raccourci d'exécution installé avec Windows (dossier de l'utilisateur), sinon le PATH."""
    local = os.environ.get("LOCALAPPDATA", "")
    p = os.path.join(local, "Microsoft", "WindowsApps", "winget.exe")
    if local and os.path.exists(p):
        return p
    found = shutil.which("winget")
    if not found:
        raise FileNotFoundError("winget est introuvable (« Programme d'installation d'application » du Store)")
    return found


@dataclass
class Upgrade:
    name: str
    id: str
    version: str
    available: str
    source: str

    @property
    def unknown(self) -> bool:
        """winget ne lit pas la version installée : il propose la dernière sans savoir si elle est déjà là."""
        return self.version.casefold() == "unknown"


# Calendar, People et Files, ajoutées d'office avec Microsoft 365 : arrêtées par Microsoft le 16 décembre 2026
RETIRED = re.compile(r"m365companion|365 companion", re.I)
RETIRED_WHY = ("abandonnée par Microsoft depuis décembre 2026. Ne la mettez pas à jour : sélectionnez-la, puis "
               "« Désinstaller ce logiciel ».")


def retired(u: Upgrade) -> bool:
    return bool(RETIRED.search(f"{u.id} {u.name}"))


def _clean(line: str) -> str:
    """winget anime un indicateur de progression avec des retours chariot : on garde la fin de ligne."""
    return line.split("\r")[-1].rstrip()


def parse_upgrades(text: str) -> list[Upgrade]:
    """Tableau de « winget upgrade », quelle que soit la langue : on se repère à la ligne de tirets.

    Les colonnes sont alignées sur l'en-tête ; Id, versions et source ne contiennent pas d'espace,
    alors que le nom peut en contenir : on découpe selon la position des titres de colonnes.
    """
    lines = [_clean(l) for l in text.splitlines()]
    out: list[Upgrade] = []
    i = 0
    while i < len(lines):
        if re.fullmatch(r"-{10,}", lines[i].strip()) and i > 0:
            header = lines[i - 1]
            starts = [m.start() for m in re.finditer(r"\S+", header)]
            if len(starts) >= 4:
                j = i + 1
                while j < len(lines) and lines[j].strip():
                    row = lines[j]
                    cells = [row[a:b].strip() for a, b in zip(starts, starts[1:] + [None])]
                    # une vraie ligne a un identifiant sans espace, une version et une version disponible
                    # (la phrase de résumé « 3 upgrades available. » qui suit le tableau n'en a pas)
                    # et chaque colonne commence juste après un espace (sinon la ligne est décalée)
                    aligned = all(a <= 0 or a >= len(row) or row[a - 1] == " " for a in starts[1:])
                    if aligned and len(cells) >= 4 and all(cells[1:4]) and " " not in cells[1]:
                        out.append(Upgrade(cells[0].rstrip("…").strip(), cells[1], cells[2], cells[3],
                                           cells[4] if len(cells) > 4 else ""))
                    j += 1
                i = j
                continue
        i += 1
    return out


def _decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        from supcleaner.core.stream import OEM, decode as dec
        return dec(raw, OEM)


def list_upgrades() -> list[Upgrade]:
    r = run_capture([winget_path(), "upgrade", "--include-unknown", *COMMON], timeout=300)
    global LAST_RAW
    LAST_RAW = _decode(r.stdout)
    ups = parse_upgrades(LAST_RAW)
    if not ups and re.search(r"^-{10,}\s*$", LAST_RAW, re.M):
        raise ValueError("Tableau de winget non reconnu : utilisez « Copier la sortie de winget » et envoyez-la.")
    ignored = load_ignored()
    return [u for u in ups if u.id not in ignored]


def architecture(name: str) -> str | None:
    """« … (x86) » dans le nom installé : il faut demander la version 32 bits à winget.

    Sans cela, winget peut installer la version 64 bits à côté et laisser la 32 bits telle quelle
    (constaté avec les environnements .NET « (x86) »).
    """
    return "x86" if re.search(r"\(x86\)|\bx86\b|32[- ]?bits?", name, re.I) else None


def upgrade_args(pkg_id: str, arch: str | None = None, unknown: bool = False) -> list[str]:
    if not re.fullmatch(r"[\w.+\-]{2,128}", pkg_id):
        raise ValueError(f"identifiant de paquet inattendu : {pkg_id!r}")
    if arch not in (None, "x86", "x64", "arm64"):
        raise ValueError(f"architecture inattendue : {arch!r}")
    return [winget_path(), "upgrade", "--id", pkg_id, "--exact", "--silent",
            "--accept-package-agreements", *COMMON] + (["--architecture", arch] if arch else []) \
        + (["--include-unknown"] if unknown else [])      # sans cela, winget refuse un logiciel de version inconnue


def uninstall(pkg_id: str, on_text: Callable[[str], None], cancel: threading.Event | None = None) -> int:
    """Pour un logiciel que winget connaît mais qui manque dans le Désinstalleur : winget lance son désinstalleur."""
    if not re.fullmatch(r"[\w.+\-]{2,128}", pkg_id):
        raise ValueError(f"identifiant de paquet inattendu : {pkg_id!r}")
    return run_stream([winget_path(), "uninstall", "--id", pkg_id, "--exact", *COMMON], on_text, cancel)


def upgrade(pkg_id: str, on_text: Callable[[str], None], cancel: threading.Event | None = None,
            arch: str | None = None, unknown: bool = False) -> int:
    return run_stream(upgrade_args(pkg_id, arch, unknown), on_text, cancel)


# --- logiciels à ne pas mettre à jour (choix de l'utilisateur) ---------------------------
def _ignored_file():
    return data_dir() / "updates_ignored.json"


def load_ignored() -> set[str]:
    try:
        return set(json.loads(_ignored_file().read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return set()


def set_ignored(pkg_id: str, ignored: bool) -> None:
    ids = load_ignored()
    (ids.add if ignored else ids.discard)(pkg_id)
    _ignored_file().write_text(json.dumps(sorted(ids)), encoding="utf-8")


# --- versions annoncées par winget mais pas encore installables (autre langue, autre type) ---
WAIT_DAYS = 14          # nouvel essai proposé ensuite : l'éditeur a peut-être publié la bonne version


def _waiting_file():
    return data_dir() / "updates_waiting.json"


def load_waiting() -> dict[str, list]:
    """Identifiant -> [version annoncée, date de l'essai]."""
    try:
        data = json.loads(_waiting_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, list) and len(v) == 2} if isinstance(data, dict) else {}


def note_result(u: Upgrade, code: int, text: str, today: date | None = None) -> None:
    """Retient qu'une version annoncée n'a pas pu être installée ; l'oublie dès qu'elle l'est."""
    data = load_waiting()
    if chosen_version(u, code, text) or _hr(code) == NOT_APPLICABLE:
        data[u.id] = [u.available, (today or date.today()).isoformat()]
    elif u.id in data and code in (0, 1641, 3010):
        del data[u.id]
    else:
        return
    _waiting_file().write_text(json.dumps(data), encoding="utf-8")


def waiting(u: Upgrade, data: dict[str, list], today: date | None = None) -> bool:
    """La version annoncée a déjà été essayée il y a peu, et winget n'avait rien à installer."""
    known = data.get(u.id)
    if not known or known[0] != u.available:
        return False
    try:
        return ((today or date.today()) - date.fromisoformat(known[1])).days < WAIT_DAYS
    except (TypeError, ValueError):
        return False


def _hr(code: int) -> int:
    """Code d'erreur Windows (HRESULT, noté en hexadécimal) tel que le reçoit Python (entier signé)."""
    return code - (1 << 32) if code >= 1 << 31 else code


NOT_APPLICABLE = _hr(0x8A15002B)
# Codes de sortie de winget les plus courants (documentation de winget, APPINSTALLER_CLI_ERROR_*)
EXIT = {0: "mis à jour", NOT_APPLICABLE: "winget n'a trouvé aucune mise à jour applicable",
        _hr(0x8A150050): "version installée inconnue : non mis à jour", _hr(0x8A150014): "paquet introuvable",
        _hr(0x8A150006): "l'installateur du logiciel a échoué ou a été annulé",
        _hr(0x8A150101): "le logiciel est ouvert : fermez-le puis réessayez",
        _hr(0x8A150102): "une autre installation est en cours",
        _hr(0x8A150109): "redémarrage nécessaire pour terminer",
        1641: "terminé, redémarrage lancé", 3010: "terminé, redémarrage nécessaire", -1: "annulé"}


def chosen_version(u: Upgrade, code: int, text: str) -> str:
    """Version réellement installée par winget si ce n'est pas celle qu'il annonçait, sinon vide."""
    m = re.search(rf"\[{re.escape(u.id)}\] Version (.+?)\s*$", text, re.M)
    return m[1] if code == 0 and m and m[1] != u.available else ""


def outcome(u: Upgrade, code: int, text: str) -> str:
    """Résultat en clair. text : ce que winget a affiché, où figurent la version choisie et le code de l'installateur."""
    if re.search(r":\s*1602\s*$", text, re.M):       # code de Windows Installer : arrêté par l'utilisateur
        return "installation annulée"
    if other := chosen_version(u, code, text):
        return (f"mis à jour en {other} seulement : la {u.available} n'est pas encore proposée pour la langue ou le type "
                "de ce logiciel")
    return explain(code)


def explain(code: int) -> str:
    code = _hr(code)          # Windows renvoie le code sans signe
    return EXIT.get(code, f"échec (code {code})")
