"""Recherche de tous les restes de logiciels."""
import os
import time
from types import SimpleNamespace

import pytest

from conftest import make_dir_link
from supcleaner import orphans, orphans as orp
from supcleaner.uninstaller import Program

DAY = 86400


def make(base, name, files=None, age_days=60, exe=False):
    d = base / name
    d.mkdir(parents=True)
    for i, (fname, data) in enumerate(({"data.bin": b"x" * 100} if files is None else files).items()):
        f = d / fname
        f.write_bytes(data)
        t = time.time() - age_days * DAY
        os.utime(f, (t, t))
    if exe:
        (d / "app.exe").write_bytes(b"MZ")
        t = time.time() - age_days * DAY
        os.utime(d / "app.exe", (t, t))
    return d


@pytest.fixture
def pf(tmp_path):
    pf = tmp_path / "Program Files"
    make(pf, "Wondershare", exe=True)                               # désinstallé, repéré par Nettoyage
    make(pf, "Opera Software", {"cache.dat": b"y" * 40})             # données seules, ancien
    make(pf, "VideoLAN", exe=True)                                   # installé (VLC media player)
    make(pf, "Adobe", exe=True)                                      # éditeur d'un programme installé
    make(pf, "Realtek", exe=True)                                    # matériel : jamais proposé
    make(pf, "Common Files", exe=True)                               # Windows : jamais proposé
    make(pf, "NouveauTruc", exe=True, age_days=1)                    # récent : confiance faible
    make(pf, "Outil Perso", exe=True)                                # en cours d'exécution
    make(pf, "Restes Vides", {})                                           # vide
    return pf


PROGS = [Program("VLC media player", "VideoLAN", location="", key="vlc"),
         Program("Adobe Acrobat (64-bit)", "Adobe Inc.", key="acro")]


def test_finds_only_unclaimed_folders(pf):
    ctx = orp.Context(PROGS, owned=[str(pf / "Outil Perso" / "bin")], cleaner_hits=["Wondershare"])
    found = {o.name: o for o in orp.find_folders(ctx, [(pf, "Program Files")])}
    assert set(found) == {"Wondershare", "Opera Software", "NouveauTruc", "Restes Vides"}
    assert found["Wondershare"].confidence == "élevée" and "Nettoyage" in found["Wondershare"].reason
    assert found["Opera Software"].confidence == "élevée" and not found["Opera Software"].has_exe
    assert found["NouveauTruc"].confidence == "faible"
    assert found["Restes Vides"].confidence == "élevée" and found["Restes Vides"].files == 0
    assert found["Opera Software"].size == 40


def test_owned_parent_or_child_protects(pf):
    ctx = orp.Context([], owned=[str(pf / "Opera Software"), str(pf)], cleaner_hits=[])
    assert orp.find_folders(ctx, [(pf, "Program Files")]) == []          # PATH ou installation à la racine


def test_claimed_and_never_rules():
    keys = orp._keys([Program("Microsoft OneDrive", "Microsoft Corporation"),
                      Program("Spotify", store=True, package="SpotifyAB.SpotifyMusic_1.2_x64__zpdnekdrzrea0")])
    assert orp.claimed("OneDrive", keys) and orp.claimed("SpotifyMusic", keys)
    assert not orp.claimed("Wondershare", keys)
    assert orp.claimed("ab", keys)                                      # trop court pour conclure
    assert orp.never("Microsoft Edge") and orp.never("HP Inc") and orp.never(".vscode") and orp.never("pip")
    assert not orp.never("Wondershare")


def test_broken_shortcuts():
    targets = {r"C:\Users\s\Desktop\Ancien.lnk": r"C:\Program Files\Ancien\ancien.exe",
               r"C:\Users\s\Desktop\Ok.lnk": r"C:\Windows\notepad.exe",
               r"C:\Users\s\Desktop\Store.lnk": "",
               r"C:\Users\s\Desktop\Reseau.lnk": r"\\serveur\partage\x.exe"}
    out = orp.broken_shortcuts(targets, exists=lambda p: "notepad" in p)
    assert [o.name for o in out] == ["Ancien.lnk"] and out[0].kind == "Raccourci cassé"


