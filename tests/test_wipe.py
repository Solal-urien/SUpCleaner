"""Effacement de l'espace libre."""
import pytest

from supcleaner.system import disks, wipe

VOLS = [{"Letter": "D", "Label": "Données", "FS": "NTFS", "Size": 10, "Free": 5, "Type": "Fixed",
         "Media": "HDD", "Bus": "SATA", "System": False},
        {"Letter": "C", "Label": "", "FS": "NTFS", "Size": 100, "Free": 40, "Type": "Fixed",
         "Media": "SSD", "Bus": "NVMe", "System": True},
        {"Letter": "E", "Label": "USB", "FS": "FAT32", "Size": 8, "Free": 8, "Type": "Removable",
         "Media": "Unspecified", "Bus": "USB", "System": False},
        {"Letter": "", "Label": "Récupération"}]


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
