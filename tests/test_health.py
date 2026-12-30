"""Bilan de santé, réparation de Windows, lecture des sorties DISM/SFC."""
import subprocess
import sys
import threading
from datetime import date, datetime, timedelta, timezone

import pytest

from supcleaner import health
from supcleaner.core import stream
from supcleaner.health import repair

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
HEALTHY = {
    "Av": [{"displayName": "Windows Defender", "productState": 397568}],
    "Fwp": None,
    "Mp": {"AntivirusEnabled": True, "RealTimeProtectionEnabled": True, "DefenderSignaturesOutOfDate": False,
           "AntivirusSignatureAge": 0, "IsTamperProtected": True},
    "Fw": [{"Name": "Domain", "Enabled": "True"}, {"Name": "Private", "Enabled": "True"},
           {"Name": "Public", "Enabled": "True"}],
    "SecureBoot": "on",
    "Tpm": {"Present": True, "Ready": True, "Spec": "2.0, 0, 1.59"},
    "Hvci": {"Running": [2], "Configured": [2]},
    "Crypt": {"Protection": 0, "Conversion": 0, "Percent": 0, "Recovery": 0},
    "Uac": {"Lua": 1, "Admin": 5},
    "Reboot": {"Cbs": False, "Wu": False},
    "Wu": {"Install": "2026-12-10T09:00:00Z", "Search": "2026-12-13T08:00:00Z"},
    "Os": {"Display": "25H2", "Build": "26200", "Ubr": 7462, "Edition": "Core"},
    "Sense": 1,
    "Image": "Healthy",
}


def by_name(checks, name):
    return next(c for c in checks if c.name == name)


def test_product_state_decoding():
    assert health.product_state(397568) == (True, True)       # 0x061100 : Defender actif, à jour
    assert health.product_state(393472) == (False, True)      # 0x060100 : Defender en retrait
    assert health.product_state(266256) == (True, False)      # 0x041010 : actif, définitions périmées


def test_healthy_security_is_all_green():
    checks = health.security_checks(HEALTHY, is_admin=True)
    rated = [c for c in checks if c.level != "info"]
    assert rated and all(c.level == "ok" for c in rated), [(c.name, c.level) for c in rated]
    assert by_name(checks, "Chiffrement du disque système").level == "info"
    assert by_name(checks, "Puce de sécurité (TPM)").value == "version 2.0, prête"


def test_no_active_antivirus_is_bad():
    d = dict(HEALTHY, Av=[{"displayName": "Windows Defender", "productState": 393472}], Mp=None)
    c = by_name(health.security_checks(d, True), "Antivirus")
    assert c.level == "bad" and c.fix == "security"


def test_stale_definitions_and_realtime_off():
    d = dict(HEALTHY, Mp=dict(HEALTHY["Mp"], RealTimeProtectionEnabled=False, DefenderSignaturesOutOfDate=True,
                              AntivirusSignatureAge=20))
    checks = health.security_checks(d, True)
    assert by_name(checks, "Protection en temps réel").level == "bad"
    defs = by_name(checks, "Définitions de virus")
    assert defs.level == "bad" and "20 jour" in defs.value
    assert by_name(health.security_checks(HEALTHY, True), "Définitions de virus").value == "mises à jour aujourd'hui"
    d = dict(HEALTHY, Mp=dict(HEALTHY["Mp"], AntivirusSignatureAge=9))
    assert by_name(health.security_checks(d, True), "Définitions de virus").level == "warn"


def test_firewall_off_unless_another_firewall_is_active():
    off = [{"Name": "Public", "Enabled": "False"}, {"Name": "Private", "Enabled": "True"}]
    c = by_name(health.security_checks(dict(HEALTHY, Fw=off), True), "Pare-feu")
    assert c.level == "bad" and "public" in c.value
    other = [{"displayName": "Pare-feu tiers", "productState": 266240}]
    c = by_name(health.security_checks(dict(HEALTHY, Fw=off, Fwp=other), True), "Pare-feu")
    assert c.level == "ok" and "Pare-feu tiers" in c.value


def test_uac_levels():
    name = "Contrôle de compte d'utilisateur"
    assert by_name(health.security_checks(dict(HEALTHY, Uac={"Lua": 0, "Admin": 5}), True), name).level == "bad"
    assert by_name(health.security_checks(dict(HEALTHY, Uac={"Lua": 1, "Admin": 0}), True), name).level == "warn"


