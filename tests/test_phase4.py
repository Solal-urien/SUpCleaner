"""Phase 4 : points de restauration, matériel, optimisation et effacement des disques."""
import sys
import threading
from datetime import datetime, timezone

import pytest

from supcleaner.system import disks, hardware, restore, wipe
from supcleaner.core.stream import run_stream


# ------------------------------------------------------------ points de restauration
ROWS = [{"SequenceNumber": 12, "Description": "Windows Update", "RestorePointType": 0,
         "Created": "2026-12-01T10:00:00.0000000+01:00"},
        {"SequenceNumber": 14, "Description": "SUpCleaner", "RestorePointType": 12,
         "Created": "2026-12-12T21:00:00.0000000+01:00"},
        {"SequenceNumber": 13, "Description": "Pilote", "RestorePointType": 10, "Created": "n/a"}]


def test_points_sorted_and_typed():
    pts = restore.parse_points(ROWS)
    assert [p.seq for p in pts] == [12, 13, 14]
    assert pts[1].kind == "Installation de pilote" and pts[1].created is None
    assert pts[2].kind == "Modification des paramètres" and pts[2].created.day == 12


def test_newest_point_is_never_deleted():
    pts = restore.parse_points(ROWS)
    removed = []
    done = restore.delete([12, 14, 99], pts, remover=removed.append)
    assert done == removed == [12]          # 14 = le plus récent, 99 = inconnu


def test_delete_with_no_points_is_noop():
    assert restore.delete([1], [], remover=lambda s: pytest.fail("ne doit rien supprimer")) == []


def test_protection_status_reads_volume_list():
    vol = r"\\?\Volume{1234}\:(C%3A)"
    assert restore.parse_status({"Volumes": [vol], "System": "C:"}) == (True, "C")
    assert restore.parse_status({"Volumes": [r"\\?\Volume{9}\:(D%3A)"], "System": "C:"}) == (False, "C")
    assert restore.parse_status({}) == (False, "C")


def test_create_script_always_restores_frequency():
    s = restore.create_script("Avant l'essai")
    assert "Set-ItemProperty $k -Name $n -Value 0" in s
    assert s.index("try {") < s.index("Checkpoint-Computer") < s.index("finally {")
    assert "Remove-ItemProperty" in s and "-Value $old" in s       # état d'avant remis, même en cas d'erreur
    assert "'Avant l''essai'" in s                                  # apostrophe protégée


def test_enable_rejects_bad_letter():
    with pytest.raises(ValueError):
        restore.enable("C:; Remove-Item")


# ---------------------------------------------------------------------- matériel
HW = {
    "System": {"Manufacturer": "HP", "Model": "Laptop 15s", "OS": "Windows 11 Famille", "Build": "26200",
               "Boot": "2026-11-20T08:00:00+00:00", "Bios": "F.20", "BiosDate": "2025-03-01", "Board": "HP 8A4B"},
    "Cpu": [{"Name": "12th Gen Intel(R) Core(TM) i5-1235U", "NumberOfCores": 10, "NumberOfLogicalProcessors": 12,
             "MaxClockSpeed": 1300, "LoadPercentage": 7}],
    "Ram": {"Total": 16 * 1024 ** 3 - 300 * 1024 ** 2, "Slots": 2,
            "Modules": [{"Capacity": 8 * 1024 ** 3, "Speed": 3200, "ConfiguredClockSpeed": 3200,
                         "Manufacturer": "Samsung", "PartNumber": "M471A1 ", "DeviceLocator": "DIMM 0"},
                        {"Capacity": 8 * 1024 ** 3, "Speed": 3200, "Manufacturer": "Samsung",
                         "PartNumber": "M471A1", "DeviceLocator": "DIMM 1"}]},
    "Gpu": {"Name": "Intel(R) Iris(R) Xe Graphics", "DriverVersion": "31.0.101.5186", "AdapterRAM": 4294967295,
            "CurrentHorizontalResolution": 1920, "CurrentVerticalResolution": 1080, "CurrentRefreshRate": 60},
    "Disks": [{"Name": "WD PC SN740", "Media": "SSD", "Bus": "NVMe", "Size": 512 * 10 ** 9, "Health": "Healthy",
               "Temp": 41, "TempMax": 84, "Wear": 3, "Hours": 2400, "ReadErr": 0, "WriteErr": 0},
              {"Name": "Clé USB", "Media": "Unspecified", "Bus": "USB", "Size": 32 * 10 ** 9, "Health": "Warning"}],
    "Battery": {"Charge": 80, "Status": 2, "Design": 41000, "Full": 26000},
}


def rows_by(rows, section, label):
    return next(r for r in rows if r.section == section and r.label == label)


