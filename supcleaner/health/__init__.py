"""Bilan de santé (phases 6 et 7) : l'état du PC vu par les critères de Windows et de Microsoft.

Chaque vérification indique sur quoi repose son verdict :
- « Verdict de Windows » : Windows donne lui-même la réponse (Centre de sécurité, SMART, DISM...) ;
- « Seuil Microsoft » : valeur ou calendrier publiés par Microsoft ;
- « Repère SUpCleaner » : seuil raisonnable choisi par SUpCleaner, faute de chiffre officiel.

Les fonctions parse_* et *_checks sont pures (données brutes -> vérifications) pour être testées
sans Windows ; collect() fait les lectures, en parallèle, et isole les échecs : une source en
erreur donne une ligne « non vérifié » sans empêcher les autres.
"""
from __future__ import annotations

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Callable

from supcleaner.core.models import human_size
from supcleaner.health import win11
from supcleaner.system.faststart import FastStart
from supcleaner.system.hardware import REBOOT_WHY, _list
from supcleaner.system.pitr import Pitr

WINDOWS, MICROSOFT, SUPCLEANER = "Verdict de Windows", "Seuil Microsoft", "Repère SUpCleaner"
NSA = "Conseil de la NSA"
CATEGORIES = ("Sécurité", "Mises à jour", "Windows", "Stockage", "Performances", "Matériel")
LEVELS = ("bad", "warn", "ok", "info", "unknown")
ICON = {"ok": "✅", "warn": "⚠", "bad": "❌", "info": "ℹ", "unknown": "❔"}
LABEL = {"ok": "Bon", "warn": "À surveiller", "bad": "À corriger", "info": "Information", "unknown": "Non vérifié"}


@dataclass
class Check:
    category: str
    name: str
    level: str          # ok, warn, bad, info (sans note), unknown (lecture impossible)
    value: str
    advice: str = ""    # que faire
    about: str = ""     # à quoi sert ce qui est vérifié (rappel)
    basis: str = ""     # WINDOWS, MICROSOFT, NSA ou SUPCLEANER
    fix: str = ""       # action proposée : clé de FIXES


# Action proposée -> (texte du bouton, cible). Cible : "page:<page>", "uri:<adresse>", ou action spéciale.
FIXES = {
    "security": ("Ouvrir Sécurité Windows", "uri:windowsdefender:"),
    "firewall": ("Ouvrir le pare-feu (Sécurité Windows)", "uri:windowsdefender://network"),
    "devicesecurity": ("Ouvrir « Sécurité de l'appareil »", "uri:windowsdefender://devicesecurity"),
    "encryption": ("Ouvrir « Chiffrement de l'appareil »", "uri:ms-settings:deviceencryption"),
    "recovery_key": ("Afficher la clé de récupération", "recovery_key"),
    "firmware": ("Redémarrer dans le BIOS…", "firmware"),
    "cleartype": ("Régler ClearType…", "cleartype"),
    "uac": ("Ouvrir les réglages du contrôle de compte", "uac"),
    "windowsupdate": ("Ouvrir Windows Update", "uri:ms-settings:windowsupdate"),
    "storagesense": ("Ouvrir l'Assistant Stockage", "uri:ms-settings:storagesense"),
    "repair": ("Réparer Windows", "repair"),
    "recovery": ("Ouvrir « Récupération » de Windows", "uri:ms-settings:recovery"),
    "software": ("Ouvrir « Mises à jour des logiciels »", "page:software"),
    "drivers": ("Ouvrir « Pilotes »", "page:drivers"),
    "restore": ("Ouvrir « Points de restauration »", "page:restore"),
    "cleaner": ("Ouvrir « Nettoyage »", "page:cleaner"),
    "startup": ("Ouvrir « Démarrage »", "page:startup"),
    "perf": ("Ouvrir « Mise en veille des programmes »", "page:perf"),
    "disk": ("Ouvrir « Analyse du disque »", "page:disk"),
    "hardware": ("Ouvrir « Matériel »", "page:hardware"),
    "privacy": ("Ouvrir « Confidentialité »", "page:privacy"),
    "fast_off": ("Désactiver le démarrage rapide", "fast_off"),
    "fast_on": ("Activer le démarrage rapide", "fast_on"),
}

# ---------------------------------------------------------------------------------------------
# Lecture Windows : un seul script PowerShell, chaque partie protégée (null si illisible)
# ---------------------------------------------------------------------------------------------
SCRIPT = r"""
$o=[ordered]@{}
function T($b) { try { & $b } catch { $null } }
$o.Av=T { @(Get-CimInstance -Namespace root/SecurityCenter2 -ClassName AntiVirusProduct -ErrorAction Stop |
  Select-Object displayName, productState) }
$o.Fwp=T { @(Get-CimInstance -Namespace root/SecurityCenter2 -ClassName FirewallProduct -ErrorAction Stop |
  Select-Object displayName, productState) }
$o.Mp=T { Get-MpComputerStatus -ErrorAction Stop | Select-Object AMServiceEnabled, AntivirusEnabled,
  RealTimeProtectionEnabled, DefenderSignaturesOutOfDate, AntivirusSignatureAge, QuickScanAge, IsTamperProtected }
$o.Fw=T { @(Get-NetFirewallProfile -ErrorAction Stop | ForEach-Object { [pscustomobject]@{Name="$($_.Name)"; Enabled="$($_.Enabled)"} }) }
$o.SecureBoot=T { try { if (Confirm-SecureBootUEFI -ErrorAction Stop) { 'on' } else { 'off' } }
  catch [System.PlatformNotSupportedException] { 'unsupported' } catch [System.UnauthorizedAccessException] { 'denied' } }
$o.Tpm=T { $t=Get-Tpm -ErrorAction Stop
  $v=T { (Get-CimInstance -Namespace root/cimv2/security/microsofttpm -ClassName Win32_Tpm -ErrorAction Stop).SpecVersion }
  [pscustomobject]@{Present=[bool]$t.TpmPresent; Ready=[bool]$t.TpmReady; Spec="$v"} }
$o.Hvci=T { $g=Get-CimInstance -Namespace root/Microsoft/Windows/DeviceGuard -ClassName Win32_DeviceGuard -ErrorAction Stop
  [pscustomobject]@{Running=@($g.SecurityServicesRunning); Configured=@($g.SecurityServicesConfigured)} }
$o.Crypt=T { $v=Get-CimInstance -Namespace root/cimv2/security/microsoftvolumeencryption -ClassName Win32_EncryptableVolume `
    -Filter "DriveLetter='$env:SystemDrive'" -ErrorAction Stop
  if ($v) { $c=Invoke-CimMethod -InputObject $v -MethodName GetConversionStatus
    $k=Invoke-CimMethod -InputObject $v -MethodName GetKeyProtectors -Arguments @{KeyProtectorType=[uint32]3}
    [pscustomobject]@{Protection=[int]$v.ProtectionStatus; Conversion=[int]$c.ConversionStatus;
      Percent=[int]$c.EncryptionPercentage; Recovery=@($k.VolumeKeyProtectorID).Count} } }
$p='HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System'
$o.Uac=T { $u=Get-ItemProperty $p -ErrorAction Stop; [pscustomobject]@{Lua=$u.EnableLUA; Admin=$u.ConsentPromptBehaviorAdmin} }
$o.Reboot=[pscustomobject]@{
  Cbs=(Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending');
  Wu=(Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired')}
$o.Wu=T { $r=(New-Object -ComObject Microsoft.Update.AutoUpdate).Results
  [pscustomobject]@{Install=$(if ($r.LastInstallationSuccessDate) { $r.LastInstallationSuccessDate.ToString('o') });
    Search=$(if ($r.LastSearchSuccessDate) { $r.LastSearchSuccessDate.ToString('o') })} }
$o.Os=T { $c=Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion' -ErrorAction Stop
  [pscustomobject]@{Display="$($c.DisplayVersion)"; Build="$($c.CurrentBuild)"; Ubr=$c.UBR; Edition="$($c.EditionID)"} }
$o.Sense=T { (Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\StorageSense\Parameters\StoragePolicy' -ErrorAction Stop).'01' }
$o.Font=T { $f=Get-ItemProperty 'HKCU:\Control Panel\Desktop' -ErrorAction Stop
  [pscustomobject]@{On="$($f.FontSmoothing)"; Type="$($f.FontSmoothingType)"} }
$o.Image=T { "$((Repair-WindowsImage -Online -CheckHealth -ErrorAction Stop).ImageHealthState)" }
""" + win11.SCRIPT + "[pscustomobject]$o\n"


