"""(9) Gestion du démarrage : registre Run, dossiers Démarrage, tâches planifiées, services.

Activer/désactiver utilise le même mécanisme que le Gestionnaire des tâches de Windows
(clés StartupApproved) : c'est réversible et Windows l'affiche à l'identique.
Les suppressions sont sauvegardées et peuvent être annulées (« Restaurer »).
"""
from __future__ import annotations

import json
import ntpath
import os
import shutil
import struct
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from supcleaner.core import fs, ps, registry
from supcleaner.core.paths import data_dir, expand, expand_vars
from supcleaner.core.sysbin import PS_SC
from supcleaner.core.winfiles import describe, exe_from_command

RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUNONCE = r"Software\Microsoft\Windows\CurrentVersion\RunOnce"
APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved"
USER_FOLDER = r"%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
COMMON_FOLDER = r"%PROGRAMDATA%\Microsoft\Windows\Start Menu\Programs\StartUp"

KIND_REG, KIND_FOLDER, KIND_TASK, KIND_SERVICE = "Registre", "Dossier Démarrage", "Tâche planifiée", "Service"


@dataclass
class StartupItem:
    kind: str
    name: str
    command: str
    enabled: bool
    scope: str                  # "Utilisateur" ou "Tous les utilisateurs"
    location: str               # emplacement lisible
    admin: bool = False         # modification réservée à l'administrateur
    can_toggle: bool = True
    exe: str = ""
    company: str = ""
    signed: str = ""
    signer: str = ""
    # Données techniques pour agir
    hive: str = ""
    key: str = ""
    view: int = 64
    approved_key: str = ""
    file: str = ""
    task_path: str = ""
    service: str = ""
    start_mode: str = ""        # services : Auto, Manual, Disabled
    delayed: bool = False
    extra: dict = field(default_factory=dict)
    display: str = ""           # nom lisible (description du fichier), comme CCleaner

    def __post_init__(self):
        if not self.display:
            self.display = self.name

    @property
    def missing(self) -> bool:
        """L'élément lance un programme qui n'est plus sur le disque : il ne sert plus à rien.

        Vrai seulement si Windows répond « introuvable » : un accès refusé ne prouve rien.
        """
        exe = expand_vars(self.exe)
        if self.signed or not ntpath.isabs(exe):
            return False
        try:
            os.lstat(exe)
        except (FileNotFoundError, NotADirectoryError):
            return True
        except OSError:
            pass
        return False

    @property
    def uid(self) -> str:
        return f"{self.kind}|{self.hive}|{self.key}|{self.view}|{self.file}|{self.task_path}|{self.service}|{self.name}"


# ---------------------------------------------------------------------------
# StartupApproved : octet 0 pair = activé, impair = désactivé (+ FILETIME)
# ---------------------------------------------------------------------------
def approved_enabled(data) -> bool:
    if not isinstance(data, (bytes, bytearray)) or not data:
        return True
    return data[0] % 2 == 0


def approved_value(enabled: bool) -> bytes:
    if enabled:
        return b"\x02" + b"\x00" * 11
    filetime = int((time.time() + 11644473600) * 10_000_000)
    return b"\x03\x00\x00\x00" + struct.pack("<Q", filetime)


