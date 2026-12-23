# Recette de PyInstaller (lancée par tools/build_exe.py).
# Mode « dossier » (COLLECT) et non « fichier unique » : un exe unique se décompresse à chaque lancement
# dans %TEMP%, un dossier que SUpCleaner nettoie et où un autre programme pourrait glisser une DLL alors
# que SUpCleaner tourne en administrateur. Le dossier démarre aussi plus vite et déclenche moins d'antivirus.
from pathlib import Path

ROOT = Path(SPECPATH)

a = Analysis(
    [str(ROOT / "run.py")],
    pathex=[str(ROOT)],
    datas=[
        (str(ROOT / "supcleaner" / "cleaning" / "rules" / "*.yaml"), "supcleaner/cleaning/rules"),
        (str(ROOT / "supcleaner" / "assets" / "*"), "supcleaner/assets"),
        (str(ROOT / "supcleaner" / "gui" / "*.svg"), "supcleaner/gui"),
    ],
    hiddenimports=["PySide6.QtSvg"],      # dessine les coches SVG des cases à cocher
    excludes=["tkinter", "pytest", "hypothesis", "mypy", "PIL", "numpy"],
)
exe = EXE(
    PYZ(a.pure), a.scripts, [],
    exclude_binaries=True,
    name="SUpCleaner",
    console=False,                         # pas de fenêtre noire
    icon=str(ROOT / "supcleaner" / "assets" / "supcleaner.ico"),
    version=str(ROOT / "build" / "version.txt"),
    upx=False,                             # la compression UPX déclenche de fausses alertes antivirus
)
COLLECT(exe, a.binaries, a.datas, name="SUpCleaner", upx=False)