def _dict(v) -> dict:
    return v if isinstance(v, dict) else {}


def _dt(v) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(v))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def product_state(state: int) -> tuple[bool, bool]:
    """Code productState du Centre de sécurité Windows -> (actif, à jour).

    Octet du milieu : 0x10 = protection active. Dernier octet : 0x00 = définitions à jour,
    0x10 = périmées. Ex. 0x061100 (397568) : Microsoft Defender actif et à jour.
    """
    return bool((state >> 8) & 0x10), (state & 0xFF) == 0


# ---------------------------------------------------------------------------------------------
# Sécurité
# ---------------------------------------------------------------------------------------------
def security_checks(d: dict, is_admin: bool) -> list[Check]:
    out: list[Check] = []
    S = "Sécurité"
    about_av = "L'antivirus surveille les fichiers ouverts et téléchargés pour bloquer les programmes malveillants."
    avs = [a for a in _list(d.get("Av")) if isinstance(a, dict)]
    if not avs:
        out.append(Check(S, "Antivirus", "unknown", "état illisible", about=about_av, basis=WINDOWS))
    else:
        active = [(a.get("displayName") or "?", product_state(int(a.get("productState") or 0)))
                  for a in avs]
        on = [(n, fresh) for n, (enabled, fresh) in active if enabled]
        if not on:
            out.append(Check(S, "Antivirus", "bad", "aucun antivirus actif",
                             "Réactivez Microsoft Defender (Sécurité Windows > Protection contre les virus et "
                             "menaces) ou votre antivirus.", about_av, WINDOWS, "security"))
        else:
            stale = [n for n, fresh in on if not fresh]
            names = ", ".join(n for n, _ in on)
            out.append(Check(S, "Antivirus", "warn" if stale else "ok",
                             f"{names} : actif" + (", définitions périmées" if stale else ", à jour"),
                             "Lancez une mise à jour des définitions depuis l'antivirus." if stale else "",
                             about_av, WINDOWS, "security" if stale else ""))

    mp = d.get("Mp") if isinstance(d.get("Mp"), dict) else None
    if mp and mp.get("AntivirusEnabled"):     # Defender est l'antivirus actif : détails officiels
        rt = mp.get("RealTimeProtectionEnabled")
        out.append(Check(S, "Protection en temps réel", "ok" if rt else "bad", "activée" if rt else "désactivée",
                         "" if rt else "Réactivez-la dans Sécurité Windows : sans elle, un fichier malveillant "
                         "n'est détecté qu'au prochain examen.",
                         "Analyse chaque fichier au moment où il est ouvert, copié ou téléchargé.", WINDOWS,
                         "" if rt else "security"))
        age = mp.get("AntivirusSignatureAge")
        out_of_date = bool(mp.get("DefenderSignaturesOutOfDate"))
        days = ("aujourd'hui" if age == 0 else f"il y a {age} jour(s)") if isinstance(age, int) and 0 <= age < 10000 \
            else "à une date inconnue"
        out.append(Check(S, "Définitions de virus", "bad" if out_of_date else "warn" if isinstance(age, int) and age > 7
                         else "ok", f"mises à jour {days}",
                         "Sécurité Windows > Protection contre les virus et menaces > Rechercher des mises à jour."
                         if out_of_date or (isinstance(age, int) and age > 7) else "",
                         "Liste des menaces connues, publiée plusieurs fois par jour par Microsoft. Defender "
                         "se déclare lui-même périmé après 14 jours par défaut ; SUpCleaner prévient dès 7 jours.",
                         WINDOWS, "security" if out_of_date else ""))
        tp = mp.get("IsTamperProtected")
        if tp is not None:
            out.append(Check(S, "Protection contre les falsifications", "ok" if tp else "warn",
                             "activée" if tp else "désactivée",
                             "" if tp else "Activez-la dans Sécurité Windows > Paramètres de protection contre "
                             "les virus et menaces.",
                             "Empêche un programme malveillant de désactiver Defender dans votre dos.",
                             MICROSOFT, "" if tp else "security"))

    fw = [f for f in _list(d.get("Fw")) if isinstance(f, dict)]
    other_fw = [str(f.get("displayName") or "?") for f in _list(d.get("Fwp")) if isinstance(f, dict)
                and product_state(int(f.get("productState") or 0))[0]]
    about_fw = ("Le pare-feu filtre les connexions réseau entrantes : il bloque les accès non sollicités "
                "depuis Internet ou le réseau local.")
    if fw:
        off = [str(f.get("Name")) for f in fw if str(f.get("Enabled")) != "True"]
        nets = {"Domain": "domaine", "Private": "privé", "Public": "public"}
        if not off:
            out.append(Check(S, "Pare-feu", "ok", "actif sur tous les réseaux", about=about_fw, basis=WINDOWS))
        elif other_fw:
            out.append(Check(S, "Pare-feu", "ok", f"géré par {', '.join(other_fw)}", about=about_fw, basis=WINDOWS))
        else:
            out.append(Check(S, "Pare-feu", "bad", "désactivé pour le réseau "
                             + ", ".join(nets.get(o, o) for o in off),
                             "Réactivez le pare-feu de Windows pour chaque type de réseau.", about_fw, WINDOWS,
                             "firewall"))
    else:
        out.append(Check(S, "Pare-feu", "unknown", "état illisible", about=about_fw, basis=WINDOWS))

    uac = d.get("Uac") if isinstance(d.get("Uac"), dict) else None
    about_uac = ("Le contrôle de compte d'utilisateur (UAC) demande votre accord avant qu'un programme "
                 "obtienne les droits administrateur.")
    if uac is None:
        out.append(Check(S, "Contrôle de compte d'utilisateur", "unknown", "état illisible", about=about_uac,
                         basis=MICROSOFT))
    elif uac.get("Lua") == 0:
        out.append(Check(S, "Contrôle de compte d'utilisateur", "bad", "désactivé",
                         "Réactivez-le : sans lui, tout programme lancé obtient les pleins droits.",
                         about_uac, MICROSOFT, "uac"))
    elif uac.get("Admin") == 0:
        out.append(Check(S, "Contrôle de compte d'utilisateur", "warn", "élévation sans confirmation",
                         "Remontez le curseur au niveau par défaut : un programme ne doit pas devenir "
                         "administrateur sans que vous le sachiez.", about_uac, MICROSOFT, "uac"))
    else:
        out.append(Check(S, "Contrôle de compte d'utilisateur", "ok", "activé", about=about_uac, basis=MICROSOFT))

    need = "Lancez SUpCleaner en administrateur pour vérifier ce point."
    sb = d.get("SecureBoot")
    about_sb = ("Le démarrage sécurisé (Secure Boot) n'autorise au démarrage que des programmes signés : "
                "il bloque les virus qui se lancent avant Windows (rootkits).")
    if sb == "on":
        out.append(Check(S, "Démarrage sécurisé", "ok", "activé", about=about_sb, basis=MICROSOFT))
    elif sb == "off":
        out.append(Check(S, "Démarrage sécurisé", "warn", "désactivé",
                         "Il ne s'active pas dans Windows, mais dans le BIOS/UEFI (programme de la carte mère qui "
                         "démarre avant Windows), sous « Secure Boot », menu Security, Boot ou System "
                         "Configuration. Ce PC démarre déjà en mode UEFI : il n'y a rien à convertir. Notez "
                         "d'abord la clé de récupération BitLocker si le disque est chiffré.",
                         about_sb, MICROSOFT, "firmware"))
    elif sb == "unsupported":
        out.append(Check(S, "Démarrage sécurisé", "warn", "non pris en charge (démarrage BIOS hérité)",
                         "Tapez msinfo32 dans le menu Démarrer et regardez « Mode BIOS ». Si c'est « Hérité », "
                         "ne changez rien dans le BIOS avant d'avoir converti le disque : Windows ne "
                         "démarrerait plus.", about_sb, MICROSOFT))
    else:
        out.append(Check(S, "Démarrage sécurisé", "unknown", "non lu", "" if is_admin else need, about_sb,
                         MICROSOFT))

    tpm = d.get("Tpm") if isinstance(d.get("Tpm"), dict) else None
    about_tpm = ("La puce TPM est un coffre-fort matériel : elle garde les clés de chiffrement, de Windows "
                 "Hello et de BitLocker à l'abri des programmes.")
    # Sans droits administrateur, Get-Tpm peut répondre « absente » au lieu d'une erreur : on ne conclut pas
    if tpm is None or not (tpm.get("Present") or is_admin):
        out.append(Check(S, "Puce de sécurité (TPM)", "unknown", "non lue", "" if is_admin else need, about_tpm,
                         MICROSOFT))
    elif not tpm.get("Present"):
        # Processeur trop ancien : la puce manque sans doute vraiment, et rien ne peut y remédier
        old = win11.accepted_cpu(_dict(d.get("Hw"))) is False
        out.append(Check(S, "Puce de sécurité (TPM)", "warn" if old else "bad", "absente ou désactivée",
                         "Activez-la dans le BIOS/UEFI (souvent « Intel PTT » ou « AMD fTPM »)"
                         + (", si elle y figure : ce PC n'en a peut-être pas." if old else "."), about_tpm,
                         MICROSOFT, "devicesecurity"))
    else:
        spec = str(tpm.get("Spec") or "").split(",")[0].strip()
        ver = f"version {spec}, " if spec else ""
        ok20 = not spec or spec.startswith("2")
        ready = bool(tpm.get("Ready"))
        out.append(Check(S, "Puce de sécurité (TPM)", "ok" if ready and ok20 else "warn",
                         ver + ("prête" if ready else "pas prête"),
                         "" if ready and ok20 else "Windows 11 demande un TPM 2.0 prêt à l'emploi ; voir "
                         "Sécurité Windows > Sécurité de l'appareil.", about_tpm, MICROSOFT,
                         "" if ready and ok20 else "devicesecurity"))

    hv = d.get("Hvci") if isinstance(d.get("Hvci"), dict) else None
    about_hv = ("L'intégrité de la mémoire isole le cœur de Windows grâce à la virtualisation : un pilote "
                "malveillant ne peut plus y injecter de code.")
    if hv is None:
        out.append(Check(S, "Intégrité de la mémoire", "unknown", "non lue", about=about_hv, basis=MICROSOFT))
    else:
        hw = _dict(d.get("Hw"))
        if 2 in [x for x in _list(hv.get("Running")) if isinstance(x, int)]:
            level, state, advice, fix = "ok", "activée", "", ""
        # Quand un hyperviseur tourne, Windows répond « non » pour le BIOS alors que la virtualisation fonctionne
        elif hw.get("Virt") is False and hw.get("Hypervisor") is False:
            level, state, fix = "warn", "désactivée, virtualisation coupée dans le BIOS", "firmware"
            advice = ("Windows peut alors masquer le réglage « Isolation du noyau ». Dans le BIOS/UEFI (programme qui "
                      "démarre avant Windows), activez « Virtualization Technology », « VT-x » ou « SVM Mode », "
                      "souvent dans le menu Security, Advanced ou System Configuration. Ensuite : Sécurité Windows > "
                      "Sécurité de l'appareil > Isolation du noyau. Si l'option manque dans le BIOS, ce PC ne la "
                      "propose pas.")
        else:
            level, state, fix = "warn", "désactivée", "devicesecurity"
            advice = ("Sécurité Windows > Sécurité de l'appareil > Isolation du noyau. Si l'activation est refusée, "
                      "Windows indique le pilote incompatible. Si cette section n'apparaît pas, ce PC ne remplit pas "
                      "toutes les conditions matérielles.")
        out.append(Check(S, "Intégrité de la mémoire", level, state, advice, about_hv, MICROSOFT, fix))

    out.append(encryption_check(d.get("Crypt") if isinstance(d.get("Crypt"), dict) else None, is_admin))
    return out


