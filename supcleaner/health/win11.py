"""Ce PC peut-il passer à Windows 11 ?

Windows le calcule déjà pour lui-même et note sa réponse dans le registre (clé INDICATORS) : elle fait foi.
À défaut, SUpCleaner compare le matériel à la configuration minimale publiée par Microsoft, avec les règles de son
script « HardwareReadiness.ps1 » pour le processeur. Sans réponse sûre, il le dit au lieu de deviner.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

INDICATORS = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\TargetVersionUpgradeExperienceIndicators"

# Lecture jointe au script du bilan. Une clé par version : NI22H2, GE24H2... (« 22H2 » sans lettres : Windows 10)
SCRIPT = r"""
$o.Upgrade=T { @(Get-ChildItem 'HKLM:\%s' -ErrorAction Stop | ForEach-Object {
  $v=Get-ItemProperty $_.PSPath; [pscustomobject]@{Name=$_.PSChildName; UpgEx="$($v.UpgEx)"; Red="$($v.RedReason)"} }) }
$o.Hw=T { $c=@(Get-CimInstance Win32_Processor -ErrorAction Stop)[0]; $s=Get-CimInstance Win32_ComputerSystem
  $f=(Get-ItemProperty 'HKLM:\HARDWARE\DESCRIPTION\System\CentralProcessor\0').'Platform Specific Field 1'
  [pscustomobject]@{Maker="$($c.Manufacturer)"; Cpu="$($c.Name)"; Kind="$($c.Description)"; Field=$f;
    Bits=[int]$c.DataWidth; Mhz=[int]$c.MaxClockSpeed; Threads=[int]$c.NumberOfLogicalProcessors;
    Virt=$c.VirtualizationFirmwareEnabled; Hypervisor=$s.HypervisorPresent; Ram=[int64]$s.TotalPhysicalMemory;
    Disk=[int64](Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='$env:SystemDrive'").Size} }
""" % INDICATORS

CPU, MEMORY, DISK, TPM, UEFI = "CpuFms", "Memory", "SystemDriveSize", "Tpm", "UefiSecureBoot"
TEXT = {CPU: "processeur absent de la liste de Microsoft", "Cpu": "processeur trop lent, à un seul cœur ou 32 bits",
        MEMORY: "moins de 4 Go de mémoire vive", DISK: "disque système de moins de 64 Go",
        TPM: "puce de sécurité TPM 2.0 absente ou désactivée", UEFI: "démarrage sécurisé impossible en mode BIOS hérité"}
IN_BIOS = {TPM, UEFI}              # se règle souvent sans rien acheter, dans le BIOS/UEFI
GIB = 1024 ** 3


@dataclass
class Verdict:
    """possible : True, False, ou None si on ne sait pas ; reasons : ce qui bloque, en clair."""
    possible: bool | None
    reasons: list[str] = field(default_factory=list)
    in_bios: bool = False          # seuls des réglages du BIOS/UEFI bloquent

    @property
    def why(self) -> str:
        return ", ".join(self.reasons)


def accepted_cpu(hw: dict) -> bool | None:
    """Règles du script de Microsoft ; None : processeur non reconnu ou cas particulier."""
    m = re.search(r"Family (\d+) Model (\d+) Stepping (\d+)", str(hw.get("Kind") or ""))
    if not m or "7820HQ" in str(hw.get("Cpu") or "").upper():      # accepté dans quelques modèles de PC seulement
        return None
    family, model, stepping = map(int, m.groups())
    maker = hw.get("Maker")
    if maker == "GenuineIntel":
        if family == 6 and model in (142, 158) and stepping == 9:  # 7e et 8e générations partagent ces numéros
            return hw.get("Field") == {142: 16, 158: 8}[model]
        return not (family >= 6 and model <= 95 and (family, model) != (6, 85))
    if maker == "AuthenticAMD":
        return not (family < 23 or (family == 23 and model in (1, 17)))
    return None


def _measured(hw: dict, tpm: dict | None, secure_boot: object) -> tuple[list[str], bool]:
    """Points bloquants d'après le matériel, et True si tout a pu être vérifié."""
    cpu, red = accepted_cpu(hw), []
    if cpu is False:
        red.append(CPU)
    elif hw.get("Bits") == 32 or 0 < (hw.get("Threads") or 0) < 2 or 0 < (hw.get("Mhz") or 0) < 1000:
        red.append("Cpu")
    # Windows réserve une petite partie de la mémoire : 4 Go installés s'affichent un peu en dessous
    if 0 < (hw.get("Ram") or 0) < 3.5 * GIB:
        red.append(MEMORY)
    if 0 < (hw.get("Disk") or 0) < 64 * GIB:
        red.append(DISK)
    if _no_tpm2(tpm):
        red.append(TPM)
    if secure_boot == "unsupported":
        red.append(UEFI)
    known = (cpu is not None and bool(hw.get("Ram")) and bool(hw.get("Disk")) and tpm is not None
             and secure_boot in ("on", "off", "unsupported"))
    return red, known


def _no_tpm2(tpm: dict | None) -> bool:
    if tpm is None:
        return False
    spec = str(tpm.get("Spec") or "")
    return not tpm.get("Present") or bool(spec and not spec.startswith("2"))


def verdict(data: dict, is_admin: bool) -> Verdict:
    """data : résultat du script du bilan. Sans droits administrateur, Get-Tpm peut dire « absente » à tort."""
    raw_tpm = data.get("Tpm")
    tpm = raw_tpm if isinstance(raw_tpm, dict) and (raw_tpm.get("Present") or is_admin) else None
    raw = data.get("Upgrade")
    rows = [r for r in (raw if isinstance(raw, list) else [raw]) if isinstance(r, dict)
            and re.fullmatch(r"[A-Z]{2}\d\dH\d", str(r.get("Name"))) and r.get("UpgEx")]
    if rows:
        last = max(rows, key=lambda r: str(r["Name"])[2:])         # la version de Windows 11 la plus récente
        red = [x for x in re.split(r"[\s,;]+", str(last.get("Red") or "")) if x and x.casefold() != "none"]
        # Réglage du BIOS fait depuis le dernier calcul de Windows : la mesure du jour l'emporte
        if tpm is not None and not _no_tpm2(tpm):
            red = [x for x in red if x != TPM]
        if data.get("SecureBoot") in ("on", "off"):
            red = [x for x in red if x != UEFI]
        if red or str(last["UpgEx"]).casefold() != "red" or last.get("Red"):
            return _conclude(red, True)
    hw = data.get("Hw")
    if not isinstance(hw, dict):
        return Verdict(None)
    return _conclude(*_measured(hw, tpm, data.get("SecureBoot")))


def _conclude(red: list[str], known: bool) -> Verdict:
    names = [TEXT.get(x, f"autre blocage signalé par Windows ({x})") for x in red]
    if set(red) - IN_BIOS:
        return Verdict(False, names)
    if red:                        # un processeur non vérifié pourrait bloquer aussi : on ne promet rien
        return Verdict(False if known else None, names, in_bios=known)
    return Verdict(True if known else None)
