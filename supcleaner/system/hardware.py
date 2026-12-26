"""Informations matérielles (25) : processeur, mémoire, carte graphique, disques, batterie.

Tout vient des classes WMI/CIM de Windows (la base d'inventaire du système) et des
compteurs de fiabilité des disques (Get-StorageReliabilityCounter, données SMART).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from supcleaner.core import ps
from supcleaner.core.models import human_size
from supcleaner.system import faststart

SCRIPT = r"""
$o=[ordered]@{}
$cs=Get-CimInstance Win32_ComputerSystem; $os=Get-CimInstance Win32_OperatingSystem
$bios=Get-CimInstance Win32_BIOS; $bb=Get-CimInstance Win32_BaseBoard
$o.System=@{Manufacturer=$cs.Manufacturer; Model=$cs.Model; OS=$os.Caption; Build=$os.BuildNumber;
  Boot=$os.LastBootUpTime.ToUniversalTime().ToString('o'); Bios=$bios.SMBIOSBIOSVersion;
  BiosDate=$(if ($bios.ReleaseDate) { $bios.ReleaseDate.ToString('yyyy-MM-dd') }); Board="$($bb.Manufacturer) $($bb.Product)"}
$o.Cpu=@(Get-CimInstance Win32_Processor | Select-Object Name, NumberOfCores, NumberOfLogicalProcessors, MaxClockSpeed, LoadPercentage)
$o.Ram=@{Total=$cs.TotalPhysicalMemory; Slots=(Get-CimInstance Win32_PhysicalMemoryArray | Measure-Object MemoryDevices -Sum).Sum;
  Modules=@(Get-CimInstance Win32_PhysicalMemory | Select-Object Capacity, Speed, ConfiguredClockSpeed, Manufacturer, PartNumber, DeviceLocator)}
$o.Gpu=@(Get-CimInstance Win32_VideoController | Select-Object Name, DriverVersion, AdapterRAM, CurrentHorizontalResolution, CurrentVerticalResolution, CurrentRefreshRate)
$o.Disks=@(Get-PhysicalDisk | ForEach-Object { $r=$null; try { $r=$_ | Get-StorageReliabilityCounter -ErrorAction Stop } catch {}
  [pscustomobject]@{Name=$_.FriendlyName; Media="$($_.MediaType)"; Bus="$($_.BusType)"; Size=$_.Size; Health="$($_.HealthStatus)";
  Temp=$r.Temperature; TempMax=$r.TemperatureMax; Wear=$r.Wear; Hours=$r.PowerOnHours; ReadErr=$r.ReadErrorsTotal; WriteErr=$r.WriteErrorsTotal} })