def encryption_check(c: dict | None, is_admin: bool) -> Check:
    S, name = "Sécurité", "Chiffrement du disque système"
    about = ("BitLocker (ou « Chiffrement de l'appareil » sous Windows Famille) rend le disque illisible "
             "sans votre session, par exemple en cas de vol. La clé de récupération (48 chiffres) permet de "
             "déverrouiller le disque si Windows la demande, notamment après une mise à jour du BIOS.")
    if c is None:
        return Check(S, name, "unknown", "non lu",
                     "" if is_admin else "Lancez SUpCleaner en administrateur pour vérifier ce point.", about, WINDOWS)
    prot, conv, pct, rec = (c.get("Protection"), c.get("Conversion"), c.get("Percent"), c.get("Recovery") or 0)
    if conv == 0:
        return Check(S, name, "info", "non chiffré",
                     "Aucune clé de récupération n'est nécessaire. Le chiffrement protège vos données en cas de "
                     "vol ; il s'active dans Paramètres > Confidentialité et sécurité.", about, WINDOWS,
                     "encryption")
    if conv in (2, 4):
        return Check(S, name, "info", f"chiffrement en cours ({pct} %)", "", about, WINDOWS)
    if conv in (3, 5):
        return Check(S, name, "info", f"déchiffrement en cours ({pct} %)", "", about, WINDOWS)
    if prot == 1:
        return Check(S, name, "ok" if rec else "warn", "chiffré et protégé"
                     + ("" if rec else ", sans clé de récupération"),
                     "Avant une mise à jour du BIOS, notez la clé de récupération (bouton ci-dessous) ou "
                     "vérifiez qu'elle figure sur account.microsoft.com/devices/recoverykey."
                     if rec else "Ajoutez une clé de récupération (Paramètres > Chiffrement de l'appareil).",
                     about, WINDOWS, "recovery_key" if rec else "encryption")
    return Check(S, name, "warn", "chiffré mais protection suspendue",
                 "Le disque est chiffré mais la clé est laissée en clair : c'est l'état « en attente "
                 "d'activation » du chiffrement de l'appareil (souvent un compte local, sans compte "
                 "Microsoft), ou une suspension avant une mise à jour du BIOS. Les données ne sont pas "
                 "protégées tant que la protection n'est pas reprise.", about, WINDOWS, "encryption")


