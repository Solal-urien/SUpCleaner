"""Lancement d'un outil système long, avec sortie lue au fil de l'eau et annulation."""
from __future__ import annotations

import codecs
import subprocess  # nosec B404
import sys
import threading
from typing import Callable


AUTO_UTF16 = "auto-utf16"   # UTF-16 si la sortie en a l'allure (sfc), sinon encodage OEM


def _codec(encoding: str) -> str:
    try:
        codecs.lookup(encoding)
        return encoding
    except LookupError:   # « oem » n'existe que sous Windows
        return "utf-8"


def decode(data: bytes, encoding: str) -> str:
    return data.decode(_codec(encoding), errors="replace")


def looks_utf16(chunk: bytes) -> bool:
    """Texte UTF-16 LE en caractères latins : un octet nul sur deux (positions impaires)."""
    odd = chunk[1::2]
    return len(odd) >= 2 and odd.count(0) >= len(odd) * 0.6


class Decoder:
    """Décodage morceau par morceau : un caractère coupé entre deux morceaux reste entier."""

    def __init__(self, encoding: str):
        self.encoding = encoding
        self._dec: codecs.IncrementalDecoder | None = None
        if encoding != AUTO_UTF16:
            self._dec = codecs.getincrementaldecoder(_codec(encoding))(errors="replace")

    def __call__(self, chunk: bytes) -> str:
        if self._dec is None:
            if chunk.startswith(codecs.BOM_UTF16_LE):
                chunk = chunk[2:]
                enc = "utf-16-le"
            else:
                enc = "utf-16-le" if looks_utf16(chunk) else _codec(OEM)
            self._dec = codecs.getincrementaldecoder(enc)(errors="replace")
        return self._dec.decode(chunk)


def run_stream(args: list[str], on_text: Callable[[str], None], cancel: threading.Event | None = None,
               encoding: str = "utf-8") -> int:
    """Exécute args (chemin complet de l'outil en premier) ; on_text reçoit chaque morceau de sortie.

    Lecture par morceaux et non par lignes : certains outils (cipher) affichent leur
    progression sous forme de points, sans retour à la ligne. Si cancel est posé, le
    processus est arrêté et la fonction renvoie -1.
    """
    # Sécurité (B603) : outil système appelé par chemin complet, arguments fournis par SUpCleaner
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,  # nosec B603
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    stop = threading.Event()
    dec = Decoder(encoding)

    def watch() -> None:
        while not stop.wait(0.3):
            if cancel is not None and cancel.is_set() and proc.poll() is None:
                proc.kill()
                return
    threading.Thread(target=watch, daemon=True).start()
    try:
        # Sécurité (B101) : toujours vrai avec stdout=PIPE ; sert au contrôle de types
        assert proc.stdout is not None  # nosec B101
        while True:
            chunk = proc.stdout.read1(4096) if hasattr(proc.stdout, "read1") else proc.stdout.read(1)
            if not chunk:
                break
            text = dec(chunk)
            if text:
                on_text(text)
        code = proc.wait()
    finally:
        stop.set()
    return -1 if cancel is not None and cancel.is_set() else code


OEM = "oem" if sys.platform == "win32" else "utf-8"   # encodage des outils en ligne de commande


def run_capture(args: list[str], timeout: float = 120) -> subprocess.CompletedProcess:
    """Exécute un outil système (chemin complet en premier) et renvoie sa sortie complète."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    # Sécurité (B603) : outil système appelé par chemin complet, arguments fournis par SUpCleaner
    return subprocess.run(args, capture_output=True, timeout=timeout, creationflags=flags)  # nosec B603
