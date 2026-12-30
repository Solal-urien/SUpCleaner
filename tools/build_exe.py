"""Crée SUpCleaner.exe, vérifie qu'il démarre, puis prépare le zip à distribuer.

    .venv\\Scripts\\python.exe tools\\build_exe.py

Résultat dans dist\\ : le dossier SUpCleaner, SUpCleaner-<version>-windows.zip et son empreinte SHA-256
(un fichier modifié d'un seul octet a une autre empreinte : chacun peut vérifier son téléchargement).
PyInstaller ne fabrique un programme que pour le système où il tourne : à lancer sous Windows.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess  # nosec B404
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from supcleaner import __version__  # noqa: E402
from supcleaner.core import signature  # noqa: E402

VERSION_FILE = """VSVersionInfo(
  ffi=FixedFileInfo(filevers={t}, prodvers={t}),
  kids=[StringFileInfo([StringTable('040C04B0', [
      StringStruct('FileDescription', 'SUpCleaner : nettoyage et optimisation de Windows'),
      StringStruct('FileVersion', '{v}'), StringStruct('ProductName', 'SUpCleaner'),
      StringStruct('ProductVersion', '{v}'), StringStruct('OriginalFilename', 'SUpCleaner.exe'),
      StringStruct('LegalCopyright', 'Licence MIT')])]),
    VarFileInfo([VarStruct('Translation', [0x040C, 1200])])])
"""


def version_text(version: str) -> str:
    """Propriétés affichées par Windows (clic droit sur l'exe > Propriétés > Détails)."""
    numbers = tuple([int(x) for x in version.split(".")] + [0] * 4)[:4]
    return VERSION_FILE.format(t=numbers, v=version)


def locked_file(folder: Path) -> Path | None:
    """Premier programme du dossier que Windows refuse d'ouvrir en écriture : il est en cours d'utilisation."""
    for p in sorted(folder.rglob("*")):
        if p.suffix.lower() in (".exe", ".pyd", ".dll"):
            try:
                with p.open("r+b"):
                    pass
            except PermissionError:
                return p
    return None


def still_open() -> str:
    """Message si l'exécutable précédent est en cours d'utilisation, sinon vide."""
    busy = locked_file(ROOT / "dist" / "SUpCleaner")
    return (f"l'exécutable précédent est encore ouvert ({busy.name} est verrouillé).\n"
            "Ferme SUpCleaner, ou termine « SUpCleaner » dans le Gestionnaire des tâches (Ctrl+Maj+Échap), "
            "puis relance cette commande." if busy else "")


def main() -> int:
    print(f"SUpCleaner {__version__}, Python {sys.version.split()[0]}")
    build, dist = ROOT / "build", ROOT / "dist"
    if message := still_open():                   # vérifié avant de toucher à quoi que ce soit
        print(f"ÉCHEC : {message}")
        return 1
    build.mkdir(exist_ok=True)
    (build / "version.txt").write_text(version_text(__version__), encoding="utf-8")

    if not signature.public_keys():
        print("Attention : aucune clé publique (tools/release.py --new-key). Cet exécutable fonctionne, mais ne "
              "pourra pas se mettre à jour en un clic.")

    print("1/3 Création de l'exécutable (une à trois minutes)…", flush=True)
    r = subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN",  # nosec B603
                        str(ROOT / "SUpCleaner.spec")], cwd=ROOT)
    if r.returncode:
        print("ÉCHEC : PyInstaller n'a pas terminé (message ci-dessus).")
        return 1

    print("2/3 Autotest de l'exécutable…", flush=True)
    folder = dist / "SUpCleaner"
    exe = folder / ("SUpCleaner.exe" if os.name == "nt" else "SUpCleaner")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:   # sans toucher aux vrais réglages
        env = dict(os.environ, LOCALAPPDATA=tmp)
        code = subprocess.run([str(exe), "--self-test"], env=env, timeout=120).returncode  # nosec B603
        journal = Path(tmp) / "SUpCleaner" / "supcleaner.log"
        if code:
            print(f"ÉCHEC de l'autotest (code {code}).")
            print(journal.read_text(encoding="utf-8") if journal.exists() else "Aucun journal.")
            return 1

    print("3/3 Zip et empreinte…", flush=True)
    for name in ("LICENSE", "README.md"):
        shutil.copy2(ROOT / name, folder / name)
    archive = Path(shutil.make_archive(str(dist / f"SUpCleaner-{__version__}-windows"), "zip", dist, "SUpCleaner"))
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    Path(f"{archive}.sha256").write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
    print(f"OK : {archive} ({archive.stat().st_size / 1024 ** 2:.0f} Mo)\nSHA-256 : {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
