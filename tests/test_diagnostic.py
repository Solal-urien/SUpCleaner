"""Rapport de diagnostic."""
import pytest

from supcleaner import startup as st
from supcleaner.cleaning import engine
from supcleaner.cleaning.file_rules import FileRule
from supcleaner.core import registry
from supcleaner.perf import gamemode as gm, optimizer as opt
from supcleaner.perf.processes import Proc
from supcleaner.system import disks, hardware, restore


@pytest.fixture
def env(tmp_path, monkeypatch):
    for var, sub in (("ProgramFiles", "pf"), ("ProgramFiles(x86)", "pf86"), ("ProgramData", "pd"),
                     ("APPDATA", "roaming"), ("LOCALAPPDATA", "local")):
        (tmp_path / sub).mkdir()
        monkeypatch.setenv(var, str(tmp_path / sub))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    fake = registry.FakeRegistry()
    monkeypatch.setattr(registry, "REG", fake)
    return tmp_path, fake


def test_diagnostic_builds(env, monkeypatch):
    from supcleaner.core import diagnostic
    from supcleaner.core.config import Settings
    monkeypatch.setattr(st.ps, "run_json", lambda *a, **k: [])
    folder = env[0] / "Jean"; folder.mkdir()
    (folder / "secret.log").write_bytes(b"x" * 2048)
    rule = lambda name, admin: FileRule({"id": name, "group": "G", "name": name, "default": False, "admin": admin,
                                         "targets": [{"path": str(folder)}]}, "Windows")
    monkeypatch.setattr(engine, "all_rules", lambda **_k: [rule("Journaux", False), rule("Réservée", True)])
    steps = []
    text = diagnostic.build(False, Settings(), progress=steps.append)
    # l'analyse complète du nettoyage en fait partie, même pour une règle décochée ; rien n'est supprimé
    assert "Espace récupérable : 2.0 Ko" in text and "G › Journaux" in text and "Réservée |" not in text
    assert any("Journaux" in s for s in steps) and "secret" not in text and (folder / "secret.log").exists()
    assert "## Tests automatiques" in text and "## Démarrage" in text and "## Désinstalleur" in text
    assert str(env[0]) not in text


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
VOLS = [{"Letter": "D", "Label": "Données", "FS": "NTFS", "Size": 10, "Free": 5, "Type": "Fixed",
         "Media": "HDD", "Bus": "SATA", "System": False},
        {"Letter": "C", "Label": "", "FS": "NTFS", "Size": 100, "Free": 40, "Type": "Fixed",
         "Media": "SSD", "Bus": "NVMe", "System": True},
        {"Letter": "E", "Label": "USB", "FS": "FAT32", "Size": 8, "Free": 8, "Type": "Removable",
         "Media": "Unspecified", "Bus": "USB", "System": False},
        {"Letter": "", "Label": "Récupération"}]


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


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(opt, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(gm, "data_dir", lambda: tmp_path)
    return tmp_path


def proc(pid, name, exe, rss=50_000_000, window=False):
    return Proc(pid, name, exe, rss, 1.0, 1000.0 + pid, window)


PLANS_FR = """Mode de gestion de l'alimentation existants (* Actif)
-----------------------------------
GUID du mode de gestion de l'alimentation : 381b4222-f694-41f0-9685-ff5bb260df2e  (Utilisation normale) *
GUID du mode de gestion de l'alimentation : 8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c  (Performances élevées)
"""


def test_diagnostic_perf_line(monkeypatch):
    from supcleaner.core import diagnostic as d
    from supcleaner.perf import processes
    monkeypatch.setattr(processes, "list_user_processes", lambda measure_cpu=0: [proc(1, "a.exe", "C:\\P\\a.exe")])
    monkeypatch.setattr(gm, "plans", lambda: gm.parse_plans(PLANS_FR))
    line = d._diag_perf()
    assert line.startswith("0 programme(s) en veille") and "inactif" in line and "Utilisation normale" in line