# ---------------------------------------------------------------------------------------------
# Mises à jour et version de Windows
# ---------------------------------------------------------------------------------------------
# Fin des mises à jour de sécurité, éditions Famille et Professionnel (calendrier Microsoft,
# learn.microsoft.com/lifecycle/products/windows-11-home-and-pro). Chaque version : 24 mois.
SUPPORT_HOME_PRO = {
    "21H2": date(2023, 10, 10), "22H2": date(2024, 10, 8), "23H2": date(2025, 11, 11),
    "24H2": date(2026, 10, 13), "25H2": date(2027, 10, 12), "26H1": date(2028, 3, 14),
}
WIN10_END = date(2025, 10, 14)
# Programme ESU pour les particuliers, prolongé d'un an en juin 2026 (microsoft.com/windows/extended-security-updates)
ESU_END = date(2027, 10, 12)
HOME_PRO = ("Core", "CoreSingleLanguage", "CoreCountrySpecific", "CoreN", "Professional", "ProfessionalN",
            "ProfessionalEducation", "ProfessionalWorkstation")


def _windows10_check(label: str, today: date, upgrade: win11.Verdict) -> Check:
    """« À corriger » (qui plafonne la note) seulement si ce PC peut passer à Windows 11."""
    about = ("Windows 11 demande : un processeur de la liste de Microsoft (en général sorti depuis 2018), 4 Go de "
             "mémoire vive, 64 Go de disque, une puce de sécurité TPM 2.0 et le démarrage sécurisé (UEFI). "
             f"Le support normal de Windows 10 a pris fin le {WIN10_END:%d/%m/%Y}.")
    esu = (f"Le programme ESU de Microsoft prolonge les correctifs de sécurité jusqu'au {ESU_END:%d/%m/%Y}. Il est "
           "ouvert aux particuliers, gratuitement avec un compte Microsoft si les paramètres du PC sont synchronisés "
           "(conditions variables selon la région) : Paramètres > Mise à jour et sécurité > "
           "Windows Update, puis « S'inscrire ». Déjà inscrit : rien à faire." if today <= ESU_END else
           f"Le programme ESU, qui prolongeait les correctifs de sécurité, a pris fin le {ESU_END:%d/%m/%Y} : évitez "
           "d'utiliser ce PC pour la banque ou des données sensibles.")
    if upgrade.possible:
        level, state = "bad", "compatible avec Windows 11, mise à niveau à faire"
        advice = "Ce PC peut passer à Windows 11 gratuitement, par Windows Update. En attendant, " + esu[0].lower() + esu[1:]
    elif upgrade.in_bios:
        level, state = "bad", "Windows 11 possible après un réglage du BIOS"
        advice = (f"À régler d'abord : {upgrade.why}. Le reste du matériel convient. Voir les lignes « Puce de sécurité "
                  "(TPM) » et « Démarrage sécurisé » de ce bilan. En attendant, " + esu[0].lower() + esu[1:])
    elif upgrade.possible is False:
        level, state = "warn", f"ce PC ne peut pas passer à Windows 11 ({upgrade.why})"
        advice = "La mise à niveau étant impossible, ce point ne plafonne pas la note. " + esu
    else:
        level, state = "warn", "compatibilité avec Windows 11 non vérifiée"
        advice = ("Lancez SUpCleaner en administrateur, ou l'application « Contrôle d'intégrité du PC » de Microsoft, pour "
                  "savoir si ce PC peut passer à Windows 11. " + esu)
    return Check("Mises à jour", "Version de Windows", level, f"Windows 10 {label} : {state}", advice, about, MICROSOFT,
                 "windowsupdate")


def version_check(os_info: dict | None, today: date, upgrade: win11.Verdict | None = None) -> Check:
    U, name = "Mises à jour", "Version de Windows"
    about = ("Chaque version annuelle de Windows 11 (25H2 = 2025, second semestre) reçoit les correctifs de "
             "sécurité pendant 24 mois en Famille et Professionnel. Ensuite, plus aucun correctif.")
    if not os_info:
        return Check(U, name, "unknown", "non lue", about=about, basis=MICROSOFT)
    disp, build, ed = str(os_info.get("Display") or ""), str(os_info.get("Build") or ""), str(os_info.get("Edition") or "")
    label = f"{disp or '?'} (build {build}.{os_info.get('Ubr') or 0})"
    if build.isdigit() and int(build) < 22000:
        return _windows10_check(label, today, upgrade or win11.Verdict(None))
    if ed and ed not in HOME_PRO:
        return Check(U, name, "info", f"{label}, édition {ed}", "Calendrier différent (Entreprise, Éducation).",
                     about, MICROSOFT)
    end = SUPPORT_HOME_PRO.get(disp.upper())
    if end is None:
        newest = max(SUPPORT_HOME_PRO)
        if disp.upper() > newest:
            return Check(U, name, "ok", f"{label}, version récente", about=about, basis=MICROSOFT)
        return Check(U, name, "unknown", label, about=about, basis=MICROSOFT)
    left = (end - today).days
    if left < 0:
        return Check(U, name, "bad", f"{label}, plus mise à jour depuis le {end:%d/%m/%Y}",
                     "Installez la dernière version proposée par Windows Update.", about, MICROSOFT, "windowsupdate")
    if left <= 90:
        return Check(U, name, "warn", f"{label}, fin des mises à jour le {end:%d/%m/%Y}",
                     "Passez à la version suivante avant cette date (Windows Update).", about, MICROSOFT,
                     "windowsupdate")
    return Check(U, name, "ok", f"{label}, mises à jour jusqu'au {end:%d/%m/%Y}", about=about, basis=MICROSOFT)


