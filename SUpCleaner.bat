@echo off
rem Lance SUpCleaner avec l'environnement virtuel, en demandant les droits administrateur.
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" -m supcleaner --admin
) else (
    echo Environnement .venv introuvable : voir README.md
    pause
)
