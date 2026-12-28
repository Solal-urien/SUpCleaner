"""Volumes, TRIM et optimisation des disques."""
import pytest

from supcleaner.system import disks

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