def test_hardware_parse():
    rows = hardware.parse(HW, now=datetime(2026, 12, 12, 8, tzinfo=timezone.utc))
    assert rows_by(rows, "Système", "Allumé depuis").level == "warn"            # 22 jours sans redémarrage
    assert "2 installée(s), 0 emplacement(s) libre(s)" == rows_by(rows, "Mémoire", "Barrettes").value
    assert rows_by(rows, "Carte graphique", "Mémoire dédiée").value == "4 Go ou plus"
    assert rows_by(rows, "Processeur", "Fréquence de base").value == "1.30 GHz"
    ssd = "Disque : WD PC SN740"
    assert rows_by(rows, ssd, "État (Windows)").level == "ok" and rows_by(rows, ssd, "Usure").level == "ok"
    assert rows_by(rows, ssd, "Température").value.startswith("41 °C")
    usb = "Disque : Clé USB"
    assert rows_by(rows, usb, "État (Windows)").level == "bad"
    assert rows_by(rows, usb, "Données SMART").value == "non disponibles"
    bat = rows_by(rows, "Batterie", "Capacité restante")
    assert bat.level == "warn" and bat.value.startswith("63 %")                  # 26 / 41 Wh


def test_hardware_parse_tolerates_missing_parts():
    rows = hardware.parse({"System": {"Boot": "pas une date"}})
    assert all(r.value for r in rows)
    assert not any(r.section == "Batterie" for r in rows)


def test_worn_disk_levels():
    d = dict(HW["Disks"][0], Wear=96, Temp=75)
    rows = hardware.parse({"Disks": [d]})
    assert rows_by(rows, "Disque : WD PC SN740", "Usure").level == "bad"
    assert rows_by(rows, "Disque : WD PC SN740", "Température").level == "warn"


# ---------------------------------------------------------------------- disques
VOLS = [{"Letter": "D", "Label": "Données", "FS": "NTFS", "Size": 10, "Free": 5, "Type": "Fixed",
         "Media": "HDD", "Bus": "SATA", "System": False},
        {"Letter": "C", "Label": "", "FS": "NTFS", "Size": 100, "Free": 40, "Type": "Fixed",
         "Media": "SSD", "Bus": "NVMe", "System": True},
        {"Letter": "E", "Label": "USB", "FS": "FAT32", "Size": 8, "Free": 8, "Type": "Removable",
         "Media": "Unspecified", "Bus": "USB", "System": False},
        {"Letter": "", "Label": "Récupération"}]


def test_volumes_parse_and_actions():
    v = disks.parse_volumes(VOLS)
    assert [x.letter for x in v] == ["C", "D", "E"]
    assert v[0].system and v[0].kind == "SSD" and disks.action_for(v[0]).startswith("TRIM")
    assert disks.action_for(v[1]) == "Défragmentation"
    assert v[2].kind == "Type inconnu amovible" and disks.action_for(v[2]) == "Choisie par Windows"


@pytest.mark.parametrize("text,expected", [
    ("NTFS DisableDeleteNotify = 0  (Allows TRIM operations to be sent to the storage device)\n"
     "ReFS DisableDeleteNotify = 0", True),
    ("NTFS DisableDeleteNotify = 1  (Désactivé)\nReFS DisableDeleteNotify = 0", False),
    ("DisableDeleteNotify = 0", True),
    ("Erreur : accès refusé.", None),
])
def test_trim_parse(text, expected):
    assert disks.parse_trim(text) is expected


def test_schedule_never_run():
    s = disks.parse_schedule({"State": "Ready", "Last": "1999-11-30T00:00:00", "Next": "2026-12-19T01:00:00"})
    assert s.enabled and s.last is None and s.next.year == 2026
    assert disks.parse_schedule({"State": "Disabled", "Last": "2026-12-01T00:00:00"}).enabled is False
    assert disks.parse_schedule(None) is None


def test_optimize_args_reject_injection():
    with pytest.raises(ValueError):
        disks.optimize_args("C; Format-Volume")
    assert "Optimize-Volume -DriveLetter C -Verbose" in disks.optimize_args("c")[-1]


# ---------------------------------------------------------------------- effacement
def test_wipe_args_and_passes():
    assert wipe.args_for("d")[-1] == "/w:D:\\"
    with pytest.raises(ValueError):
        wipe.args_for("..")
    assert wipe.passe("Writing 0x00\n.......") == 1
    assert wipe.passe("Écriture de 0xFF") == 2
    assert wipe.passe("Writing Random Numbers") == 3
    assert wipe.passe("........") is None


def test_wipe_warns_on_ssd_only():
    v = {x.letter: x for x in disks.parse_volumes(VOLS)}
    assert "SSD" in wipe.warning_for(v["C"])
    assert wipe.warning_for(v["D"]) == ""
    assert "inconnu" in wipe.warning_for(v["E"])


# ---------------------------------------------------------------------- flux de sortie
def test_run_stream_reads_and_returns_code():
    out = []
    code = run_stream([sys.executable, "-c", "import sys; print('a'); sys.stdout.flush(); sys.exit(3)"], out.append)
    assert code == 3 and "a" in "".join(out)


def test_run_stream_can_be_cancelled():
    cancel = threading.Event()
    out = []

    def on_text(t):
        out.append(t)
        cancel.set()
    code = run_stream([sys.executable, "-u", "-c", "import time\nprint('go')\ntime.sleep(30)"], on_text, cancel)
    assert code == -1


