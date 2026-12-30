"""Mises à jour des logiciels avec winget."""
import pytest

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
    assert [u.unknown for u in ups] == [False, False, True, False]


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
    assert "aucune mise à jour applicable" in sw.explain(0x8A15002B)  # code sans signe, comme sous Windows
    assert sw.explain(sw._hr(0x8A150101)).startswith("le logiciel est ouvert")
    assert sw.explain(42) == "échec (code 42)"


def test_ignored_list(tmp_path, monkeypatch):
    monkeypatch.setattr(sw, "data_dir", lambda: tmp_path)
    assert sw.load_ignored() == set()
    sw.set_ignored("Google.Chrome", True); sw.set_ignored("Discord.Discord", True)
    sw.set_ignored("Discord.Discord", False)
    assert sw.load_ignored() == {"Google.Chrome"}


def test_x86_packages_ask_for_x86(monkeypatch):
    monkeypatch.setattr(sw, "winget_path", lambda: "winget.exe")
    assert sw.architecture("Microsoft ASP.NET Core 8.0.14 - Shared Framework (x86)") == "x86"
    assert sw.architecture("Microsoft Windows Desktop Runtime - 8.0.14 (x86)") == "x86"
    assert sw.architecture("Microsoft .NET Runtime - 8.0.14 (x64)") is None
    assert sw.upgrade_args("Microsoft.DotNet.AspNetCore.8", "x86")[-2:] == ["--architecture", "x86"]
    assert "--architecture" not in sw.upgrade_args("Git.Git")
    with pytest.raises(ValueError):
        sw.upgrade_args("Git.Git", "x86; calc")


@pytest.mark.parametrize("name, pkg, expected", [
    ("Microsoft 365 companion apps", "Microsoft.Office.Companions", True), ("x", "Microsoft.M365Companions", True),
    ("Microsoft 365 (Office)", "Microsoft.Office", False), ("Logitech Companion", "Logi.Companion", False)])
def test_retired_companion_apps(name, pkg, expected):
    assert sw.retired(sw.Upgrade(name, pkg, "1", "2", "winget")) is expected


def test_unknown_version_needs_an_explicit_choice(monkeypatch, tmp_path):
    """Cas réel (1.5.0) : winget refusait, et le journal affichait « déjà à jour »."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from supcleaner.gui.common import checked_data
    from supcleaner.gui.updates_pages import SoftwarePage
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(sw, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(sw, "winget_path", lambda: "winget.exe")
    portal = sw.Upgrade("Product Portal", "Editeur.Portail", "Unknown", "1.4.9", "winget")
    page = SoftwarePage(True)
    page._fill([portal, sw.Upgrade("Zoom", "Zoom.Zoom", "7.2", "7.3", "winget")])
    assert [u.id for u in checked_data(page.table)] == ["Zoom.Zoom"]
    assert page.status.text().startswith("1 mise(s) à jour disponible(s). 1 logiciel(s) de version inconnue")
    page._fill([portal])
    assert page.status.text().startswith("Aucune mise à jour certaine.")
    page.table.item(0, 0).setCheckState(Qt.Checked)

    asked = []
    monkeypatch.setattr(sw, "run_stream", lambda args, on_text, cancel: asked.append(args) or 0)
    monkeypatch.setattr("supcleaner.gui.workers.start", lambda _page, fn, **kw: fn(lambda _text: None))
    page._upgrade()
    assert "--include-unknown" in asked[0]
    assert "--include-unknown" not in sw.upgrade_args("Zoom.Zoom")
    page.deleteLater()
    app.processEvents()


def test_a_version_missing_in_this_language_is_no_longer_ticked(monkeypatch, tmp_path):
    from datetime import date, timedelta
    from PySide6.QtWidgets import QApplication
    from supcleaner.gui.common import checked_data
    from supcleaner.gui.updates_pages import SoftwarePage
    monkeypatch.setattr(sw, "data_dir", lambda: tmp_path)
    rar = sw.Upgrade("WinRAR", "RARLab.WinRAR", "7.01.0", "7.30.0", "winget")
    day = date(2026, 12, 30)
    sw.note_result(rar, 1602, "", day)                                   # simple échec : rien à retenir
    assert sw.load_waiting() == {}
    sw.note_result(rar, 0, "Trouvé WinRAR [RARLab.WinRAR] Version 7.23.0\n", day)
    tried = sw.load_waiting()
    assert sw.waiting(rar, tried, day) and sw.waiting(rar, tried, day + timedelta(13))
    assert not sw.waiting(rar, tried, day + timedelta(14))               # nouvel essai proposé
    assert not sw.waiting(sw.Upgrade("WinRAR", rar.id, "7.23.0", "7.31.0", "winget"), tried, day)
    assert not sw.waiting(rar, {rar.id: ["7.30.0", None]}, day)
    sw.note_result(rar, 0, "", day)                                      # installée : oubliée
    assert sw.load_waiting() == {}
    sw.note_result(rar, 0x8A15002B, "")                                  # rien d'applicable
    app = QApplication.instance() or QApplication([])
    page = SoftwarePage(True)
    page._fill([rar, sw.Upgrade("Zoom", "Zoom.Zoom", "7.2", "7.3", "winget")])
    assert [u.id for u in checked_data(page.table)] == ["Zoom.Zoom"]
    assert page.status.text().startswith("1 mise(s) à jour") and "En attente, non coché(s) : WinRAR" in page.status.text()
    page.deleteLater(); app.processEvents()
    (tmp_path / "updates_waiting.json").write_text("[1]", encoding="utf-8")
    assert sw.load_waiting() == {}


def test_outcome_tells_what_was_really_installed():
    """Cas réels : WinRAR 7.30 annoncé alors que la version française s'arrête à la 7.23 ; Foxit interrompu."""
    rar = sw.Upgrade("WinRAR 7.01 (64-bit)", "RARLab.WinRAR", "7.01.0", "7.30.0", "winget")
    text = "Trouvé WinRAR [RARLab.WinRAR] Version {}\r\nInstallé correctement\r\n"
    assert sw.outcome(rar, 0, text.format("7.23.0")).startswith("mis à jour en 7.23.0 seulement")
    assert sw.outcome(rar, 0, text.format("7.30.0")) == "mis à jour" == sw.outcome(rar, 0, "")
    zoom = sw.Upgrade("Zoom Workplace", "Zoom.Zoom.EXE", "7.2.5 (51704)", "7.3.0 (55624)", "winget")
    assert sw.outcome(zoom, 0, "Trouvé Zoom (EXE) [Zoom.Zoom.EXE] Version 7.3.0 (55624)\n") == "mis à jour"
    stopped = "Échec du programme d'installation avec le code de sortie : 1602\r\n"
    assert sw.outcome(rar, -1978335226, stopped) == "installation annulée"
    assert "échoué" in sw.explain(-1978335226)