def update_checks(d: dict, now: datetime, is_admin: bool = True) -> list[Check]:
    U = "Mises à jour"
    out = [version_check(d.get("Os") if isinstance(d.get("Os"), dict) else None, now.date(),
                         win11.verdict(d, is_admin))]
    wu = _dict(d.get("Wu"))
    last = _dt(wu.get("Install")) if wu.get("Install") else None
    about = ("Microsoft publie les correctifs de sécurité chaque mois (le deuxième mardi). Au-delà de 35 "
             "jours sans installation, au moins un mois de correctifs manque probablement.")
    if last is None:
        out.append(Check(U, "Dernière mise à jour installée", "unknown", "date inconnue", about=about,
                         basis=SUPCLEANER))
    else:
        days = (now - last).days
        lvl = "bad" if days > 60 else "warn" if days > 35 else "ok"
        out.append(Check(U, "Dernière mise à jour installée", lvl, f"le {last.astimezone():%d/%m/%Y} ("
                         + ("aujourd'hui" if days <= 0 else f"il y a {days} j") + ")",
                         "" if lvl == "ok" else "Ouvrez Windows Update et installez les mises à jour en attente.",
                         about, SUPCLEANER, "" if lvl == "ok" else "windowsupdate"))
    rb = _dict(d.get("Reboot"))
    pending = bool(rb.get("Cbs") or rb.get("Wu"))
    out.append(Check(U, "Redémarrage en attente", "warn" if pending else "ok", "oui" if pending else "non",
                     "Redémarrez (« Redémarrer », pas « Arrêter ») pour terminer l'installation des mises à jour."
                     if pending else "",
                     "Certaines mises à jour ne remplacent les fichiers en cours d'utilisation qu'au redémarrage ; "
                     "tant qu'il n'a pas eu lieu, elles ne protègent pas.", WINDOWS))
    return out


def software_check(upgrades: list, ignored: set[str], tried: dict | None = None) -> Check:
    kept = [u for u in upgrades if getattr(u, "id", "") not in ignored]
    from supcleaner.updates.software import retired, waiting
    late = [u for u in kept if tried and waiting(u, tried)]          # version pas encore publiée dans cette langue
    kept = [u for u in kept if u not in late]
    gone = [u for u in kept if retired(u)]
    kept = [u for u in kept if not retired(u)]
    todo = [u for u in kept if not getattr(u, "unknown", False)]       # version illisible : peut-être déjà à jour
    about = "Les logiciels non mis à jour gardent des failles connues, souvent exploitées par les virus."
    if gone and not todo:
        return Check("Mises à jour", "Logiciels", "warn", f"{len(gone)} abandonné(s) par l'éditeur : "
                     + ", ".join(getattr(u, "name", "?") for u in gone),
                     "Un logiciel abandonné ne reçoit plus de correctifs : désinstallez-le depuis la page « Mises à jour "
                     "des logiciels ».", about, WINDOWS, "software")
    if not todo:
        notes = [f"{n} {what}" for n, what in ((len(upgrades) - len(kept) - len(gone) - len(late), "ignoré(s)"),
                                               (len(late), "en attente de version dans leur langue"),
                                               (len(kept), "de version inconnue")) if n]
        return Check("Mises à jour", "Logiciels", "ok", "tous à jour" + (f" ({', '.join(notes)})" if notes else ""),
                     about=about, basis=WINDOWS)
    names = ", ".join(getattr(u, "name", "?") for u in todo[:4]) + ("…" if len(todo) > 4 else "")
    return Check("Mises à jour", "Logiciels", "warn", f"{len(todo)} à mettre à jour : {names}",
                 "Installez-les depuis la page « Mises à jour des logiciels ».", about, WINDOWS, "software")


def drivers_check(problems: list) -> Check:
    about = ("Un pilote permet à Windows de piloter un périphérique. Windows signale ceux qui sont en erreur "
             "(code du Gestionnaire de périphériques).")
    if not problems:
        return Check("Mises à jour", "Pilotes", "ok", "aucun périphérique en erreur", about=about, basis=WINDOWS)
    names = ", ".join(getattr(p, "device", "?") for p in problems[:3]) + ("…" if len(problems) > 3 else "")
    return Check("Mises à jour", "Pilotes", "warn", f"{len(problems)} périphérique(s) en erreur : {names}",
                 "Voir le détail et les solutions dans la page « Pilotes ».", about, WINDOWS, "drivers")


def optional_drivers_check(ups: list) -> Check:
    """Pilotes facultatifs de Windows Update : une information, sans effet sur la note."""
    about = ("Windows Update installe seul les pilotes indispensables et range les autres dans ses mises à jour "
             "facultatives. Un pilote ancien qui fonctionne bien n'a pas besoin d'être remplacé.")
    if not ups:
        return Check("Mises à jour", "Pilotes facultatifs", "info", "aucun proposé", about=about, basis=WINDOWS)
    names = ", ".join(getattr(u, "title", "?") for u in ups[:2]) + ("…" if len(ups) > 2 else "")
    return Check("Mises à jour", "Pilotes facultatifs", "info", f"{len(ups)} proposé(s) : {names}",
                 "À installer seulement si le matériel concerné pose problème, ou pour l'affichage et le Wi-Fi.",
                 about, WINDOWS, "drivers")


