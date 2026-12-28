"""Pilotes : inventaire, erreurs, mises à jour."""
from datetime import date

import pytest

from supcleaner.updates import drivers as dv


def test_driver_inventory_sorted_and_deduplicated():
    rows = [{"DeviceName": "Intel(R) Iris(R) Xe Graphics", "DeviceClass": "DISPLAY", "DriverVersion": "32.0.101.5542",
             "DriverProviderName": "Intel Corporation", "Date": "2024-05-10", "IsSigned": True},
            {"DeviceName": "Realtek Audio", "DeviceClass": "MEDIA", "DriverVersion": "6.0.9", "Date": "2021-03-01"},
            {"DeviceName": "Realtek Audio", "DeviceClass": "MEDIA", "DriverVersion": "6.0.9", "Date": "2021-03-01"},
            {"DeviceName": "Truc", "DeviceClass": "NOUVELLECLASSE", "DriverVersion": "1", "Date": None}]
    d = dv.parse_inventory(rows)
    assert [x.device for x in d] == ["Truc", "Realtek Audio", "Intel(R) Iris(R) Xe Graphics"]
    assert d[1].category == "Son et vidéo" and d[0].category == "Nouvelleclasse"
    assert round(d[1].age_years(date(2026, 3, 1))) == 5 and d[0].age_years() is None


def test_problems_and_updates():
    p = dv.parse_problems([{"Name": "Lecteur d'empreintes", "PNPClass": "BIOMETRIC", "ConfigManagerErrorCode": 28}])
    assert p[0].meaning == "pilote non installé" and p[0].category == "Biométrie"
    assert dv.parse_problems([{"ConfigManagerErrorCode": 99}])[0].meaning == "erreur 99"
    u = dv.parse_updates([{"Id": "0b5e7c3a-1111-2222-3333-444455556666", "Title": "Intel - Display - 32.0.101.6000",
                           "Class": "Display", "Provider": "Intel", "Date": "2025-01-15", "Size": 600_000_000},
                          {"Title": "sans identifiant"}])
    assert len(u) == 1 and u[0].category == "Affichage" and u[0].date == date(2025, 1, 15)


def test_install_script_validates_ids():
    with pytest.raises(ValueError):
        dv.install_script(["x'; Remove-Item C:\\ -Recurse; '"])
    s = dv.install_script(["0b5e7c3a-1111-2222-3333-444455556666"])
    assert "'0b5e7c3a-1111-2222-3333-444455556666'" in s and "AcceptEula" in s and "RebootRequired" in s


def test_other_hardware_category():
    assert dv.category("OtherHardware") == "Autre matériel"