$b=Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue | Select-Object -First 1
if ($b) {
  $d=(Get-CimInstance -Namespace root/wmi -ClassName BatteryStaticData -ErrorAction SilentlyContinue | Select-Object -First 1).DesignedCapacity
  $f=(Get-CimInstance -Namespace root/wmi -ClassName BatteryFullChargedCapacity -ErrorAction SilentlyContinue | Select-Object -First 1).FullChargedCapacity
  $o.Battery=@{Charge=$b.EstimatedChargeRemaining; Status=$b.BatteryStatus; Design=$d; Full=$f}
}
[pscustomobject]$o
"""

HEALTH = {"Healthy": "Bon", "Warning": "Avertissement", "Unhealthy": "Défaillant"}
MEDIA = {"SSD": "SSD", "HDD": "Disque dur (HDD)", "SCM": "Mémoire SCM", "Unspecified": "Type non précisé"}


@dataclass
class Row:
    section: str
    label: str
    value: str
    level: str | None = None   # "ok", "warn", "bad" ou None (simple information)
    hint: str = ""             # conseil lié à la valeur mesurée
    about: str = ""            # à quoi sert l'élément (rappel)


REBOOT_DAYS = 7
REBOOT_WHY = ("La NSA (agence de cybersécurité américaine) conseille de redémarrer son ordinateur au moins une fois par "
              "semaine : cela retire certains programmes malveillants qui ne vivent qu'en mémoire. Source : « Best "
              "Practices for Securing Your Home Network », NSA, 2023. Redémarrer termine aussi les mises à jour.")

ABOUT = {
    "Ordinateur": "Fabricant et modèle : c'est avec eux qu'on trouve pilotes, BIOS et pièces sur le site du fabricant.",
    "Windows": "Édition et numéro de build : le build identifie la version exacte installée.",
    "Carte mère": "Circuit principal qui relie tous les composants ; sa référence sert à trouver le bon BIOS.",
    "BIOS / UEFI": "Micrologiciel qui démarre le PC avant Windows. Le fabricant publie parfois des mises à "
                   "jour (sécurité, batterie, stabilité), à installer avec son outil officiel.",
    "Allumé depuis": "Temps écoulé depuis le dernier vrai redémarrage. " + REBOOT_WHY,
    "Démarrage rapide": "« Arrêter » met alors le cœur de Windows en veille sur le disque au lieu de le fermer : "
                        "l'allumage est plus rapide, mais seul « Redémarrer » repart de zéro.",
    "Modèle (processeur)": "Le processeur (CPU) exécute les programmes : c'est le « cerveau » du PC.",
    "Cœurs / fils": "Un cœur est une unité de calcul indépendante. Un cœur qui gère deux fils d'exécution "
                    "(hyperthreading) peut traiter deux tâches à la fois.",
    "Fréquence de base": "Vitesse tenue en continu (en milliards de cycles par seconde). Le processeur "
                         "monte plus haut quand la température et l'alimentation le permettent (turbo).",
    "Charge actuelle": "Part de la puissance du processeur utilisée à l'instant de la lecture.",
    "Utilisable par Windows": "La mémoire vive (RAM) contient les programmes ouverts. Une petite partie "
                              "est réservée au matériel, dont la puce graphique intégrée.",
    "Barrettes": "La RAM est montée sur des barrettes. Deux barrettes identiques fonctionnent en double "
                 "canal : le débit est doublé.",
    "Barrette": "Capacité, vitesse en millions de transferts par seconde (MT/s), fabricant et référence.",
    "Modèle (carte graphique)": "La carte graphique (GPU) calcule l'image : affichage, vidéo, jeux.",
    "Version du pilote": "Logiciel qui permet à Windows d'utiliser la carte ; les versions récentes "
                         "corrigent des bugs et améliorent les performances en jeu.",
    "Mémoire dédiée": "Mémoire réservée à la carte graphique. Une puce intégrée emprunte en plus une "
                      "partie de la RAM selon les besoins.",
    "Affichage": "Résolution (nombre de points à l'écran) et fréquence (images affichées par seconde).",
    "Type": "SSD : mémoire flash, rapide, sans pièce mobile. HDD : disque mécanique à plateaux. NVMe : "
            "SSD relié directement au processeur, le type le plus rapide.",
    "État (Windows)": "Verdict de Windows d'après SMART, l'autodiagnostic intégré au disque.",
    "Usure": "Part de la quantité d'écritures garantie par le fabricant déjà consommée.",
    "Température": "Au-delà du seuil du fabricant, le disque ralentit pour se protéger.",
    "Heures de fonctionnement": "Temps total passé sous tension depuis la fabrication du disque.",
    "Erreurs de lecture/écriture": "Erreurs rencontrées en lisant ou en écrivant ; elles doivent rester à 0.",
    "Données SMART": "SMART : compteurs internes du disque (usure, température, erreurs).",
    "Charge": "Niveau actuel de la batterie.",
    "Capacité restante": "Énergie que la batterie peut stocker aujourd'hui, comparée à sa capacité neuve.",
    "Cycles de charge": "Un cycle = l'équivalent d'une charge complète. Une batterie de portable est "
                        "souvent prévue pour 300 à 1000 cycles.",
}


def about_for(section: str, label: str) -> str:
    if label == "Modèle":
        return ABOUT["Modèle (processeur)" if section == "Processeur" else "Modèle (carte graphique)"]
    if section == "Mémoire" and label not in ABOUT:
        return ABOUT["Barrette"]
    return ABOUT.get(label, "")


def _list(v) -> list:
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def _num(v) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def reboot_hint(fast: faststart.FastStart | None) -> str:
    text = "Plus d'une semaine : cliquez sur « Redémarrer » dans le menu Démarrer."
    if fast is not None and fast.on is False:
        return text + " Le démarrage rapide étant désactivé, « Arrêter » puis rallumer convient aussi."
    return text + (" « Arrêter » ne suffit pas quand le démarrage rapide de Windows est actif, car le cœur de Windows "
                   "est alors mis en veille au lieu d'être relancé.")


def parse(data: dict, now: datetime | None = None, fast: faststart.FastStart | None = None) -> list[Row]:
    now = now or datetime.now(timezone.utc)
    rows: list[Row] = []
    s = data.get("System") or {}
    rows += [Row("Système", "Ordinateur", f"{s.get('Manufacturer', '')} {s.get('Model', '')}".strip()),
             Row("Système", "Windows", f"{s.get('OS', '')} (build {s.get('Build', '?')})"),
             Row("Système", "Carte mère", str(s.get("Board") or "").strip()),
             Row("Système", "BIOS / UEFI", f"{s.get('Bios', '')} du {s.get('BiosDate') or '?'}")]
    try:
        boot = datetime.fromisoformat(str(s.get("Boot")))
        if boot.tzinfo is None:
            boot = boot.replace(tzinfo=timezone.utc)
        days = (now - boot).total_seconds() / 86400
        rows.append(Row("Système", "Allumé depuis", f"{days:.1f} jours", "warn" if days > REBOOT_DAYS else "ok",
                        reboot_hint(fast) if days > REBOOT_DAYS else ""))
    except ValueError:
        pass
    if fast is not None and fast.on is not None:
        rows.append(Row("Système", "Démarrage rapide", "activé" if fast.on else "désactivé"))

    for c in _list(data.get("Cpu")):
        rows.append(Row("Processeur", "Modèle", str(c.get("Name") or "").strip()))
        rows.append(Row("Processeur", "Cœurs / fils",
                        f"{c.get('NumberOfCores')} cœurs, {c.get('NumberOfLogicalProcessors')} fils d'exécution"))
        if _num(c.get("MaxClockSpeed")):
            rows.append(Row("Processeur", "Fréquence de base", f"{c['MaxClockSpeed'] / 1000:.2f} GHz"))
        if _num(c.get("LoadPercentage")) is not None:
            rows.append(Row("Processeur", "Charge actuelle", f"{c['LoadPercentage']} %"))

    ram = data.get("Ram") or {}
    mods = _list(ram.get("Modules"))
    if _num(ram.get("Total")):
        rows.append(Row("Mémoire", "Utilisable par Windows", human_size(int(ram["Total"]))))
    if mods:
        slots = _num(ram.get("Slots"))
        free = f", {int(slots) - len(mods)} emplacement(s) libre(s)" if slots and slots >= len(mods) else ""
        rows.append(Row("Mémoire", "Barrettes", f"{len(mods)} installée(s){free}"))
    for m in mods:
        speed = m.get("ConfiguredClockSpeed") or m.get("Speed")
        rows.append(Row("Mémoire", str(m.get("DeviceLocator") or "Barrette"),
                        f"{human_size(int(m.get('Capacity') or 0))}, {speed} MT/s, "
                        f"{str(m.get('Manufacturer') or '').strip()} {str(m.get('PartNumber') or '').strip()}".strip(", ")))

    for g in _list(data.get("Gpu")):
        rows.append(Row("Carte graphique", "Modèle", str(g.get("Name") or "")))
        rows.append(Row("Carte graphique", "Version du pilote", str(g.get("DriverVersion") or "?")))
        vram = _num(g.get("AdapterRAM"))
        if vram:
            # Champ 32 bits de Windows : plafonné à 4 Go ; les puces intégrées partagent la mémoire vive
            rows.append(Row("Carte graphique", "Mémoire dédiée",
                            "4 Go ou plus" if vram >= 4 * 1024 ** 3 - 1 else human_size(int(vram))))
        if g.get("CurrentHorizontalResolution"):
            rows.append(Row("Carte graphique", "Affichage", f"{g['CurrentHorizontalResolution']} × "
                            f"{g.get('CurrentVerticalResolution')} à {g.get('CurrentRefreshRate')} Hz"))

    for d in _list(data.get("Disks")):
        sec = f"Disque : {d.get('Name') or '?'}"
        rows.append(Row(sec, "Type", f"{MEDIA.get(str(d.get('Media')), d.get('Media'))}, "
                                     f"{d.get('Bus')}, {human_size(int(d.get('Size') or 0))}"))
        h = str(d.get("Health") or "")
        rows.append(Row(sec, "État (Windows)", HEALTH.get(h, h or "?"), "ok" if h == "Healthy" else "bad",
                        "" if h == "Healthy" else "Sauvegardez vos données sans attendre."))
        wear = _num(d.get("Wear"))
        if wear is not None:
            lvl = "bad" if wear >= 95 else "warn" if wear >= 80 else "ok"
            rows.append(Row(sec, "Usure", f"{wear:.0f} % de l'endurance prévue", lvl,
                            "Part de la quantité d'écritures garantie par le fabricant déjà consommée."))
        t = _num(d.get("Temp"))
        if t:
            lvl = "bad" if t >= 80 else "warn" if t >= 70 else "ok"
            mx = _num(d.get("TempMax"))
            rows.append(Row(sec, "Température", f"{t:.0f} °C" + (f" (seuil du fabricant {mx:.0f} °C)" if mx else ""),
                            lvl))
        hours = _num(d.get("Hours"))
        if hours is not None:
            rows.append(Row(sec, "Heures de fonctionnement", f"{hours:.0f} h ({hours / 24:.0f} jours)"))
        errs = sum(int(d.get(k) or 0) for k in ("ReadErr", "WriteErr"))
        if d.get("ReadErr") is not None or d.get("WriteErr") is not None:
            rows.append(Row(sec, "Erreurs de lecture/écriture", str(errs), "ok" if errs == 0 else "warn"))
        if wear is None and t is None:
            rows.append(Row(sec, "Données SMART", "non disponibles", None,
                            "Lancez SUpCleaner en administrateur ; certains disques (USB) ne les transmettent pas."))

    b = data.get("Battery")
    if b:
        rows.append(Row("Batterie", "Charge", f"{b.get('Charge')} %" + (" (sur secteur)" if b.get("Status") == 2 else "")))
        if _num(b.get("Cycles")):
            rows.append(Row("Batterie", "Cycles de charge", str(int(b["Cycles"]))))
        des, full = _num(b.get("Design")), _num(b.get("Full"))
        if des and full:
            wear = max(0.0, 1 - full / des) * 100
            lvl = "bad" if wear >= 50 else "warn" if wear >= 30 else "ok"
            rows.append(Row("Batterie", "Capacité restante", f"{full / des * 100:.0f} % de la capacité d'origine "
                            f"({full / 1000:.1f} sur {des / 1000:.1f} Wh)", lvl,
                            "Une batterie perd de la capacité avec les cycles et la chaleur ; sous 70 %, "
                            "l'autonomie baisse nettement." if lvl != "ok" else ""))
    out = [r for r in rows if r.value]
    for r in out:
        r.about = about_for(r.section, r.label)
    return out


def parse_battery_report(xml_text: str) -> dict:
    """Capacités lues dans le rapport « powercfg /batteryreport /xml » (en mWh)."""
    # Sécurité (B405, B314) : XML produit localement par powercfg.exe de Windows, pas une source externe
    import xml.etree.ElementTree as ET  # nosec B405
    try:
        root = ET.fromstring(xml_text)  # nosec B314
    except ET.ParseError:
        return {}
    def find(tag: str):
        for el in root.iter():
            text = (el.text or "").strip()
            if el.tag.rsplit("}", 1)[-1] == tag and text.isdigit():
                return int(text)
        return None
    out = {k: v for k, v in (("Design", find("DesignCapacity")), ("Full", find("FullChargeCapacity")),
                             ("Cycles", find("CycleCount"))) if v}
    return out


def _battery_from_powercfg() -> dict:
    """Seconde source quand WMI ne donne pas les capacités (fréquent sur les portables HP)."""
    import os
    import subprocess  # nosec B404
    import tempfile
    from supcleaner.core.sysbin import POWERCFG
    out = os.path.join(tempfile.gettempdir(), "supcleaner-battery.xml")
    try:
        # Sécurité (B603) : powercfg.exe de System32, arguments fixes
        subprocess.run([POWERCFG, "/batteryreport", "/xml", "/output", out, "/duration", "1"],  # nosec B603
                       capture_output=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        with open(out, encoding="utf-8", errors="replace") as f:
            return parse_battery_report(f.read())
    except (OSError, subprocess.SubprocessError):
        return {}
    finally:
        try:
            os.remove(out)
        except OSError:
            pass


def collect() -> list[Row]:
    rows = ps.run_json(SCRIPT, timeout=180)
    data = rows[0] if rows else {}
    bat = data.get("Battery")
    if isinstance(bat, dict) and not (bat.get("Design") and bat.get("Full")):
        bat.update(_battery_from_powercfg())
    return parse(data, fast=faststart.status())