# ---------------------------------------------------------------------------------------------
# Windows : intégrité et récupération
# ---------------------------------------------------------------------------------------------
def image_check(state: str | None, is_admin: bool) -> Check:
    about = ("Windows garde une copie de référence de ses composants (le magasin WinSxS). DISM vérifie "
             "qu'elle n'est pas abîmée : c'est d'elle que SFC se sert pour réparer les fichiers système.")
    name, W = "Image Windows (DISM)", "Windows"
    if state == "Healthy":
        return Check(W, name, "ok", "aucune altération détectée", about=about, basis=WINDOWS)
    if state == "Repairable":
        return Check(W, name, "bad", "altérée, réparable",
                     "Lancez « Réparer Windows » : DISM restaure les composants depuis Windows Update, puis SFC "
                     "vérifie les fichiers système. Si DISM répond « contenu de réparation introuvable » "
                     "(0x800F0915), passez par Paramètres > Système > Récupération > « Résoudre les problèmes à "
                     "l'aide de Windows Update » : Windows se réinstalle en gardant applications, fichiers et "
                     "réglages.", about, WINDOWS, "repair")
    if state == "NonRepairable":
        return Check(W, name, "bad", "altérée, non réparable par DISM",
                     "Une réparation sur place est nécessaire : réinstaller Windows en gardant fichiers et "
                     "applications (Paramètres > Système > Récupération > « Résoudre les problèmes à l'aide de "
                     "Windows Update »).", about, WINDOWS, "recovery")
    return Check(W, name, "unknown", "non vérifiée",
                 "" if is_admin else "Lancez SUpCleaner en administrateur pour vérifier ce point.", about, WINDOWS,
                 "repair" if is_admin else "")


def restore_check(status: tuple[bool, str] | None, points: list, now: datetime, is_admin: bool = True) -> Check:
    about = ("Un point de restauration permet de revenir à l'état d'avant une installation ou un réglage "
             "qui pose problème (vos documents ne sont pas touchés).")
    name, W = "Points de restauration", "Windows"
    if status is None:
        return Check(W, name, "unknown", "non lus",
                     "" if is_admin else "Lancez SUpCleaner en administrateur pour vérifier ce point.", about, SUPCLEANER)
    protected, letter = status
    if not protected:
        return Check(W, name, "warn", f"protection désactivée sur {letter}:",
                     "Activez la protection du système pour pouvoir revenir en arrière.", about, SUPCLEANER, "restore")
    dates = [p.created for p in points if getattr(p, "created", None)]
    if not dates:
        return Check(W, name, "warn", "protection activée, aucun point",
                     "Créez un point de restauration.", about, SUPCLEANER, "restore")
    newest = max(dates)
    if newest.tzinfo is None:
        newest = newest.astimezone()
    days = (now - newest).days
    when = "aujourd'hui" if days <= 0 else f"il y a {days} j"
    return Check(W, name, "warn" if days > 30 else "ok", f"{len(dates)} point(s), le plus récent {when}",
                 "Créez un point récent avant une grosse modification." if days > 30 else "",
                 about, SUPCLEANER, "restore" if days > 30 else "")


def pitr_check(p: Pitr) -> Check:
    """Une information, sans effet sur la note : la fonction est utile, mais facultative."""
    name, W = "Restauration à un instant donné", "Windows"
    about = ("Windows 11 copie chaque jour l'état complet du disque système (Windows, applications, fichiers) et garde "
             "ces copies 72 h, pour revenir en arrière après une panne. Elles occupent 2 % du disque au plus par "
             "défaut, et jamais plus de 50 Go ; Windows les efface quand la place manque.")
    if not p.present:
        return Check(W, name, "info", "absente de cette version de Windows", about=about, basis=WINDOWS)
    if p.on is False:
        return Check(W, name, "info", "désactivée", "Facultatif : elle s'active dans Paramètres > Système > "
                     "Récupération si vous avez de la place.", about, WINDOWS, "recovery")
    value = "activée" if p.on else "réglage par défaut de Windows"
    if p.used is not None:
        value += f", {human_size(p.used)} occupés avec les points de restauration"
    return Check(W, name, "info", value, "Gardez-la : elle peut sauver le PC après une mise à jour ratée. Si la place "
                 "manque, baissez sa limite dans Paramètres > Système > Récupération plutôt que de la couper."
                 if p.on else "", about, WINDOWS, "recovery")


def privacy_check(back: list) -> Check:
    """Réglages de confidentialité réactivés : une information, sans effet sur la note."""
    about = ("Une mise à jour de Windows peut réactiver un réglage coupé. SUpCleaner compare avec ce qu'il a coupé, "
             "sans rien recouper de lui-même.")
    if not back:
        return Check("Windows", "Confidentialité", "info", "aucun réglage réactivé", about=about, basis=SUPCLEANER)
    return Check("Windows", "Confidentialité", "info", f"{len(back)} réglage(s) réactivé(s) : "
                 + ", ".join(s.label for s in back), "Coupez-les de nouveau si vous n'avez pas fait ce choix vous-même.",
                 about, SUPCLEANER, "privacy")


def fast_check(f: FastStart) -> Check:
    """Une information, sans effet sur la note : les deux choix se défendent."""
    name, P = "Démarrage rapide", "Performances"
    about = ("« Arrêter » ferme votre session mais met le cœur de Windows en veille sur le disque : l'allumage est plus "
             "rapide, mais Windows ne repart pas de zéro. « Redémarrer » le fait toujours.")
    if f.on is None:
        return Check(P, name, "unknown", "non lu", about=about, basis=WINDOWS)
    if not f.hibernation:
        return Check(P, name, "info", "désactivé (veille prolongée coupée)", about=about, basis=WINDOWS)
    value = "activé" if f.on else "désactivé"
    if f.managed:
        return Check(P, name, "info", value + " (imposé par une stratégie)", about=about, basis=WINDOWS)
    advice = ("À désactiver si le PC se comporte mal après un arrêt, ou s'il démarre aussi sous Linux. Sinon, gardez-le "
              "et cliquez sur « Redémarrer » une fois par semaine." if f.on else
              "« Arrêter » éteint vraiment Windows. L'activer accélère l'allumage, surtout avec un disque dur (HDD).")
    return Check(P, name, "info", value, advice, about, WINDOWS, "fast_off" if f.on else "fast_on")


# ---------------------------------------------------------------------------------------------
# Stockage, performances, matériel
# ---------------------------------------------------------------------------------------------
def space_check(letter: str, total: int, free: int) -> Check:
    about = ("Windows a besoin d'espace libre pour la mémoire virtuelle, les fichiers temporaires et surtout "
             "les mises à jour, qui échouent quand il manque de la place.")
    if total <= 0:
        return Check("Stockage", "Espace libre", "unknown", "non lu", about=about, basis=WINDOWS)
    pct = free / total * 100
    value = f"{letter}: {human_size(free)} libres sur {human_size(total)} ({pct:.0f} %)"
    if pct < 10:
        return Check("Stockage", "Espace libre", "bad", value,
                     "Moins de 10 % libres : c'est le seuil où l'Explorateur colore le lecteur en rouge. Libérez "
                     "de la place (Nettoyage, Doublons, Analyse du disque).", about, WINDOWS, "cleaner")
    if pct < 15 or free < 20 * 1024 ** 3:
        return Check("Stockage", "Espace libre", "warn", value,
                     "Gardez au moins 20 Go et 15 % libres pour les grosses mises à jour de Windows.", about,
                     SUPCLEANER, "disk")
    return Check("Stockage", "Espace libre", "ok", value, about=about, basis=SUPCLEANER)


