"""Passage à Windows 11 : verdict de Windows, mesure du matériel, effet sur la note du bilan."""
from datetime import date, datetime, timezone

import pytest

from supcleaner import health
from supcleaner.health import win11

GIB = 1024 ** 3
OK_HW = {"Maker": "GenuineIntel", "Cpu": "Intel(R) Core(TM) i5-8250U", "Kind": "Intel64 Family 6 Model 142 Stepping 10",
         "Field": 128, "Bits": 64, "Mhz": 1800, "Threads": 8, "Ram": int(7.9 * GIB), "Disk": 118 * GIB}
OLD_HW = OK_HW | {"Kind": "Intel64 Family 6 Model 78 Stepping 3"}                  # 6e génération
TPM2 = {"Present": True, "Ready": True, "Spec": "2.0, 0, 1.38"}
WIN10 = {"Display": "22H2", "Build": "19045", "Ubr": 6456, "Edition": "Core"}
NOW = datetime(2026, 12, 28, tzinfo=timezone.utc)


def data(**changes):
    return {"Os": WIN10, "Tpm": TPM2, "SecureBoot": "on", "Hw": OK_HW, "Upgrade": None} | changes


@pytest.mark.parametrize("maker, kind, field, expected", [
    ("GenuineIntel", "Intel64 Family 6 Model 78 Stepping 3", 0, False),       # 6e génération
    ("GenuineIntel", "Intel64 Family 6 Model 142 Stepping 9", 128, False),    # 7e génération
    ("GenuineIntel", "Intel64 Family 6 Model 142 Stepping 9", 16, True),      # 8e génération, mêmes numéros
    ("GenuineIntel", "Intel64 Family 6 Model 85 Stepping 4", 0, True),
    ("GenuineIntel", "Intel64 Family 6 Model 140 Stepping 1", 0, True),       # 11e génération
    ("AuthenticAMD", "AMD64 Family 23 Model 17 Stepping 0", 0, False),        # Ryzen 2000 mobile
    ("AuthenticAMD", "AMD64 Family 23 Model 24 Stepping 1", 0, True),         # Ryzen 3000 mobile
    ("Qualcomm Technologies Inc", "ARMv8 (64-bit) Family 8 Model 805", 0, None), ("GenuineIntel", "", 0, None)])
def test_processor_rules(maker, kind, field, expected):
    assert win11.accepted_cpu({"Maker": maker, "Kind": kind, "Field": field}) is expected


def test_measured_hardware():
    assert win11.verdict(data(), True).possible is True
    v = win11.verdict(data(Hw=OLD_HW | {"Ram": 2 * GIB, "Disk": 32 * GIB}), True)
    assert v.possible is False and not v.in_bios and len(v.reasons) == 3
    v = win11.verdict(data(Tpm={"Present": False}), True)
    assert v.possible is False and v.in_bios
    assert win11.verdict(data(Tpm={"Present": False}), False).possible is None     # réponse douteuse sans droits
    assert win11.verdict(data(Hw=None), True).possible is None
    assert win11.verdict(data(Hw=OK_HW | {"Kind": "?"}, SecureBoot="unsupported"), True).possible is None


def test_windows_own_answer_comes_first():
    rows = [{"Name": "22H2", "UpgEx": "Green", "Red": "None"},                      # Windows 10 : hors sujet
            {"Name": "NI22H2", "UpgEx": "Green", "Red": "None"},
            {"Name": "GE25H2", "UpgEx": "Red", "Red": "CpuFms Tpm"}]
    v = win11.verdict(data(Upgrade=rows), True)
    assert v.possible is False and v.reasons == [win11.TEXT["CpuFms"]]              # TPM 2.0 vue depuis
    assert win11.verdict(data(Upgrade=rows[1], Hw=OLD_HW), True).possible is True   # une seule ligne : pas une liste
    assert win11.verdict(data(Upgrade=rows[:1], Hw=OLD_HW), True).possible is False
    v = win11.verdict(data(Upgrade=[{"Name": "GE25H2", "UpgEx": "Red", "Red": "Tpm"}]), True)
    assert v.possible is True                                                      # activée depuis dans le BIOS
    v = win11.verdict(data(Upgrade=[{"Name": "GE25H2", "UpgEx": "Red", "Red": "SModeState"}]), True)
    assert v.possible is False and "SModeState" in v.why


def windows(**changes):
    return next(c for c in health.update_checks(data(**changes), NOW) if c.name == "Version de Windows")


def test_the_report_is_explicit_and_only_caps_when_the_upgrade_is_possible():
    good = [health.Check("Sécurité", "x", "ok", "")] * 30
    c = windows()
    assert c.level == "bad" and "compatible avec Windows 11" in c.value
    assert health.score(good + [c]) == 69
    assert health.cap_reason(good + [c]) == ("Note plafonnée à 69 (au lieu de 97) tant que ceci n'est pas corrigé : "
                                             "Version de Windows.")
    c = windows(Hw=OLD_HW)
    assert c.level == "warn" and "ne peut pas passer à Windows 11 (processeur absent" in c.value
    assert "ne plafonne pas" in c.advice and "gratuitement" in c.advice
    assert health.score(good + [c]) == 98 and health.cap_reason(good + [c]) == ""
    c = windows(Tpm={"Present": False})
    assert c.level == "bad" and "réglage du BIOS" in c.value
    c = windows(Hw=None)
    assert c.level == "warn" and "non vérifiée" in c.value
    for text in (windows().advice, windows(Hw=OLD_HW).advice):
        assert "payant" not in text
    late = health.version_check(WIN10, date(2027, 10, 13), win11.Verdict(False, ["x"]))
    assert "a pris fin le 12/10/2027" in late.advice


def test_missing_chip_on_an_old_pc_does_not_cap_the_score():
    def chip(hw):
        d = data(Hw=hw, Tpm={"Present": False})
        return next(c for c in health.security_checks(d, True) if c.name == "Puce de sécurité (TPM)")
    assert chip(OLD_HW).level == "warn" and chip(OK_HW).level == "bad"