# ---------------------------------------------------------------------------
# Collecte
# ---------------------------------------------------------------------------
def _registry_items() -> list[StartupItem]:
    R = registry.REG
    items = []
    sources = [  # ruche, clé, vue, clé StartupApproved, portée
        ("HKCU", RUN, 64, "Run", "Utilisateur"),
        ("HKLM", RUN, 64, "Run", "Tous les utilisateurs"),
        ("HKLM", RUN, 32, "Run32", "Tous les utilisateurs"),
    ]
    for hive, key, view, appr, scope in sources:
        approved = R.values(hive, f"{APPROVED}\\{appr}")
        for name, cmd in R.values(hive, key, view).items():
            if not name or not isinstance(cmd, str):
                continue
            items.append(StartupItem(
                kind=KIND_REG, name=name, command=cmd, enabled=approved_enabled(approved.get(name)),
                scope=scope, location=f"{hive}\\{'WOW6432Node ' if view == 32 else ''}Run",
                admin=hive == "HKLM", exe=exe_from_command(cmd), hive=hive, key=key, view=view,
                approved_key=f"{APPROVED}\\{appr}"))
    for hive in ("HKCU", "HKLM"):
        for name, cmd in R.values(hive, RUNONCE).items():
            if name and isinstance(cmd, str):
                items.append(StartupItem(
                    kind=KIND_REG, name=name, command=cmd, enabled=True,
                    scope="Utilisateur" if hive == "HKCU" else "Tous les utilisateurs",
                    location=f"{hive}\\RunOnce (une seule fois)", admin=hive == "HKLM",
                    can_toggle=False, exe=exe_from_command(cmd), hive=hive, key=RUNONCE))
    return items


def _folder_items() -> list[StartupItem]:
    R = registry.REG
    items = []
    for folder, hive, scope in ((USER_FOLDER, "HKCU", "Utilisateur"),
                                (COMMON_FOLDER, "HKLM", "Tous les utilisateurs")):
        d = Path(expand(folder))
        if not d.is_dir():
            continue
        approved = R.values(hive, f"{APPROVED}\\StartupFolder")
        for f in sorted(d.iterdir()):
            if f.name.lower() == "desktop.ini" or not f.is_file():
                continue
            items.append(StartupItem(
                kind=KIND_FOLDER, name=f.stem, command=str(f), enabled=approved_enabled(approved.get(f.name)),
                scope=scope, location=f"Dossier Démarrage ({scope.lower()})", admin=hive == "HKLM",
                exe=str(f), hive=hive, approved_key=f"{APPROVED}\\StartupFolder", file=str(f)))
    return items


_TASKS_PS = r"""
Get-ScheduledTask | Where-Object {
  $_.Triggers | Where-Object { $_.CimClass.CimClassName -in @('MSFT_TaskLogonTrigger','MSFT_TaskBootTrigger') }
} | ForEach-Object {
  [pscustomobject]@{
    Name = $_.TaskName; Path = $_.TaskPath; State = [string]$_.State; Author = [string]$_.Author
    Exec = (($_.Actions | Where-Object { $_.Execute } | ForEach-Object { ($_.Execute + ' ' + $_.Arguments).Trim() }) -join ' ; ')
    Boot = [bool]($_.Triggers | Where-Object { $_.CimClass.CimClassName -eq 'MSFT_TaskBootTrigger' })
  }
}
"""


def _task_items(include_microsoft: bool) -> list[StartupItem]:
    items = []
    for t in ps.run_json(_TASKS_PS):
        path = t.get("Path") or "\\"
        if not include_microsoft and path.lower().startswith("\\microsoft\\"):
            continue
        cmd = t.get("Exec") or ""
        items.append(StartupItem(
            kind=KIND_TASK, name=t["Name"], command=cmd, enabled=t.get("State") != "Disabled",
            scope="Démarrage du PC" if t.get("Boot") else "Ouverture de session",
            location=f"Tâche {path}", admin=True, exe=exe_from_command(cmd.split(" ; ")[0]),
            task_path=path, extra={"author": t.get("Author") or ""}))
    return items


_SERVICES_PS = r"""
Get-CimInstance Win32_Service | ForEach-Object {
  [pscustomobject]@{ Name=$_.Name; Display=$_.DisplayName; Mode=[string]$_.StartMode; State=[string]$_.State;
                     Path=[string]$_.PathName; Delayed=[bool]$_.DelayedAutoStart }
}
"""


