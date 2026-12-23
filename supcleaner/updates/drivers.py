"""Pilotes (13) : inventaire, périphériques en erreur, mises à jour proposées par Windows Update.

Un pilote est le logiciel qui permet à Windows de piloter un matériel (carte graphique, Wi-Fi,
son...). La source la plus sûre de mises à jour est Windows Update, qui ne propose que des pilotes
testés et signés par Microsoft pour votre modèle ; on l'interroge par son interface officielle
(Microsoft.Update.Session), la même qu'utilise la page Windows Update des Paramètres.
"""
from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass
from datetime import date, datetime

from supcleaner.core import ps

INVENTORY_PS = r"""
Get-CimInstance Win32_PnPSignedDriver | Where-Object { $_.DeviceName -and $_.DriverVersion } |
  Select-Object DeviceName, DeviceClass, DriverVersion, DriverProviderName, Manufacturer,
    @{n='Date';e={ if ($_.DriverDate) { $_.DriverDate.ToString('yyyy-MM-dd') } }}, IsSigned
"""

PROBLEMS_PS = r"""
Get-CimInstance Win32_PnPEntity | Where-Object { $_.ConfigManagerErrorCode -ne 0 } |
  Select-Object Name, PNPClass, ConfigManagerErrorCode, Status
"""

SEARCH_PS = r"""
$s = New-Object -ComObject Microsoft.Update.Session
$r = $s.CreateUpdateSearcher().Search("IsInstalled=0 and Type='Driver'")
foreach ($u in $r.Updates) { [pscustomobject]@{ Id=$u.Identity.UpdateID; Title=$u.Title; Class=$u.DriverClass;
  Provider=$u.DriverProvider; Model=$u.DriverModel; Date=$(if ($u.DriverVerDate) { $u.DriverVerDate.ToString('yyyy-MM-dd') });
  Size=[int64]$u.MaxDownloadSize; Optional=[bool]($u.BrowseOnly) } }
"""

# Codes d'erreur du Gestionnaire de périphériques les plus fréquents
ERRORS = {1: "mal configuré", 3: "pilote endommagé ou mémoire insuffisante", 10: "ne peut pas démarrer",
          12: "ressources insuffisantes", 14: "redémarrage nécessaire", 18: "pilote à réinstaller",
          19: "configuration du registre endommagée", 22: "désactivé", 24: "absent ou mal installé",
          28: "pilote non installé", 31: "pilote non chargé", 39: "pilote endommagé ou manquant",
          43: "a signalé un problème et a été arrêté", 45: "débranché", 52: "signature du pilote invalide"}

CLASSES = {"DISPLAY": "Affichage", "NET": "Réseau", "MEDIA": "Son et vidéo", "BLUETOOTH": "Bluetooth",
           "USB": "USB", "HIDCLASS": "Périphériques d'entrée", "MOUSE": "Souris et pavés tactiles",
           "KEYBOARD": "Clavier", "SYSTEM": "Système", "DISKDRIVE": "Disques", "SCSIADAPTER": "Stockage",
           "HDC": "Contrôleurs de stockage", "CAMERA": "Caméra", "IMAGE": "Caméra", "BIOMETRIC": "Biométrie",
           "BATTERY": "Batterie", "FIRMWARE": "Micrologiciel (BIOS/UEFI)", "PROCESSOR": "Processeur",
           "MONITOR": "Écran", "PRINTER": "Imprimante", "SOFTWARECOMPONENT": "Composant logiciel",
           "EXTENSION": "Extension de pilote", "OTHERHARDWARE": "Autre matériel", "UNKNOWN": "Autre", "AUDIOENDPOINT": "Sorties audio", "SECURITYDEVICES": "Sécurité (TPM)"}


@dataclass
class Driver:
    device: str
    category: str
    version: str
    provider: str
    date: date | None
    signed: bool

    def age_years(self, today: _dt.date | None = None) -> float | None:
        if self.date is None:
            return None
        return ((today or _dt.date.today()) - self.date).days / 365.25


