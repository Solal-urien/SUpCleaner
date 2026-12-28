"""Lecture du matériel : processeur, disques, batterie."""
from datetime import datetime, timezone

from supcleaner.system import hardware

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