def _service_items(include_windows: bool) -> list[StartupItem]:
    windir = os.environ.get("WINDIR", r"C:\Windows").lower()
    items = []
    for s in ps.run_json(_SERVICES_PS):
        exe = exe_from_command(s.get("Path") or "")
        if not include_windows and (not exe or exe.lower().startswith(windir)):
            continue
        mode = s.get("Mode") or ""
        items.append(StartupItem(
            kind=KIND_SERVICE, name=s.get("Display") or s["Name"], command=s.get("Path") or "",
            enabled=mode == "Auto", scope=f"{_MODE_FR.get(mode, mode)}{' (différé)' if s.get('Delayed') else ''}"
                                          f", {('en cours' if s.get('State') == 'Running' else 'arrêté')}",
            location="Services Windows", admin=True, exe=exe, service=s["Name"], start_mode=mode,
            delayed=bool(s.get("Delayed"))))
    return items


_MODE_FR = {"Auto": "Automatique", "Manual": "Manuel", "Disabled": "Désactivé", "Boot": "Démarrage", "System": "Système"}


def collect(include_microsoft_tasks: bool = False, include_windows_services: bool = False,
            with_signatures: bool = True) -> tuple[list[StartupItem], list[str]]:
    """Renvoie (éléments, erreurs). Chaque source est indépendante."""
    items: list[StartupItem] = []
    errors: list[str] = []
    for label, fn in (("registre", _registry_items), ("dossiers", _folder_items),
                      ("tâches", lambda: _task_items(include_microsoft_tasks)),
                      ("services", lambda: _service_items(include_windows_services))):
        try:
            items += fn()
        except Exception as e:  # une source en échec n'empêche pas les autres
            errors.append(f"{label} : {e}")
    if with_signatures:
        info = describe([i.exe for i in items])
        for i in items:
            fi = info.get(i.exe)
            if fi:
                i.company, i.signed, i.signer = fi.company, fi.signed, fi.signer
                if fi.description and i.kind in (KIND_REG, KIND_FOLDER):
                    i.display = fi.description
                if fi.target:  # raccourci .lnk résolu
                    i.command = f"{i.command}  →  {fi.target}"
    return items, errors


# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------
def set_enabled(item: StartupItem, enabled: bool) -> None:
    R = registry.REG
    if item.kind == KIND_REG:
        if not item.can_toggle:
            raise ValueError("Les entrées RunOnce ne peuvent pas être désactivées, seulement supprimées.")
        R.set_binary(item.hive, item.approved_key, item.name, approved_value(enabled))
    elif item.kind == KIND_FOLDER:
        R.set_binary(item.hive, item.approved_key, Path(item.file).name, approved_value(enabled))
    elif item.kind == KIND_TASK:
        verb = "Enable" if enabled else "Disable"
        ps.run(f"{verb}-ScheduledTask -TaskPath {ps.quote(item.task_path)} -TaskName {ps.quote(item.name)} | Out-Null")
    elif item.kind == KIND_SERVICE:
        set_service_mode(item, "Auto" if enabled else "Manual")
    item.enabled = enabled


def set_service_mode(item: StartupItem, mode: str) -> None:
    """mode : Auto, AutoDelayed, Manual, Disabled. L'ancien mode est mémorisé pour « Rétablir »."""
    _remember_service(item)
    sc_mode = {"Auto": "auto", "AutoDelayed": "delayed-auto", "Manual": "demand", "Disabled": "disabled"}[mode]
    ps.run(f"{PS_SC} config {ps.quote(item.service)} start= {sc_mode} | Out-Null; "
           f"if ($LASTEXITCODE) {{ throw 'sc.exe a échoué ({sc_mode})' }}")
    item.start_mode = "Auto" if mode == "AutoDelayed" else mode
    item.delayed = mode == "AutoDelayed"
    item.enabled = item.start_mode == "Auto"


# --- Sauvegardes (suppression réversible) -----------------------------------
def _backup_file() -> Path:
    return data_dir() / "startup_backup.json"