def test_admin_only_checks_say_why_when_not_admin():
    d = dict(HEALTHY, SecureBoot=None, Tpm=None, Crypt=None)
    checks = health.security_checks(d, is_admin=False)
    for name in ("Démarrage sécurisé", "Puce de sécurité (TPM)", "Chiffrement du disque système"):
        c = by_name(checks, name)
        assert c.level == "unknown" and "administrateur" in c.advice


def test_legacy_bios_secure_boot_and_hvci_off():
    d = dict(HEALTHY, SecureBoot="unsupported", Hvci={"Running": [], "Configured": []})
    checks = health.security_checks(d, True)
    assert by_name(checks, "Démarrage sécurisé").level == "warn"
    assert by_name(checks, "Intégrité de la mémoire").level == "warn"


@pytest.mark.parametrize("crypt, level, fix", [
    ({"Protection": 1, "Conversion": 1, "Percent": 100, "Recovery": 1}, "ok", "recovery_key"),
    ({"Protection": 1, "Conversion": 1, "Percent": 100, "Recovery": 0}, "warn", "encryption"),
    ({"Protection": 0, "Conversion": 1, "Percent": 100, "Recovery": 1}, "warn", "encryption"),   # en attente
    ({"Protection": 0, "Conversion": 0, "Percent": 0, "Recovery": 0}, "info", "encryption"),
    ({"Protection": 0, "Conversion": 2, "Percent": 40, "Recovery": 1}, "info", ""),
])
def test_encryption_states(crypt, level, fix):
    c = health.encryption_check(crypt, True)
    assert (c.level, c.fix) == (level, fix)


@pytest.mark.parametrize("disp, build, today, level", [
    ("25H2", "26200", date(2026, 12, 13), "ok"),
    ("25H2", "26200", date(2027, 8, 1), "warn"),        # moins de 90 jours avant la fin
    ("24H2", "26100", date(2026, 12, 13), "bad"),       # fin le 13/10/2026
    ("26H2", "26300", date(2026, 12, 13), "ok"),        # plus récente que la table
    ("22H2", "19045", date(2026, 12, 13), "warn"),      # Windows 10, compatibilité inconnue : voir test_win11.py
])
def test_windows_version_support(disp, build, today, level):
    c = health.version_check({"Display": disp, "Build": build, "Ubr": 1, "Edition": "Professional"}, today)
    assert c.level == level, c.value


def test_enterprise_edition_is_only_information():
    c = health.version_check({"Display": "24H2", "Build": "26100", "Edition": "Enterprise"}, date(2026, 12, 13))
    assert c.level == "info"


def test_last_update_age_and_pending_reboot():
    d = dict(HEALTHY, Wu={"Install": (NOW - timedelta(days=40)).isoformat()}, Reboot={"Cbs": True, "Wu": False})
    checks = health.update_checks(d, NOW)
    assert by_name(checks, "Dernière mise à jour installée").level == "warn"
    assert by_name(checks, "Redémarrage en attente").level == "warn"
    d = dict(HEALTHY, Wu={"Install": (NOW - timedelta(days=70)).isoformat()})
    assert by_name(health.update_checks(d, NOW), "Dernière mise à jour installée").level == "bad"
    assert by_name(health.update_checks(dict(HEALTHY, Wu=None), NOW), "Dernière mise à jour installée").level \
        == "unknown"


class U:
    def __init__(self, name, id):
        self.name, self.id = name, id


def test_software_ignores_user_choices():
    ups = [U("Discord", "Discord.Discord"), U("7-Zip", "7zip.7zip")]
    c = health.software_check(ups, {"Discord.Discord"})
    assert c.level == "warn" and c.value.startswith("1 à mettre") and c.fix == "software"
    assert health.software_check(ups[:1], {"Discord.Discord"}).level == "ok"


def test_unreadable_versions_do_not_lower_the_score():
    from supcleaner.updates.software import Upgrade
    ups = [Upgrade("Product Portal", "Editeur.Portail", "Unknown", "1.4.9", "winget"),
           Upgrade("Zoom", "Zoom.Zoom", "7.2", "7.3", "winget")]
    c = health.software_check(ups, {"Zoom.Zoom"})
    assert c.level == "ok" and c.value == "tous à jour (1 ignoré(s), 1 de version inconnue)"
    c = health.software_check(ups, set())
    assert c.level == "warn" and c.value == "1 à mettre à jour : Zoom"


