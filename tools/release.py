"""Prépare une version à publier : crée l'exécutable, signe le zip avec la clé privée de l'auteur, dépose un brouillon.

    .venv\\Scripts\\python.exe tools\\release.py --new-key   # une seule fois : crée la clé
    .venv\\Scripts\\python.exe tools\\release.py             # à chaque version

Tout se passe sur ce PC : ni GitHub ni personne d'autre ne voit la clé privée ou son mot de passe. Le zip est
construit ici et non sur GitHub, sinon un compte piraté pourrait faire signer un zip modifié.
"""
from __future__ import annotations

import base64
import getpass
import hashlib
import subprocess  # nosec B404
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization as ser
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
import build_exe  # noqa: E402
import draft  # noqa: E402
from supcleaner import __version__  # noqa: E402
from supcleaner.core import signature  # noqa: E402
from supcleaner.core.newversion import REPO  # noqa: E402

PRIVATE = Path.home() / ".supcleaner-release" / "cle-privee.pem"
MIN_PASSWORD = 12


def public_text(key: Ed25519PrivateKey) -> str:
    raw = key.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)
    return base64.b64encode(raw).decode("ascii")


def new_key(private: Path = PRIVATE, public: Path = signature.KEYS) -> int:
    if private.exists():
        print(f"ÉCHEC : une clé existe déjà ({private}). La remplacer empêcherait de signer les prochaines versions.")
        return 1
    print("Choisis le mot de passe qui protégera la clé privée (rien ne s'affiche pendant la saisie).")
    password = getpass.getpass(f"Mot de passe ({MIN_PASSWORD} caractères au moins) : ")
    if len(password) < MIN_PASSWORD or password != getpass.getpass("Le même, encore une fois : "):
        print("ÉCHEC : mot de passe trop court, ou les deux saisies sont différentes. Rien n'a été créé.")
        return 1
    key = Ed25519PrivateKey.generate()
    private.parent.mkdir(parents=True, exist_ok=True)
    private.write_bytes(key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8,
                                          ser.BestAvailableEncryption(password.encode("utf-8"))))
    old = public.read_text(encoding="utf-8") if public.exists() else (
        "# Clés publiques acceptées pour les mises à jour (Ed25519). Elles ne sont pas secrètes.\n")
    public.write_text(f"{old.rstrip()}\n{public_text(key)}\n", encoding="utf-8")
    print(f"OK\nClé privée  : {private}\n  À copier sur une clé USB rangée ailleurs. Ne l'envoie à personne.\n"
          f"Clé publique : {public.name}, à envoyer sur GitHub avec le reste du code.")
    return 0


def load_key(private: Path = PRIVATE) -> Ed25519PrivateKey:
    """Clé privée, dont la clé publique correspondante doit être livrée dans l'application."""
    if not private.exists():
        raise ValueError("aucune clé privée sur ce PC (tools\\release.py --new-key, ou copie de secours)")
    try:
        key = ser.load_pem_private_key(private.read_bytes(), getpass.getpass("Mot de passe de la clé : ").encode("utf-8"))
    except ValueError:
        raise ValueError("mot de passe incorrect ou fichier de clé abîmé") from None
    if not isinstance(key, Ed25519PrivateKey) or base64.b64decode(public_text(key)) not in signature.public_keys():
        raise ValueError(f"cette clé ne correspond pas à {signature.KEYS.name} : l'application refuserait la version")
    return key


def sign(archive: Path, version: str, key: Ed25519PrivateKey) -> Path:
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    text = base64.b64encode(key.sign(signature.message(version, digest))).decode("ascii")
    signature.verify(version, digest, text)          # contrôlée comme le fera l'application
    out = Path(f"{archive}.sig")
    out.write_text(text + "\n", encoding="ascii")
    return out


def uncommitted() -> str:
    """Fichiers suivis par Git et modifiés depuis le dernier commit : le zip doit correspondre au code publié."""
    r = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT,  # nosec B603 B607
                       capture_output=True, encoding="utf-8")
    if r.returncode:
        raise ValueError("ce dossier n'est pas un dépôt Git")
    return r.stdout.strip()


def check_tag(version: str) -> None:
    """L'étiquette doit désigner le code présent ici, sinon la release ne correspondrait pas à l'exécutable."""
    def commit(name: str) -> str:
        r = subprocess.run(["git", "rev-parse", "--verify", "--quiet", f"{name}^{{commit}}"],  # nosec B603 B607
                           cwd=ROOT, capture_output=True, encoding="utf-8")
        return r.stdout.strip()
    tag = commit(f"refs/tags/v{version}")
    if not tag:
        raise ValueError(f"l'étiquette v{version} n'existe pas (git tag v{version}; git push origin v{version})")
    if tag != commit("HEAD"):
        raise ValueError(f"l'étiquette v{version} désigne un autre commit que le code de ce dossier")


def main(argv: list[str]) -> int:
    if "--new-key" in argv:
        return new_key()
    try:
        if changed := uncommitted():
            raise ValueError(f"des fichiers ne sont pas encore dans un commit :\n{changed}")
        check_tag(__version__)
        text = draft.notes((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), __version__)
        if message := build_exe.still_open():        # avant de demander le mot de passe
            raise ValueError(message)
        key = load_key()                             # avant la création, qui dure quelques minutes
        if code := build_exe.main():
            return code
        archive = ROOT / "dist" / f"SUpCleaner-{__version__}-windows.zip"
        sig = sign(archive, __version__, key)
    except (ValueError, FileNotFoundError) as e:
        print(f"ÉCHEC : {e}")
        return 1
    files = [archive, Path(f"{archive}.sha256"), sig]
    print("\nSigné et vérifié. Dépôt du brouillon sur GitHub…")
    try:
        url = draft.create(REPO, __version__, files, text)
        print(f"OK : brouillon créé avec les {len(files)} fichiers. À relire, puis crayon (modifier) et « Publish release » :"
              f"\n{url}")
        return 0
    except (ValueError, OSError) as e:
        print(f"Brouillon non créé : {e}.\nLa version est prête. À déposer à la main, depuis {archive.parent} :")
    for f in files:
        print(f"  {f.name}")
    print(f"Page : https://github.com/{REPO}/releases/new?tag=v{__version__}&title=v{__version__}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