def test_remove_refuses_unexpected_location(tmp_path, monkeypatch):
    base = tmp_path / "Program Files"
    d = make(base, "Wondershare")
    deep = make(base / "Garde", "Sous")
    monkeypatch.setattr(orp, "base_labels", lambda: [(base, "Program Files")])
    sent = []
    import supcleaner.core.fs as fs
    monkeypatch.setattr(fs, "send_to_recycle_bin", lambda p: sent.append(p.name))
    assert orp.remove(orp.Orphan(str(d), "Dossier", "Program Files", size=100)) == 100 and sent == ["Wondershare"]
    with pytest.raises(ValueError):
        orp.remove(orp.Orphan(str(deep), "Dossier", "Program Files"))
    assert orp.remove(orp.Orphan(str(base / "Absent"), "Dossier", "Program Files")) == 0


def test_links_are_never_offered(tmp_path):
    base = tmp_path / "ProgramData"
    real = make(base, "Vrai Reste")
    make_dir_link(real, base / "Menu Démarrer")      # jonction sous Windows, comme la vraie
    make(base, "Dossier Systeme")
    ctx = orp.Context([], owned=[], cleaner_hits=[])
    names = {o.name for o in orp.find_folders(ctx, [(base, "ProgramData")])}
    assert names == {"Vrai Reste", "Dossier Systeme"}                       # le lien n'est pas proposé
    with pytest.raises(ValueError):
        orp.remove(orp.Orphan(str(base / "Menu Démarrer"), "Dossier", "ProgramData"))


def test_hidden_system_attribute_detection(monkeypatch):
    from supcleaner.core import fsinfo

    class E:
        def is_symlink(self): return False
        def is_junction(self): return False
        def stat(self, **_kw): return os.stat_result((0,) * 10)
    monkeypatch.setattr(fsinfo, "attrs", lambda st: 0x2 | 0x4 | 0x10)
    assert orp.special(E())
    monkeypatch.setattr(fsinfo, "attrs", lambda st: 0x2)                     # caché seulement : pas exclu
    assert not orp.special(E())

    class J(E):
        def is_junction(self): return True
    assert orp.special(J())


def test_supcleaner_data_folder_is_protected(monkeypatch, tmp_path):
    import psutil
    import supcleaner.core.paths as paths
    monkeypatch.setattr(paths, "data_dir", lambda: tmp_path / "SUpCleaner")
    monkeypatch.setattr(psutil, "process_iter", lambda attrs: iter(()))
    import supcleaner.startup as st
    monkeypatch.setattr(st, "collect", lambda with_signatures=False: ([], []))
    owned = orp.owned_paths([])
    assert str(tmp_path / "SUpCleaner") in owned
    base = tmp_path
    make(base, "SUpCleaner")
    found = orp.find_folders(orp.Context([], owned, []), [(base, "AppData\\Local")])
    assert "SUpCleaner" not in {o.name for o in found}


def test_shared_and_vendor_folders_are_never_leftovers():
    """Capture du 13/12/2026 : composants partagés, noms génériques et effets audio HP proposés à tort."""
    from supcleaner.orphans import never
    for name in ("CEF", "ToastNotificationManagerCompat", "copilot", "Backup", "SoundResearch", "Nahimic"):
        assert never(name), name
    assert not never("OldGameLauncher")


def test_embedded_pdf_component_is_not_a_leftover():
    assert orphans.never("SolidDocuments")


OLD = time.time() - 90 * 86400


def folder(base, name, *files):
    d = base / name
    d.mkdir(parents=True)
    for f in files:
        p = d / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * 50)
        os.utime(p, (OLD, OLD))
    return d


def find(base, programs=(), services=()):
    ctx = orp.Context(list(programs), [], [], services=frozenset(services))
    return {o.name: o for o in orp.find_folders(ctx, [(base, "Program Files")])}