def test_drivers_check():
    from supcleaner.updates.drivers import Problem
    assert health.drivers_check([]).level == "ok"
    c = health.drivers_check([Problem("Lecteur d'empreintes", "Biométrie", 28)])
    assert c.level == "warn" and "empreintes" in c.value and c.fix == "drivers"


def test_image_states():
    assert health.image_check("Healthy", True).level == "ok"
    c = health.image_check("Repairable", True)
    assert c.level == "bad" and c.fix == "repair"
    assert health.image_check("NonRepairable", True).fix == "recovery"
    assert health.image_check(None, False).level == "unknown"


def test_restore_points():
    from supcleaner.system.restore import RestorePoint
    old = RestorePoint(1, "x", "Point automatique", NOW - timedelta(days=45))
    new = RestorePoint(2, "y", "Point automatique", NOW - timedelta(days=2))
    assert health.restore_check((False, "C"), [], NOW).level == "warn"
    assert health.restore_check((True, "C"), [], NOW).level == "warn"
    assert health.restore_check((True, "C"), [old], NOW).level == "warn"
    assert health.restore_check((True, "C"), [old, new], NOW).level == "ok"


G = 1024 ** 3


@pytest.mark.parametrize("total, free, level", [
    (475 * G, 40 * G, "bad"),       # 8 % : barre rouge de l'Explorateur
    (475 * G, 60 * G, "warn"),      # 12,6 %
    (100 * G, 18 * G, "warn"),      # 18 % mais moins de 20 Go
    (475 * G, 200 * G, "ok"),
])
def test_free_space_thresholds(total, free, level):
    assert health.space_check("C", total, free).level == level


def test_temp_memory_storage_sense():
    assert health.temp_check(2 * G).level == "warn"
    assert health.temp_check(100 * 1024 ** 2, partial=True).value.endswith("ou plus")
    assert health.memory_check(90, 16 * G).level == "warn"
    assert health.memory_check(97, 16 * G).level == "bad"
    assert health.storage_sense_check(None).level == "info"


def test_startup_counts_only_session_programs():
    from supcleaner.startup import KIND_REG, KIND_SERVICE, StartupItem
    items = [StartupItem(KIND_REG, f"app{i}", "x.exe", True, "Utilisateur", "Run") for i in range(11)]
    items += [StartupItem(KIND_SERVICE, "svc", "s.exe", True, "Tous les utilisateurs", "Services")]
    c = health.startup_check(items)
    assert c.level == "warn" and c.value == "11 activé(s)"
    assert health.startup_check(items[:3]).level == "ok"


def test_hardware_rows_are_reused():
    from supcleaner.system import hardware
    rows = hardware.parse({
        "System": {"Boot": (NOW - timedelta(days=20)).isoformat()},
        "Disks": [{"Name": "WD SN740", "Media": "SSD", "Bus": "NVMe", "Size": 512 * G, "Health": "Healthy",
                   "Wear": 3, "Temp": 41}],
        "Battery": {"Charge": 80, "Design": 41000, "Full": 26000},
    }, now=NOW)
    checks = health.hardware_checks(rows)
    names = {c.name: c for c in checks}
    assert names["État (Windows) (WD SN740)"].basis == health.WINDOWS
    assert names["Dernier redémarrage"].level == "warn"
    assert names["Batterie : capacité restante"].level == "warn"     # 63 %


def test_score_and_verdict():
    mk = lambda lvl: health.Check("Sécurité", lvl, lvl, "")
    assert health.score([mk("ok"), mk("warn"), mk("info"), mk("unknown")]) == 75
    assert health.score([mk("info")]) is None
    assert health.verdict(95, [mk("ok")]) == "Très bon état"
    assert health.score([mk("ok")] * 30 + [mk("bad")]) == health.BAD_CAP      # 97 plafonné à 69
    assert "à corriger" in health.verdict(80, [mk("bad")])