def _load_backups() -> list[dict]:
    p = _backup_file()
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
    return []


def _save_backups(rows: list[dict]) -> None:
    fs.write_json(_backup_file(), rows)


def _remember_service(item: StartupItem) -> None:
    rows = _load_backups()
    if not any(r.get("kind") == KIND_SERVICE and r["item"]["service"] == item.service for r in rows):
        rows.append({"kind": KIND_SERVICE, "date": datetime.now().isoformat(timespec="seconds"),
                     "item": asdict(item), "mode": "AutoDelayed" if item.delayed and item.start_mode == "Auto"
                     else item.start_mode})
        _save_backups(rows)


def delete(item: StartupItem) -> None:
    """Supprime un élément. La sauvegarde est écrite AVANT : si elle échoue, rien n'est supprimé."""
    R = registry.REG
    rows = _load_backups()
    rec = {"kind": item.kind, "date": datetime.now().isoformat(timespec="seconds"), "item": asdict(item)}
    if item.kind == KIND_REG:
        rec["value"] = R.values(item.hive, item.key, item.view).get(item.name, item.command)
        _save_backups(rows + [rec])
        R.delete_value(item.hive, item.key, item.name, item.view)
        if item.approved_key and item.name in R.values(item.hive, item.approved_key):
            R.delete_value(item.hive, item.approved_key, item.name)
    elif item.kind == KIND_FOLDER:
        dest_dir = data_dir() / "startup_backup"
        dest_dir.mkdir(exist_ok=True)
        dest = dest_dir / f"{datetime.now():%Y%m%d%H%M%S}_{Path(item.file).name}"
        rec["moved_to"] = str(dest)
        _save_backups(rows + [rec])
        shutil.move(item.file, dest)
    elif item.kind == KIND_TASK:
        xml = ps.run(f"Export-ScheduledTask -TaskPath {ps.quote(item.task_path)} -TaskName {ps.quote(item.name)}")
        rec["xml"] = xml
        _save_backups(rows + [rec])
        ps.run(f"Unregister-ScheduledTask -TaskPath {ps.quote(item.task_path)} "
               f"-TaskName {ps.quote(item.name)} -Confirm:$false")
    else:
        raise ValueError("Un service ne se supprime pas ici : passez-le en Manuel ou Désactivé.")


def backups() -> list[dict]:
    return _load_backups()


def restore(index: int) -> None:
    rows = _load_backups()
    rec = rows[index]
    it = rec["item"]
    R = registry.REG
    if rec["kind"] == KIND_REG:
        # une commande avec %VARIABLE% doit retrouver le type qui les développe, sinon elle ne démarre plus
        R.set_string(it["hive"], it["key"], it["name"], rec["value"], it["view"], expand="%" in rec["value"])
    elif rec["kind"] == KIND_FOLDER:
        shutil.move(rec["moved_to"], it["file"])
    elif rec["kind"] == KIND_TASK:
        tmp = data_dir() / "_task_restore.xml"
        tmp.write_text(rec["xml"], encoding="utf-16")
        ps.run(f"Register-ScheduledTask -TaskPath {ps.quote(it['task_path'])} -TaskName {ps.quote(it['name'])} "
               f"-Xml (Get-Content -LiteralPath {ps.quote(str(tmp))} -Raw) | Out-Null")
        tmp.unlink(missing_ok=True)
    elif rec["kind"] == KIND_SERVICE:
        item = StartupItem(**{k: v for k, v in it.items()})
        sc_mode = {"Auto": "auto", "AutoDelayed": "delayed-auto", "Manual": "demand", "Disabled": "disabled"}.get(
            rec["mode"], "demand")
        ps.run(f"{PS_SC} config {ps.quote(item.service)} start= {sc_mode} | Out-Null; "
               f"if ($LASTEXITCODE) {{ throw 'sc.exe a échoué ({sc_mode})' }}")
    rows.pop(index)
    _save_backups(rows)
