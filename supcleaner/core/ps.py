"""Appel de PowerShell (outils officiels de Windows) avec sortie JSON."""
from __future__ import annotations

import json
# Sécurité (B404) : outils système appelés par chemin complet
import subprocess  # nosec B404
import sys

from supcleaner.core.sysbin import POWERSHELL

PREFIX = ("$ProgressPreference='SilentlyContinue';"
          "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;")


class PowerShellError(RuntimeError):
    pass


def run(script: str, timeout: float = 120) -> str:
    if sys.platform != "win32":
        raise PowerShellError("PowerShell n'est disponible que sous Windows")
    # Sécurité (B603) : PowerShell de System32, script fourni par SUpCleaner
    r = subprocess.run(  # nosec B603
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
         "-Command", PREFIX + script],
        capture_output=True, timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    out = r.stdout.decode("utf-8", errors="replace")
    if r.returncode != 0:
        err = r.stderr.decode("utf-8", errors="replace").strip()
        raise PowerShellError(err.splitlines()[0] if err else f"code {r.returncode}")
    return out


def run_json(script: str, timeout: float = 120) -> list:
    """Exécute `script | ConvertTo-Json` ; renvoie toujours une liste."""
    out = run(f"@({script}) | ConvertTo-Json -Depth 5 -Compress", timeout).strip()
    if not out:
        return []
    data = json.loads(out)
    return data if isinstance(data, list) else [data]


def quote(s: str) -> str:
    """Chaîne littérale PowerShell (apostrophes simples)."""
    return "'" + s.replace("'", "''") + "'"