def test_diagnostic_system_section(monkeypatch):
    from supcleaner.core import diagnostic as d
    monkeypatch.setattr(disks, "volumes", lambda: disks.parse_volumes(VOLS))
    monkeypatch.setattr(disks, "trim_enabled", lambda: False)
    monkeypatch.setattr(disks, "schedule", lambda: None)
    monkeypatch.setattr(restore, "status", lambda: (False, "C"))
    monkeypatch.setattr(restore, "list_points", lambda: [])
    monkeypatch.setattr(hardware, "collect", lambda: hardware.parse({"Disks": [HW["Disks"][0]]}))
    assert d._diag_restore() == "protection sur C: désactivée, 0 point(s)"
    assert d._diag_disks().endswith("TRIM inactif") and "SSD 1" in d._diag_disks()
    assert d._diag_hardware() == "tout est au vert"


# ------------------------------------------------------- chemins longs (Windows Update)
def test_long_paths_get_extended_prefix():
    from supcleaner.core.fs import LONG_PATH, long_path, short_path
    deep = "C:\\Windows\\SoftwareDistribution\\Download\\" + "a" * 64 + "\\" + "b" * 200 + "\\f.dll"
    assert long_path(deep, platform="win32") == "\\\\?\\" + deep
    assert short_path(long_path(deep, platform="win32")) == deep
    assert long_path("C:\\court.txt", platform="win32") == "C:\\court.txt"          # inchangé
    assert long_path(deep, platform="linux") == deep                                # seulement Windows
    unc = "\\\\serveur\\partage\\" + "x" * LONG_PATH
    assert long_path(unc, platform="win32") == "\\\\?\\UNC\\serveur\\partage\\" + "x" * LONG_PATH
    assert short_path(long_path(unc, platform="win32")) == unc
    pre = long_path(deep, platform="win32")
    assert long_path(pre, platform="win32") == pre                                  # pas de double préfixe
    assert long_path("C:\\a\\..\\" + "b" * LONG_PATH, platform="win32") == "\\\\?\\C:\\" + "b" * LONG_PATH


def test_simulation_counts_what_the_scan_found(tmp_path):
    """Analyse et simulation doivent donner le même total (l'écart de Windows Update)."""
    from supcleaner.cleaning.base import Context
    from supcleaner.cleaning.file_rules import FileRule
    from supcleaner.core.config import Settings
    from supcleaner.core.models import CleanReport
    import os
    from supcleaner.core.fs import long_path
    # Chemins de plus de 260 caractères, comme dans Windows Update. Sous Windows, même Python
    # ne peut les créer qu'avec le préfixe étendu : c'est exactement le cas à vérifier.
    d = tmp_path / ("p" * 60) / ("q" * 60)
    os.makedirs(long_path(d), exist_ok=True)
    names = [d / f"{'f' * 80}{i}.cab" for i in range(5)]
    for i, f in enumerate(names):
        with open(long_path(f), "wb") as out:
            out.write(b"x" * (1000 + i))
    assert all(len(str(f)) > 260 for f in names)
    rule = FileRule({"id": "t", "group": "T", "name": "t", "targets": [{"path": str(tmp_path)}]}, "Windows")
    ctx = Context(Settings(), True)
    entry = rule.scan(ctx)
    assert sorted(entry.files) == sorted(names)                    # chemins sans préfixe
    rep = CleanReport(simulated=True)
    rule.clean(entry, ctx, rep)
    assert entry.bytes == rep.bytes_freed == sum(1000 + i for i in range(5))
    real = CleanReport(simulated=False)
    rule.clean(entry, ctx, real)                                    # suppression réelle
    assert real.bytes_freed == entry.bytes and not real.errors
    assert not any(os.path.exists(long_path(f)) for f in names)


def test_every_hardware_row_is_explained():
    rows = hardware.parse(dict(HW, Battery=dict(HW["Battery"], Cycles=120)))
    missing = [(r.section, r.label) for r in rows if not r.about]
    assert missing == []
    assert rows_by(rows, "Processeur", "Modèle").about != rows_by(rows, "Carte graphique", "Modèle").about
    assert rows_by(rows, "Batterie", "Cycles de charge").value == "120"


def test_battery_report_parse():
    xml = ('<?xml version="1.0"?><BatteryReport xmlns="http://schemas.microsoft.com/battery/2012">'
           '<Batteries><Battery><DesignCapacity>41040</DesignCapacity><FullChargeCapacity>35880'
           '</FullChargeCapacity><CycleCount>87</CycleCount></Battery></Batteries></BatteryReport>')
    assert hardware.parse_battery_report(xml) == {"Design": 41040, "Full": 35880, "Cycles": 87}
    assert hardware.parse_battery_report("pas du xml") == {}
    rows = hardware.parse({"Battery": {"Charge": 100, "Status": 2, **hardware.parse_battery_report(xml)}})
    assert rows_by(rows, "Batterie", "Capacité restante").value.startswith("87 %")