def test_build_isolates_failing_sources():
    from supcleaner.startup import KIND_REG, StartupItem
    raw = {"windows": HEALTHY, "startup": [StartupItem(KIND_REG, "a", "a.exe", True, "Utilisateur", "Run")],
           "local": {"letter": "C", "total": 475 * G, "free": 200 * G, "mem": 50, "mem_total": 16 * G,
                     "temp": 0, "temp_partial": False}}
    errors = {"software": "winget introuvable", "drivers": "délai dépassé", "restore": "?", "hardware": "?"}
    checks = health.build(raw, errors, True, NOW)
    unknown = {c.name for c in checks if c.level == "unknown"}
    assert {"Logiciels", "Pilotes", "Points de restauration", "Disques et batterie"} <= unknown
    assert by_name(checks, "Logiciels").advice == "Erreur : winget introuvable"
    cats = [health.CATEGORIES.index(c.category) for c in checks]
    assert cats == sorted(cats)
    assert all(c.fix in health.FIXES or c.fix == "" for c in checks)


def test_collect_runs_every_source_even_if_one_fails(monkeypatch):
    from supcleaner.core import ps
    from supcleaner.system import hardware, restore
    from supcleaner.updates import drivers, software
    from supcleaner import startup
    monkeypatch.setattr(ps, "run_json", lambda script, timeout=0: [HEALTHY])
    monkeypatch.setattr(hardware, "collect", lambda: (_ for _ in ()).throw(RuntimeError("PowerShell absent")))
    monkeypatch.setattr(startup, "collect", lambda **kw: ([], []))
    monkeypatch.setattr(drivers, "problems", lambda: [])
    monkeypatch.setattr(drivers, "available_updates", lambda: [])
    monkeypatch.setattr(software, "list_upgrades", lambda: [])
    monkeypatch.setattr(software, "load_ignored", lambda: set())
    monkeypatch.setattr(restore, "status", lambda: (True, "C"))
    monkeypatch.setattr(restore, "list_points", lambda: [])
    monkeypatch.setattr(health, "_local", lambda: {"letter": "C", "total": 100 * G, "free": 50 * G, "mem": 40,
                                                   "mem_total": 16 * G, "temp": 0, "temp_partial": False})
    seen = []
    checks = health.collect(True, seen.append, now=NOW)
    assert len(seen) == 11 and seen[-1].startswith("11/11")
    hw = by_name(checks, "Disques et batterie")
    assert hw.level == "unknown" and "PowerShell absent" in hw.advice
    assert by_name(checks, "Antivirus").level == "ok"


