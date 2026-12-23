"""Informations sur des exécutables : chemin depuis une ligne de commande,
éditeur et signature numérique (vérifiée par Windows, Get-AuthenticodeSignature)."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass

from supcleaner.core import ps
from supcleaner.core.paths import expand_vars


def exe_from_command(cmd: str) -> str:
    """Extrait le chemin de l'exécutable d'une ligne de commande Windows.

    "C:\\Program Files\\X\\x.exe" --min       -> C:\\Program Files\\X\\x.exe
    C:\\PROGRA~1\\X\\x.exe /background        -> C:\\PROGRA~1\\X\\x.exe
    C:\\Program Files\\X\\x.exe -arg          -> C:\\Program Files\\X\\x.exe (sans guillemets)
    rundll32.exe C:\\x\\y.dll,Entry           -> C:\\x\\y.dll (la DLL est la vraie cible)
    """
    c = expand_vars(cmd.strip())
    if not c:
        return ""
    if c.startswith('"'):
        end = c.find('"', 1)
        exe = c[1:end] if end > 0 else c[1:]
        rest = c[end + 1:].strip() if end > 0 else ""
    else:
        m = re.match(r"(.+?\.(?:exe|com|bat|cmd|vbs|js|ps1|lnk|dll|scr))(?=\s|$|,)", c, re.I)
        if m:
            exe, rest = m.group(1), c[m.end():].strip()
        else:
            exe, _, rest = c.partition(" ")
    if os.path.basename(exe).lower() in ("rundll32.exe", "rundll32") and rest:
        target = rest.strip('"').split(",")[0].strip('"')
        return target
    return exe


@dataclass
class FileInfo:
    company: str = ""
    description: str = ""
    signed: str = ""      # "Valide", "Non signé", "Invalide", "" (inconnu)
    signer: str = ""
    exists: bool = False
    target: str = ""      # cible résolue d'un raccourci .lnk


_PS_SCRIPT = r"""
$paths = ConvertFrom-Json @'
__PATHS__
'@
$sh = New-Object -ComObject WScript.Shell
foreach ($p in $paths) {
  $o = [ordered]@{Path=$p; Exists=$false; Company=''; Description=''; Status=''; Signer=''; Target=''}
  $t = $p
  if ($p -like '*.lnk' -and (Test-Path -LiteralPath $p)) {
    try { $t = $sh.CreateShortcut($p).TargetPath; $o.Target = $t } catch {}
  }
  if ($t -and (Test-Path -LiteralPath $t -PathType Leaf)) {
    $o.Exists = $true
    try { $vi = (Get-Item -LiteralPath $t).VersionInfo; $o.Company = [string]$vi.CompanyName; $o.Description = [string]$vi.FileDescription } catch {}
    try {
      $s = Get-AuthenticodeSignature -LiteralPath $t
      $o.Status = [string]$s.Status
      if ($s.SignerCertificate) { $o.Signer = ($s.SignerCertificate.Subject -replace '^CN="?([^",]+).*','$1') }
    } catch {}
  }
  [pscustomobject]$o
}
"""

_STATUS = {"Valid": "Valide", "NotSigned": "Non signé", "HashMismatch": "Invalide",
           "NotTrusted": "Non approuvé", "UnknownError": "Inconnu", "": ""}


def describe(paths: list[str]) -> dict[str, FileInfo]:
    """Éditeur et signature de plusieurs fichiers en un seul appel PowerShell."""
    uniq = sorted({p for p in paths if p})
    if not uniq:
        return {}
    script = _PS_SCRIPT.replace("__PATHS__", json.dumps(uniq))
    try:
        rows = ps.run_json(script, timeout=180)
    except (ps.PowerShellError, OSError, json.JSONDecodeError):
        return {}
    out = {}
    for r in rows:
        out[r["Path"]] = FileInfo(
            company=(r.get("Company") or "").strip(), description=(r.get("Description") or "").strip(),
            signed=_STATUS.get(r.get("Status") or "", r.get("Status") or ""),
            signer=(r.get("Signer") or "").strip(), exists=bool(r.get("Exists")),
            target=r.get("Target") or "")
    return out

