"""Phase 6 : mises à jour des logiciels (winget) et des pilotes (Windows Update)."""
from datetime import date

import pytest

from supcleaner.updates import drivers as dv
from supcleaner.updates import software as sw

def table(header, rows):
    """Tableau aligné comme le produit winget (colonnes complétées par des espaces)."""
    widths = [max(len(r[i]) for r in [header] + rows) + 1 for i in range(len(header))]
    line = lambda r: "".join(c.ljust(w) for c, w in zip(r, widths)).rstrip()
    return "\n".join([line(header), "-" * sum(widths)] + [line(r) for r in rows]) + "\n"


EN = ("\r   - \r   \\ \r                                                                                \r"
      + table(["Name", "Id", "Version", "Available", "Source"],
              [["Google Chrome", "Google.Chrome", "131.0.6778.86", "131.0.6778.140", "winget"],
               ["Microsoft Visual C++ 2015-2022 Redist…", "Microsoft.VCRedist.2015+.x64", "14.38.33135.0",
                "14.42.34433.0", "winget"],
               ["Python Install Manager", "Python.PythonInstallManager", "Unknown", "25.1", "winget"]])
      + "3 upgrades available.\n\n"
      "The following packages have an upgrade available, but require explicit targeting for upgrade:\n"
      + table(["Name", "Id", "Version", "Available", "Source"],
              [["Discord", "Discord.Discord", "1.0.9171", "1.0.9175", "winget"]]))

FR = ("Nom              ID                 Version  Disponible Source\n"
      "--------------------------------------------------------------\n"
      "Mozilla Firefox (x64 fr) Mozilla.Firefox 132.0 133.0.3 winget\n"
      "7-Zip 24.08 (x64) 7zip.7zip        24.08    24.09      winget\n"
      "2 mises à niveau disponibles.\n")


def test_parse_english_with_progress_and_second_table():
    ups = sw.parse_upgrades(EN)
    assert [u.id for u in ups] == ["Google.Chrome", "Microsoft.VCRedist.2015+.x64", "Python.PythonInstallManager",
                                   "Discord.Discord"]
    assert ups[0].version == "131.0.6778.86" and ups[0].available == "131.0.6778.140" and ups[0].source == "winget"
    assert ups[1].name == "Microsoft Visual C++ 2015-2022 Redist"            # nom tronqué par winget
    assert ups[2].version == "Unknown"


def test_parse_french_aligned_columns():
    fr = ("Nom                      ID              Version Disponible Source\n"
          "-------------------------------------------------------------------\n"
          "Mozilla Firefox (x64 fr) Mozilla.Firefox 132.0   133.0.3    winget\n"
          "7-Zip 24.08 (x64)        7zip.7zip       24.08   24.09      winget\n"
          "2 mises à niveau disponibles.\n")
    ups = sw.parse_upgrades(fr)
    assert [(u.name, u.id, u.available) for u in ups] == [("Mozilla Firefox (x64 fr)", "Mozilla.Firefox", "133.0.3"),
                                                         ("7-Zip 24.08 (x64)", "7zip.7zip", "24.09")]


def test_parse_nothing():
    assert sw.parse_upgrades("Aucune mise à jour disponible.\n") == []
    assert sw.parse_upgrades("") == []


def test_misaligned_rows_are_skipped_not_misread():
    # lignes décalées par rapport à l'en-tête : ignorées plutôt que mal lues (identifiant tronqué...)
    assert sw.parse_upgrades(FR) == []
    bad = ("Name     Id            Version Available Source\n" + "-" * 47 + "\n"
           "Discord  Discord.Discord 1.0.9171 1.0.9175 winget\n")
    assert sw.parse_upgrades(bad) == []


def test_upgrade_args_and_codes():
    with pytest.raises(ValueError):
        sw.upgrade_args("Google.Chrome & del C:\\")
    assert sw.explain(0) == "mis à jour"
    assert sw.explain(0x8A15002B) == "déjà à jour"                    # code sans signe, comme sous Windows
    assert sw.explain(sw._hr(0x8A150101)).startswith("le logiciel est ouvert")
    assert sw.explain(42) == "échec (code 42)"


def test_ignored_list(tmp_path, monkeypatch):
    monkeypatch.setattr(sw, "data_dir", lambda: tmp_path)
    assert sw.load_ignored() == set()
    sw.set_ignored("Google.Chrome", True); sw.set_ignored("Discord.Discord", True)
    sw.set_ignored("Discord.Discord", False)
    assert sw.load_ignored() == {"Google.Chrome"}


# ---------------------------------------------------------------------- pilotes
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


def test_windows_updates_parse_and_order():
    from supcleaner.updates import windows as wu
    ups = wu.parse([{"Id": "a" * 8 + "-1111-2222-3333-444455556666", "Title": "Mise à jour facultative", "KB": "",
                     "Severity": "", "Size": 10, "Recommended": False},
                    {"Id": "b" * 8 + "-1111-2222-3333-444455556666", "Title": "2026-12 .NET Framework", "KB": "5070001",
                     "Severity": "Important", "Size": 80_000_000, "Recommended": True, "Reboot": 1},
                    {"Id": "c" * 8 + "-1111-2222-3333-444455556666", "Title": "Security Update", "KB": "5070002,5070003",
                     "Severity": "Critical", "Size": 5, "Recommended": True}])
    assert [u.title for u in ups] == ["Security Update", "2026-12 .NET Framework", "Mise à jour facultative"]
    assert ups[0].kb == "KB5070002, KB5070003" and ups[0].severity == "Critique" and ups[1].reboot
    s = dv.install_script(["c" * 8 + "-1111-2222-3333-444455556666"], wu.SOFTWARE)
    assert "Type='Software' and IsHidden=0" in s and "Type='Driver'" not in s


def test_other_hardware_category():
    assert dv.category("OtherHardware") == "Autre matériel"


def test_x86_packages_ask_for_x86(monkeypatch):
    monkeypatch.setattr(sw, "winget_path", lambda: "winget.exe")
    assert sw.architecture("Microsoft ASP.NET Core 8.0.14 - Shared Framework (x86)") == "x86"
    assert sw.architecture("Microsoft Windows Desktop Runtime - 8.0.14 (x86)") == "x86"
    assert sw.architecture("Microsoft .NET Runtime - 8.0.14 (x64)") is None
    assert sw.upgrade_args("Microsoft.DotNet.AspNetCore.8", "x86")[-2:] == ["--architecture", "x86"]
    assert "--architecture" not in sw.upgrade_args("Git.Git")
    with pytest.raises(ValueError):
        sw.upgrade_args("Git.Git", "x86; calc")