def storage_sense_check(value) -> Check:
    about = ("L'Assistant Stockage de Windows vide automatiquement la Corbeille et les fichiers temporaires "
             "quand la place manque.")
    if value is None:
        return Check("Stockage", "Assistant Stockage", "info", "jamais configuré", about=about, basis=WINDOWS,
                     fix="storagesense")
    on = value == 1
    return Check("Stockage", "Assistant Stockage", "info", "activé" if on else "désactivé",
                 "" if on else "Facultatif : SUpCleaner fait ce ménage à la demande.", about, WINDOWS,
                 "" if on else "storagesense")


def font_check(font) -> Check:
    about = ("Le lissage des polices (ClearType) adoucit le bord des lettres. Sans lui, le texte paraît en escalier dans tous "
             "les programmes.")
    name = "Lissage des polices"
    if not isinstance(font, dict) or font.get("On") in (None, ""):
        return Check("Windows", name, "unknown", "réglage illisible", about=about, basis=WINDOWS)
    if str(font["On"]) == "0":
        return Check("Windows", name, "warn", "désactivé",
                     "Ouvrez l'outil de Windows, cochez « Activer ClearType », puis suivez les étapes jusqu'à la fin.",
                     about, WINDOWS, "cleartype")
    return Check("Windows", name, "ok", "activé (ClearType)" if str(font.get("Type")) == "2" else "activé (standard)",
                 about=about, basis=WINDOWS)


def temp_check(size: int | None, partial: bool = False) -> Check:
    about = ("Fichiers laissés par les installations et les programmes dans les dossiers temporaires ; "
             "ils peuvent être supprimés sans risque.")
    if size is None:
        return Check("Stockage", "Fichiers temporaires", "unknown", "non mesurés", about=about, basis=SUPCLEANER)
    v = human_size(size) + (" ou plus" if partial else "")
    if size >= 1024 ** 3:
        return Check("Stockage", "Fichiers temporaires", "warn", v, "Lancez le Nettoyage.", about, SUPCLEANER, "cleaner")
    return Check("Stockage", "Fichiers temporaires", "ok", v, about=about, basis=SUPCLEANER)


def startup_check(items: list) -> Check:
    from supcleaner.startup import KIND_FOLDER, KIND_REG
    apps = [i for i in items if i.kind in (KIND_REG, KIND_FOLDER) and i.enabled]
    about = ("Programmes lancés à l'ouverture de session. Chacun retarde le démarrage et occupe de la "
             "mémoire, même si vous ne vous en servez pas.")
    n = len(apps)
    lvl = "warn" if n > 10 else "ok"
    return Check("Performances", "Programmes au démarrage", lvl, f"{n} activé(s)",
                 "Désactivez ceux dont vous n'avez pas besoin dès l'ouverture de session." if lvl != "ok" else "",
                 about, SUPCLEANER, "startup" if lvl != "ok" else "")


def memory_check(percent: float, total: int) -> Check:
    about = ("La mémoire vive (RAM) contient les programmes ouverts. Quand elle est pleine, Windows déplace "
             "des données sur le disque, bien plus lent.")
    lvl = "bad" if percent >= 95 else "warn" if percent >= 85 else "ok"
    return Check("Performances", "Mémoire vive utilisée", lvl, f"{percent:.0f} % de {human_size(total)} (en ce moment)",
                 "Fermez ou mettez en veille les programmes inutilisés." if lvl != "ok" else "",
                 about, SUPCLEANER, "perf" if lvl != "ok" else "")


def hardware_checks(rows: list) -> list[Check]:
    """Reprend les lignes notées de la page Matériel (SMART des disques, batterie, durée d'allumage)."""
    out = []
    for r in rows:
        if r.level is None:
            continue
        if r.section.startswith("Disque"):
            disk = r.section.split(":", 1)[-1].strip()
            out.append(Check("Stockage", f"{r.label} ({disk})", r.level, r.value, r.hint, r.about,
                             WINDOWS if r.label.startswith("État") else SUPCLEANER,
                             "hardware" if r.level != "ok" else ""))
        elif r.section == "Batterie":
            out.append(Check("Matériel", f"Batterie : {r.label.lower()}", r.level, r.value, r.hint, r.about,
                             SUPCLEANER, "hardware" if r.level != "ok" else ""))
        elif r.label == "Allumé depuis":
            out.append(Check("Performances", "Dernier redémarrage", r.level, f"il y a {r.value}", r.hint,
                             REBOOT_WHY, NSA))
    return out


# ---------------------------------------------------------------------------------------------
# Note
# ---------------------------------------------------------------------------------------------
WEIGHT = {"ok": 1.0, "warn": 0.5, "bad": 0.0}


BAD_CAP = 69


def _average(checks: list[Check]) -> int | None:
    rated = [WEIGHT[c.level] for c in checks if c.level in WEIGHT]
    return round(100 * sum(rated) / len(rated)) if rated else None


def cap_reason(checks: list[Check]) -> str:
    """Dit pourquoi la note est plafonnée, ou « »."""
    average, bad = _average(checks), [c.name for c in checks if c.level == "bad"]
    if not bad or average is None or average <= BAD_CAP:
        return ""
    return f"Note plafonnée à {BAD_CAP} (au lieu de {average}) tant que ceci n'est pas corrigé : {', '.join(bad)}."


def score(checks: list[Check]) -> int | None:
    """Note sur 100 : moyenne des vérifications notées (bon 1, à surveiller 0,5, à corriger 0).

    Un seul point « à corriger » plafonne la note à 69 : un antivirus éteint ou une image Windows
    abîmée ne doit pas se noyer dans 25 lignes vertes.
    """
    s = _average(checks)
    if s is None:
        return None
    return min(s, BAD_CAP) if any(c.level == "bad" for c in checks) else s


def verdict(s: int | None, checks: list[Check]) -> str:
    bad = sum(c.level == "bad" for c in checks)
    if s is None:
        return "Bilan impossible"
    if bad:
        return f"{bad} point(s) à corriger"
    if s >= 90:
        return "Très bon état"
    if s >= 70:
        return "Bon état, quelques points à surveiller"
    return "Plusieurs points à surveiller"


def ordered(checks: list[Check]) -> list[Check]:
    return sorted(checks, key=lambda c: (CATEGORIES.index(c.category) if c.category in CATEGORIES else 99,
                                         LEVELS.index(c.level)))


