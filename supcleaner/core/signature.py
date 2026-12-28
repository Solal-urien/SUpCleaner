"""Signature des versions : prouve qu'un zip vient bien de l'auteur, même si le compte GitHub est piraté.

Ed25519 fonctionne avec deux clés liées. La clé privée signe ; elle reste sur le PC de l'auteur, protégée par un
mot de passe (tools/release.py). La clé publique vérifie ; elle est livrée dans l'application et peut être connue
de tous. Un pirate peut remplacer les fichiers publiés sur GitHub, pas fabriquer une signature.

Le numéro de version fait partie du texte signé : un ancien zip, authentique mais avec une faille connue, ne peut
pas être présenté comme une version récente.
"""
from __future__ import annotations

import base64
import binascii
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

KEYS = Path(__file__).resolve().parents[1] / "assets" / "release-keys.txt"


def message(version: str, sha256: str) -> bytes:
    """Texte signé. L'empreinte SHA-256 représente le zip : un octet changé donne une autre empreinte."""
    return f"SUpCleaner\n{version.removeprefix('v')}\n{sha256.lower()}\n".encode("ascii")


def _decode(text: str, size: int) -> bytes:
    try:
        raw = base64.b64decode(text.strip(), validate=True)
    except (binascii.Error, ValueError):
        raw = b""
    if len(raw) != size:
        raise ValueError("signature ou clé illisible")
    return raw


def public_keys(path: Path | None = None) -> list[bytes]:
    """Clés acceptées, une par ligne. Plusieurs lignes permettent de passer d'une clé à la suivante."""
    try:
        lines = (path or KEYS).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    return [_decode(line, 32) for line in lines if line.strip() and not line.startswith("#")]


def verify(version: str, sha256: str, signature: str, keys: list[bytes] | None = None) -> None:
    """Ne fait rien si la signature est bonne, lève ValueError dans tous les autres cas."""
    raw = _decode(signature, 64)
    for key in public_keys() if keys is None else keys:
        try:
            Ed25519PublicKey.from_public_bytes(key).verify(raw, message(version, sha256))
            return
        except InvalidSignature:
            continue
    raise ValueError("signature non valable : le fichier est abîmé ou ne vient pas de l'auteur")


def works() -> bool:
    """Autotest de l'exécutable : la vérification accepte l'exemple officiel (RFC 8032) et refuse le reste."""
    key = bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
    good = bytes.fromhex("e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bac"
                         "c61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b")
    public = Ed25519PublicKey.from_public_bytes(key)
    public.verify(good, b"")
    try:
        public.verify(good, b"x")
    except InvalidSignature:
        return True
    return False