@dataclass
class Problem:
    device: str
    category: str
    code: int

    @property
    def meaning(self) -> str:
        return ERRORS.get(self.code, f"erreur {self.code}")


@dataclass
class DriverUpdate:
    id: str
    title: str
    category: str
    provider: str
    date: date | None
    size: int


def _date(v) -> date | None:
    try:
        return datetime.strptime(str(v), "%Y-%m-%d").date()
    except ValueError:
        return None


def category(raw: object) -> str:
    return CLASSES.get(str(raw or "").upper(), str(raw or "Autre").capitalize())


def parse_inventory(rows: list[dict]) -> list[Driver]:
    """Un pilote par périphérique ; les pilotes génériques de Microsoft (fournis avec Windows) à part."""
    seen = set()
    out = []
    for r in rows:
        key = (r.get("DeviceName"), r.get("DriverVersion"))
        if key in seen:
            continue
        seen.add(key)
        out.append(Driver(str(r.get("DeviceName") or ""), category(r.get("DeviceClass")),
                          str(r.get("DriverVersion") or ""), str(r.get("DriverProviderName") or ""),
                          _date(r.get("Date")), bool(r.get("IsSigned", True))))
    return sorted(out, key=lambda d: (d.date or date.min, d.device))


def parse_problems(rows: list[dict]) -> list[Problem]:
    return [Problem(str(r.get("Name") or "Périphérique inconnu"), category(r.get("PNPClass")),
                    int(r.get("ConfigManagerErrorCode") or 0)) for r in rows]


def parse_updates(rows: list[dict]) -> list[DriverUpdate]:
    return [DriverUpdate(str(r["Id"]), str(r.get("Title") or ""), category(r.get("Class")),
                         str(r.get("Provider") or ""), _date(r.get("Date")), int(r.get("Size") or 0))
            for r in rows if r.get("Id")]


def inventory() -> list[Driver]:
    return parse_inventory(ps.run_json(INVENTORY_PS, timeout=180))


def problems() -> list[Problem]:
    return parse_problems(ps.run_json(PROBLEMS_PS))


def available_updates() -> list[DriverUpdate]:
    """Recherche auprès de Windows Update (peut prendre une à deux minutes)."""
    return parse_updates(ps.run_json(SEARCH_PS, timeout=600))


DRIVERS = "IsInstalled=0 and Type='Driver'"


def install_script(ids: list[str], criteria: str = DRIVERS) -> str:
    for i in ids:
        if not re.fullmatch(r"[0-9a-fA-F-]{36}", i):
            raise ValueError(f"identifiant de mise à jour inattendu : {i!r}")
    wanted = ",".join(ps.quote(i) for i in ids)
    return (
        "$s = New-Object -ComObject Microsoft.Update.Session;"
        f"$r = $s.CreateUpdateSearcher().Search(\"{criteria}\");"
        f"$want = @({wanted}); $c = New-Object -ComObject Microsoft.Update.UpdateColl;"
        "foreach ($u in $r.Updates) { if ($want -contains $u.Identity.UpdateID) {"
        " if (-not $u.EulaAccepted) { $u.AcceptEula() }; [void]$c.Add($u) } };"
        "if ($c.Count -eq 0) { throw 'Mise à jour introuvable (déjà installée ?)' };"
        "$d = $s.CreateUpdateDownloader(); $d.Updates = $c; [void]$d.Download();"
        "$i = $s.CreateUpdateInstaller(); $i.Updates = $c; $res = $i.Install();"
        "[pscustomobject]@{ Code=[int]$res.ResultCode; Reboot=[bool]$res.RebootRequired; Count=$c.Count }")


RESULT = {2: "installé", 3: "installé avec des erreurs", 4: "échec", 5: "annulé"}


def install(ids: list[str], criteria: str = DRIVERS) -> tuple[str, bool]:
    """Télécharge et installe par Windows Update ; renvoie (résultat lisible, redémarrage nécessaire)."""
    rows = ps.run_json(install_script(ids, criteria), timeout=3600)
    r = rows[0] if rows else {}
    return RESULT.get(int(r.get("Code") or 0), "résultat inconnu"), bool(r.get("Reboot"))