def test_windows_and_shared_folders_are_never_offered(tmp_path):
    for name in ("Whesvc", "SoftwareDistribution", "boost_interprocess", "WinSparkle", "Fortemedia", "Steinberg",
                 "VstPlugins"):
        folder(tmp_path, name, "a.dat")
    assert find(tmp_path) == {}


def test_folder_named_after_a_service_or_a_word_of_a_program(tmp_path):
    for name in ("vlc", "MonService", "Autre"):
        folder(tmp_path, name, "a.dat")
    vlc = Program("VLC media player", "VideoLAN")
    assert set(find(tmp_path, [vlc], ["monservice"])) == {"Autre"}
    assert set(find(tmp_path)) == {"vlc", "MonService", "Autre"}         # VLC désinstallé : vrai reste


@pytest.mark.parametrize("name, owner, services", [
    ("Cycling '74", Program("Ableton Live 12 Suite", "Ableton"), ()), ("Max 8", Program("Ableton Live 12", ""), ()),
    ("Piriform", Program("CCleaner Browser", "Gen Digital"), ()), ("Avast Software", Program("CCleaner", "X"), ()),
    ("iLok License Manager", None, ["pacelicensedservices"])])
def test_related_names(tmp_path, name, owner, services):
    folder(tmp_path, name, "a.dat")
    assert find(tmp_path, [owner] if owner else [], services) == {}
    assert name in find(tmp_path)


@pytest.mark.parametrize("name, files", [
    ("Plugin Alliance", ["reglages.dat"]), ("Inconnu Audio", ["x.vst3"]), ("Inconnu Audio", ["VST/x.dll"]),
    ("Inconnu Audio", ["x.vst3/Contents/a.bin"])])
def test_audio_modules_stay_at_low_confidence(tmp_path, name, files):
    folder(tmp_path, name, *files)
    o = find(tmp_path)[name]
    assert o.confidence == "faible" and "musique" in o.reason


def test_signer_removes_or_names_the_owner(tmp_path):
    for name in ("ErgonomicKBNotification", "XSense", "Gardien", "Faux"):
        folder(tmp_path, name, "app.exe", "petit.dll")
    signers = {"ErgonomicKBNotification": (True, "Microsoft Corporation"), "XSense": (True, "Société Inconnue"),
               "Gardien": (True, "VideoLAN"), "Faux": (False, "Microsoft Corporation")}
    programs = [Program("VLC media player", "VideoLAN")]
    found = list(find(tmp_path, programs).values())

    def describe(paths):
        return {p: SimpleNamespace(signed="Valide" if s else "Non signé", signer=w if s else "", company=w)
                for p in paths for s, w in [signers[os.path.basename(os.path.dirname(p))]]}
    kept = {o.name: o for o in orp.check_signers(found, programs, describe)}
    assert set(kept) == {"XSense", "Faux"}                               # un nom sans signature ne protège pas
    assert "éditeur : Société Inconnue" in kept["XSense"].reason


def test_firefox_leftovers_are_offered_with_care(tmp_path):
    """Cas réel (1.5.2) : profil Firefox vu par Nettoyage et Extensions, absent du Désinstalleur et des restes."""
    make(tmp_path, "Mozilla", {"logins.json": b"{}"}, age_days=400)
    bases = [(tmp_path, "AppData\\Roaming")]
    service = Program("Mozilla Maintenance Service", "Mozilla", key="m")         # reste souvent après Firefox
    (o,) = orp.find_folders(orp.Context([service], [], ["Mozilla Firefox"], firefox=False), bases)
    assert o.confidence == "moyenne" and "mots de passe" in o.reason
    for ctx in (orp.Context([], [], []),
                orp.Context([Program("Mozilla Firefox (x64 fr)", "Mozilla", key="f")], [], [], firefox=False),
                orp.Context([Program("Mozilla Thunderbird", "Mozilla", key="t")], [], [], firefox=False)):
        assert orp.find_folders(ctx, bases) == []