def test_last_result_is_saved_without_values(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    checks = [health.Check("Stockage", "Espace libre", "warn", "C: 12 Go libres")]
    health.save_last(checks, datetime(2026, 12, 13, 14, 0))
    last = health.load_last()
    assert last["score"] == 50 and last["checks"] == [{"category": "Stockage", "name": "Espace libre",
                                                       "level": "warn"}]
    from supcleaner.core.diagnostic import _diag_health
    lines = _diag_health(last)
    assert "50/100" in lines[0] and "13/12/2026" in lines[0]
    assert lines[1] == "- À surveiller : Stockage › Espace libre"
    assert "12 Go" not in "\n".join(lines)


def test_percent_reading():
    assert repair.last_percent("[=====       10.0%    ]\r[=========== 45.3%    ]") == 45.3
    assert repair.last_percent("Vérification 37 % terminée.") == 37
    assert repair.last_percent("Démarrage de l'analyse") is None


def test_dism_summary_normalizes_signed_codes():
    assert repair.dism_summary(0)[0] is True
    ok, msg = repair.dism_summary(-2146498529)          # 0x800F081F renvoyé en négatif
    assert not ok and "0x800F081F" in msg and "introuvables" in msg


@pytest.mark.parametrize("text, ok, word", [
    ("Le programme de protection des ressources Windows n'a trouvé aucune violation d'intégrité.", True, "aucun"),
    ("Windows Resource Protection did not find any integrity violations.", True, "aucun"),
    ("La protection des ressources Windows a trouvé des fichiers corrompus et les a réparés.", True, "réparés"),
    ("Windows Resource Protection found corrupt files but was unable to fix some of them.", False, "CBS.log"),
    ("La protection des ressources Windows n’a pas pu effectuer l’opération demandée.", False, "redémarrez"),
    ("texte inattendu", False, "journal"),
])
def test_sfc_summary(text, ok, word):
    res, msg = repair.sfc_summary(text)
    assert res is ok and word in msg


def test_repair_runs_dism_then_sfc_and_stops_between_steps():
    calls, events = [], []

    def runner(args, on_text, cancel, enc):
        calls.append(args[0])
        on_text("[==== 50.0% ====]" if "Dism" in args[0] else "Windows Resource Protection did not find any "
                "integrity violations.")
        return 0
    res = repair.run(lambda i, p, t: events.append((i, p)), runner=runner)
    assert [c.endswith(("Dism.exe", "sfc.exe")) for c in calls] == [True, True]
    assert calls[0].endswith("Dism.exe") and calls[1].endswith("sfc.exe")
    assert [r.ok for r in res] == [True, True] and (0, 50.0) in events

    stop = threading.Event()

    def runner2(args, on_text, cancel, enc):
        stop.set()                      # l'utilisateur demande l'arrêt pendant DISM
        return 0
    assert len(repair.run(lambda *a: None, stop, runner=runner2)) == 1


def test_repair_does_not_run_sfc_without_rights():
    res = repair.run(lambda *a: None, runner=lambda *a: 740)
    assert len(res) == 1 and "administrateur" in res[0].summary


def test_recovery_key_parsing():
    text = ("Volume C: []\n    Mot de passe numérique :\n      ID : {ABC}\n      Mot de passe :\n"
            "        123456-234567-345678-456789-567890-678901-789012-890123\n"
            "        123456-234567-345678-456789-567890-678901-789012-890123\n")
    assert repair.parse_recovery_keys(text) == ["123456-234567-345678-456789-567890-678901-789012-890123"]
    assert repair.parse_recovery_keys("12345-234567") == []


def test_decoder_detects_utf16_and_keeps_split_characters():
    data = "Vérification 45 % terminée.".encode("utf-16-le")
    dec = stream.Decoder(stream.AUTO_UTF16)
    assert dec(data[:9]) + dec(data[9:]) == "Vérification 45 % terminée."
    dec = stream.Decoder("utf-8")
    raw = "é".encode("utf-8")
    assert dec(raw[:1]) == "" and dec(raw[1:]) == "é"


def test_decoder_falls_back_to_oem_for_plain_text():
    dec = stream.Decoder(stream.AUTO_UTF16)
    assert dec(b"Deployment Image Servicing") == "Deployment Image Servicing"


def test_run_stream_reads_utf16_output():
    code = "import sys; sys.stdout.buffer.write('Vérification 100 % terminée.'.encode('utf-16-le'))"
    out = []
    assert stream.run_stream([sys.executable, "-c", code], out.append, None, stream.AUTO_UTF16) == 0
    assert "".join(out) == "Vérification 100 % terminée."


def test_run_capture_still_works():
    r = stream.run_capture([sys.executable, "-c", "print('ok')"])
    assert isinstance(r, subprocess.CompletedProcess) and stream.decode(r.stdout, stream.OEM).strip() == "ok"


def test_log_filter_and_summary():
    from supcleaner.gui.health_page import log_lines, summarize
    text = "Outil Gestion et maintenance des images de déploiement\r\n[===   12.0%   ]\r[====  13.0% ]\r\n" \
           "Vérification 45 % terminée.\r\nL'opération a réussi.\r\n"
    assert log_lines(text) == ["Outil Gestion et maintenance des images de déploiement", "L'opération a réussi."]
    checks = [health.Check("Sécurité", "a", "bad", ""), health.Check("Sécurité", "b", "unknown", "")]
    assert summarize(checks) == "1 à corriger, 0 à surveiller, 0 bon(s), 1 non vérifié(s)"


def test_font_smoothing():
    assert health.font_check({"On": "2", "Type": "2"}).value == "activé (ClearType)"
    assert health.font_check({"On": "2", "Type": "1"}).level == "ok"
    off = health.font_check({"On": "0", "Type": "2"})
    assert off.level == "warn" and off.fix == "cleartype"
    assert health.font_check(None).level == health.font_check({"On": "", "Type": ""}).level == "unknown"


def test_software_waiting_for_its_language_is_not_reported():
    from datetime import date
    from supcleaner.updates.software import Upgrade
    rar = Upgrade("WinRAR", "RARLab.WinRAR", "7.23", "7.30", "winget")
    tried = {rar.id: ["7.30", date.today().isoformat()]}
    c = health.software_check([rar], set(), tried)
    assert c.level == "ok" and c.value == "tous à jour (1 en attente de version dans leur langue)"
    assert health.software_check([rar], set(), {}).level == "warn"


def test_fix_targets_point_to_real_pages():
    pages = {"cleaner", "startup", "software", "drivers", "restore", "hardware", "perf", "disk", "privacy"}
    for label, target in health.FIXES.values():
        assert label and (target.startswith("uri:") or target in ("repair", "recovery_key", "uac", "fast_on", "fast_off", "firmware", "cleartype")
                          or target[5:] in pages)


def test_dism_0x800f0915_points_to_windows_reinstall():
    """Sortie réelle du 13/12/2026 (DISM 10.0.26100.8972, image 10.0.26200.8973)."""
    code = 0x800F0915 - (1 << 32)               # renvoyé signé par Windows
    ok, msg = repair.dism_summary(code)
    assert not ok and "0x800F0915" in msg and "introuvable" in msg
    res = [repair.StepResult("DISM", code, msg, False), repair.StepResult("SFC", 0, "aucun", True)]
    assert repair.needs_reinstall(res)
    assert not repair.needs_reinstall([repair.StepResult("DISM", 740, "droits", False)])
    assert not repair.needs_reinstall([repair.StepResult("DISM", 0, "ok", True)])
    assert health.FIXES["recovery"][1] == "uri:ms-settings:recovery"


def test_split_sfc_lines_are_rebuilt():
    from supcleaner.gui.health_page import log_lines
    buf = repair.LineBuffer()
    chunks = ["Beginning verification phase of system scan.\r\nVerification", " 45% complete.\rVerifica",
              "tion 100% complete.\r\n\r\nWindows Resource Protection did not find any integrity violations."]
    out = []
    for c in chunks:
        out += log_lines("\n".join(buf.feed(c)))
    out += log_lines("\n".join(buf.flush()))
    assert out == ["Beginning verification phase of system scan.",
                   "Windows Resource Protection did not find any integrity violations."]


def test_legacy_boot_gets_an_advice():
    from supcleaner import health
    checks = health.security_checks({"SecureBoot": "unsupported"}, True)
    assert "msinfo32" in next(c for c in checks if c.name == "Démarrage sécurisé").advice


def test_sfc_failure_is_not_reported_as_success():
    from supcleaner.health import repair
    ok, _ = repair.sfc_summary("La protection des ressources Windows a trouvé des fichiers endommagés, "
                               "mais n'a pas réussi à réparer certains d'entre eux.")
    assert ok is False


def test_optional_drivers_inform_without_changing_the_score():
    class U:
        title = "Pilote audio"
    ok = health.Check("Sécurité", "x", "ok", "")
    c = health.optional_drivers_check([U()])
    assert c.level == "info" and "Pilote audio" in c.value and c.fix == "drivers"
    assert health.score([ok, c]) == 100


@pytest.mark.parametrize("virt, hypervisor, fix", [
    (False, False, "firmware"),            # cas réel : « Isolation du noyau » absente de Sécurité Windows
    (False, True, "devicesecurity"),       # un hyperviseur tourne : la virtualisation fonctionne
    (True, False, "devicesecurity"), (None, None, "devicesecurity")])
def test_memory_integrity_explains_a_missing_setting(virt, hypervisor, fix):
    d = dict(HEALTHY, Hvci={"Running": [0], "Configured": [0]}, Hw={"Virt": virt, "Hypervisor": hypervisor})
    c = by_name(health.security_checks(d, True), "Intégrité de la mémoire")
    assert c.level == "warn" and c.fix == fix
    assert ("virtualisation coupée" in c.value) is (fix == "firmware")
    assert ("masquer" if fix == "firmware" else "n'apparaît pas") in c.advice


def test_abandoned_software_is_to_be_removed_not_updated():
    from supcleaner.updates.software import Upgrade
    old = Upgrade("Microsoft 365 companion apps", "Microsoft.365CompanionApps", "1", "2", "winget")
    c = health.software_check([old], set())
    assert c.level == "warn" and "abandonné" in c.value and "désinstallez" in c.advice
    assert health.software_check([old], {old.id}).value == "tous à jour (1 ignoré(s))"
    assert health.software_check([old, Upgrade("Zoom", "Zoom.Zoom", "1", "2", "winget")], set()).value == "1 à mettre à jour : Zoom"
