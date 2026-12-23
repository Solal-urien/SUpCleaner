"""Mises à jour de Windows lui-même (sécurité, .NET, Defender...) par l'API officielle de Windows Update.

C'est la même source et la même interface (Microsoft.Update.Session) que la page Windows Update
des Paramètres ; SUpCleaner ne fait que les lister et lancer leur installation.
"""
from __future__ import annotations

from dataclasses import dataclass

from supcleaner.core import ps

SOFTWARE = "IsInstalled=0 and Type='Software' and IsHidden=0"

SEARCH_PS = r"""
$s = New-Object -ComObject Microsoft.Update.Session
$r = $s.CreateUpdateSearcher().Search("IsInstalled=0 and Type='Software' and IsHidden=0")
foreach ($u in $r.Updates) { [pscustomobject]@{ Id=$u.Identity.UpdateID; Title=$u.Title;
  KB=(@($u.KBArticleIDs) -join ','); Severity=[string]$u.MsrcSeverity; Size=[int64]$u.MaxDownloadSize;
  Recommended=[bool]$u.AutoSelectOnWebSites; Reboot=[int]$u.InstallationBehavior.RebootBehavior } }
"""

SEVERITY = {"Critical": "Critique", "Important": "Importante", "Moderate": "Modérée", "Low": "Faible"}


@dataclass
class WinUpdate:
    id: str
    title: str
    kb: str
    severity: str        # gravité de la faille corrigée, selon Microsoft (vide si ce n'est pas un correctif)
    size: int
    recommended: bool    # cochée d'office par Windows (sinon : mise à jour facultative)
    reboot: bool


def parse(rows: list[dict]) -> list[WinUpdate]:
    out = [WinUpdate(str(r["Id"]), str(r.get("Title") or ""), ", ".join(f"KB{k}" for k in str(r.get("KB") or "")
                                                                         .split(",") if k),
                     SEVERITY.get(str(r.get("Severity") or ""), str(r.get("Severity") or "")),
                     int(r.get("Size") or 0), bool(r.get("Recommended")), int(r.get("Reboot") or 0) > 0)
           for r in rows if r.get("Id")]
    rank = {"Critique": 0, "Importante": 1, "Modérée": 2, "Faible": 3}
    return sorted(out, key=lambda u: (not u.recommended, rank.get(u.severity, 4), u.title))


def available() -> list[WinUpdate]:
    return parse(ps.run_json(SEARCH_PS, timeout=600))