# ---------------------------------------------------------------------------------------------
# Lecture réelle
# ---------------------------------------------------------------------------------------------
def temp_size(limit_s: float = 6.0, limit_files: int = 200_000) -> tuple[int, bool]:
    """Taille des dossiers temporaires (utilisateur et Windows), bornée en temps et en nombre."""
    roots = {os.environ.get("TEMP", ""), os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Temp")}
    total, count, start, partial = 0, 0, time.monotonic(), False
    for root in filter(None, roots):
        for base, dirs, files in os.walk(root, onerror=lambda e: None):
            for f in files:
                try:
                    total += os.lstat(os.path.join(base, f)).st_size
                except OSError:
                    pass
                count += 1
            if count > limit_files or time.monotonic() - start > limit_s:
                return total, True
    return total, partial


def _local() -> dict:
    import shutil
    import psutil
    drive = (os.environ.get("SystemDrive") or "C:").rstrip("\\")
    du = shutil.disk_usage(drive + "\\" if os.name == "nt" else "/")
    vm = psutil.virtual_memory()
    tsize, partial = temp_size()
    return {"letter": drive.rstrip(":"), "total": du.total, "free": du.free, "mem": vm.percent,
            "mem_total": vm.total, "temp": tsize, "temp_partial": partial}


def _unknown(category: str, name: str, err: str) -> Check:
    return Check(category, name, "unknown", "lecture impossible", f"Erreur : {err}")


def collect(is_admin: bool, progress: Callable[[str], None] | None = None,
            now: datetime | None = None) -> list[Check]:
    from supcleaner.core import ps
    from supcleaner.system import faststart, hardware, pitr, restore
    from supcleaner.updates import drivers, software
    from supcleaner import privacy, startup

    now = now or datetime.now(timezone.utc)
    steps: dict[str, tuple[str, Callable]] = {
        "windows": ("sécurité et mises à jour de Windows", lambda: (ps.run_json(SCRIPT, timeout=240) or [{}])[0]),
        "hardware": ("disques et batterie", hardware.collect),
        "startup": ("programmes au démarrage", lambda: startup.collect(with_signatures=False)[0]),
        "drivers": ("pilotes", drivers.problems),
        "optional": ("pilotes facultatifs de Windows Update", drivers.available_updates),
        "software": ("logiciels à mettre à jour", lambda: (software.list_upgrades(), software.load_ignored(),
                                                                     software.load_waiting())),
        "restore": ("points de restauration", lambda: (restore.status(), restore.list_points()) if is_admin else (None, [])),
        "pitr": ("restauration à un instant donné", lambda: pitr.status(is_admin)),
        "privacy": ("réglages de confidentialité", privacy.reverted),
        "fast": ("démarrage rapide", faststart.status),
        "local": ("espace disque, mémoire et fichiers temporaires", _local),
    }
    raw: dict[str, object] = {}
    errors: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = {pool.submit(fn): key for key, (_, fn) in steps.items()}
        for i, fut in enumerate(as_completed(futures), 1):
            key = futures[fut]
            try:
                raw[key] = fut.result()
            except Exception as e:     # une source en échec n'empêche pas les autres
                errors[key] = str(e).splitlines()[0] if str(e) else type(e).__name__
            if progress:
                progress(f"{i}/{len(steps)} : {steps[key][0]}")
    return build(raw, errors, is_admin, now)


def build(raw: dict, errors: dict, is_admin: bool, now: datetime) -> list[Check]:
    """Données brutes de collect() -> vérifications (séparé pour les tests)."""
    out: list[Check] = []
    w = raw.get("windows")
    if isinstance(w, dict):
        out += security_checks(w, is_admin)
        out += update_checks(w, now, is_admin)
        out.append(image_check(w.get("Image") or None, is_admin))
        out.append(storage_sense_check(w.get("Sense")))
        out.append(font_check(w.get("Font")))
    else:
        out.append(_unknown("Sécurité", "Sécurité de Windows", errors.get("windows", "?")))
    if "software" in raw:
        out.append(software_check(*raw["software"]))
    else:
        out.append(_unknown("Mises à jour", "Logiciels", errors.get("software", "?")))
    out.append(drivers_check(raw["drivers"]) if "drivers" in raw
               else _unknown("Mises à jour", "Pilotes", errors.get("drivers", "?")))
    out.append(optional_drivers_check(raw["optional"]) if "optional" in raw
               else _unknown("Mises à jour", "Pilotes facultatifs", errors.get("optional", "?")))
    if "restore" in raw:
        st, pts = raw["restore"]
        out.append(restore_check(st, pts, now, is_admin))
    else:
        out.append(_unknown("Windows", "Points de restauration", errors.get("restore", "?")))
    out.append(pitr_check(raw["pitr"]) if "pitr" in raw
               else _unknown("Windows", "Restauration à un instant donné", errors.get("pitr", "?")))
    out.append(privacy_check(raw["privacy"]) if "privacy" in raw
               else _unknown("Windows", "Confidentialité", errors.get("privacy", "?")))
    out.append(fast_check(raw["fast"]) if "fast" in raw
               else _unknown("Performances", "Démarrage rapide", errors.get("fast", "?")))
    loc = raw.get("local")
    if isinstance(loc, dict):
        out.append(space_check(loc["letter"], loc["total"], loc["free"]))
        out.append(temp_check(loc["temp"], loc["temp_partial"]))
        out.append(memory_check(loc["mem"], loc["mem_total"]))
    else:
        out.append(_unknown("Stockage", "Espace libre", errors.get("local", "?")))
    out.append(startup_check(raw["startup"]) if "startup" in raw
               else _unknown("Performances", "Programmes au démarrage", errors.get("startup", "?")))
    out += hardware_checks(raw["hardware"]) if "hardware" in raw else [
        _unknown("Matériel", "Disques et batterie", errors.get("hardware", "?"))]
    return ordered(out)


# ---------------------------------------------------------------------------------------------
# Dernier bilan (pour le rapport de diagnostic, anonymisé : noms et niveaux, sans valeurs)
# ---------------------------------------------------------------------------------------------
def _last_file():
    from supcleaner.core.paths import data_dir
    return data_dir() / "health_last.json"


# Vérifications dont l'état est une phrase fixe de SUpCleaner (« désactivé », « version 2.0, prête ») :
# il peut figurer dans le rapport. Les autres contiennent un nom de produit ou une mesure du PC.
SHAREABLE = {"Démarrage sécurisé", "Puce de sécurité (TPM)", "Intégrité de la mémoire",
             "Protection en temps réel", "Protection contre les falsifications",
             "Contrôle de compte d'utilisateur", "Chiffrement du disque système", "Image Windows (DISM)",
             "Redémarrage en attente"}


def save_last(checks: list[Check], when: datetime | None = None, is_admin: bool = True) -> None:
    data = {"date": (when or datetime.now()).isoformat(timespec="minutes"), "score": score(checks), "admin": is_admin,
            "checks": [{"category": c.category, "name": c.name, "level": c.level}
                       | ({"state": c.value} if c.name in SHAREABLE else {}) for c in checks]}
    from supcleaner.core import fs
    fs.write_json(_last_file(), data, indent=None)


def load_last() -> dict | None:
    try:
        return json.loads(_last_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None

