"""winapp2.ini n'est pas signé : contrôle du fichier reçu, et limites de ce qu'une règle peut supprimer."""
import io
import os
import time

import pytest
from conftest import make_dir_link

from supcleaner.cleaning import engine, guard, winapp2
from supcleaner.cleaning.base import Context
from supcleaner.core.config import OLD_DEFAULT_COOKIES, Settings


@pytest.fixture
def pc(tmp_path, monkeypatch):
    """Faux PC : Windows, un compte, des programmes."""
    home = tmp_path / "Users" / "moi"
    for var, path in {"SystemDrive": tmp_path, "WINDIR": tmp_path / "Windows", "USERPROFILE": home,
                      "PUBLIC": tmp_path / "Users" / "Public", "ProgramFiles": tmp_path / "Programmes",
                      "ProgramFiles(x86)": tmp_path / "Programmes86", "ProgramData": tmp_path / "ProgramData",
                      "APPDATA": home / "AppData" / "Roaming", "LOCALAPPDATA": home / "AppData" / "Local",
                      "TEMP": home / "AppData" / "Local" / "Temp", "TMP": home / "AppData" / "Local" / "Temp"}.items():
        path.mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv(var, str(path))
    for var in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        monkeypatch.delenv(var, raising=False)
    return tmp_path


def put(root, *names):
    for n in names:
        p = root / n
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")


def scan(*keys):
    text = "[T *]\n" + "".join(f"FileKey{i}={k}\n" for i, k in enumerate(keys, 1))
    entry = winapp2.Winapp2Rule(winapp2.parse(text)[0], "w2_t").scan(Context(Settings(), is_admin=True))
    return sorted(f.name for f in entry.files), entry.note


@pytest.mark.parametrize("key, files, kept", [
    (r"%WinDir%\System32\LogFiles|*|RECURSE", ["Windows/System32/LogFiles/a.log", "Windows/System32/LogFiles/b.dll"], ["a.log"]),
    (r"%WinDir%\System32|*.dll;*.log", ["Windows/System32/kernel32.dll", "Windows/System32/x.log"], ["x.log"]),
    (r"%WinDir%|*.exe;*.log", ["Windows/explorer.exe", "Windows/x.log"], ["x.log"]),
    (r"%WinDir%\System32\config|S*;*.log", ["Windows/System32/config/SYSTEM", "Windows/System32/config/x.log"], ["x.log"]),
    (r"%WinDir%\System32\config\systemprofile\AppData\X|*|RECURSE",
     ["Windows/System32/config/systemprofile/AppData/X/a.dll"], ["a.dll"]),
    (r"%WinDir%\System32\drivers\etc|hosts*", ["Windows/System32/drivers/etc/hosts", "Windows/System32/drivers/etc/hosts.bak"],
     ["hosts.bak"]),
    (r"%WinDir%\Temp|*|RECURSE", ["Windows/Temp/setup.exe"], ["setup.exe"]),
    (r"%UserProfile%\Projets|*|RECURSE", ["Users/moi/Projets/these.docx", "Users/moi/Projets/x.tmp"], ["x.tmp"]),
    (r"%UserProfile%\Documents\Jeu|*.jpg;*.log", ["Users/moi/Documents/Jeu/a.jpg", "Users/moi/Documents/Jeu/b.log"], ["b.log"]),
    (r"%UserProfile%\.thumbnails|*|RECURSE", ["Users/moi/.thumbnails/a.png"], ["a.png"]),
    (r"%UserProfile%\.ssh|id_*", ["Users/moi/.ssh/id_ed25519"], []),
    (r"%AppData%\Jeu|*|RECURSE", ["Users/moi/AppData/Roaming/Jeu/a.png", "Users/moi/AppData/Roaming/Jeu/coffre.kdbx"], ["a.png"]),
    (r"%ProgramFiles%\Soft|*|RECURSE", ["Programmes/Soft/bin/soft.exe", "Programmes/Soft/x.dat"], ["x.dat"]),
    (r"%ProgramFiles%\Soft\Cache|*|RECURSE", ["Programmes/Soft/Cache/old.exe"], ["old.exe"]),
    (r"%ProgramFiles%\Soft|vcredist*.exe", ["Programmes/Soft/vcredist_x64.exe"], ["vcredist_x64.exe"]),
])
def test_a_rule_never_deletes_what_matters(pc, key, files, kept):
    put(pc, *files)
    names, note = scan(key)
    assert names == kept
    assert ("gardé" in note) == (len(kept) < len(files))


@pytest.mark.parametrize("key", [
    r"%WinDir%\System32|*|RECURSE", r"%WinDir%\System32|*", r"%WinDir%\*|*.*|RECURSE", r"%UserProfile%\Documents|*",
    r"%UserProfile%\Documents|?*", r"%LocalAppData%\Packages|*.log|RECURSE", r"%AppData%\Microsoft|*|REMOVESELF",
    r"%WinDir%\System32\Tasks\X|*.log|RECURSE"])
def test_whole_folders_of_windows_and_of_the_user_are_refused(pc, key):
    put(pc, "Windows/System32/x.log", "Windows/System32/Tasks/X/x.log", "Users/moi/Documents/x.log",
        "Users/moi/AppData/Local/Packages/x.log", "Users/moi/AppData/Roaming/Microsoft/x.log")
    names, note = scan(key)
    assert names == [] and "par sécurité" in note


def test_a_link_is_judged_where_it_leads(pc):
    put(pc, "Windows/System32/x.log", "Windows/System32/kernel32.dll")
    cache = pc / "Users" / "moi" / "AppData" / "Local" / "Cache"
    make_dir_link(pc / "Windows" / "System32", cache)
    assert scan(r"%LocalAppData%\Cache|*|RECURSE")[0] == []
    assert scan(r"%LocalAppData%\Cache|*.dll;*.log")[0] == ["x.log"]


@pytest.mark.parametrize("path, reason", [
    (r"\\serveur\partage\x", "adresse réseau"), ("//serveur/x", "adresse réseau"), ("relatif/x", "chemin incomplet")])
def test_paths_refused_without_looking(path, reason):
    assert guard.outside(path) == reason
    assert winapp2._globs(path) == []


def test_password_files_are_flagged_whatever_the_name():
    rule = winapp2.Winapp2Rule(winapp2.parse("[Cache *]\nFileKey1=%LocalAppData%\\X|Login Data\n")[0], "x")
    assert "mots de passe" in rule.sensitive and not engine.recommended(rule)


# ------------------------------------------------------------------ fichier reçu
def ini(version="261121", n=1200, extra=""):
    return f"; Version: {version}\n" + "".join(f"[Logiciel {i} *]\nFileKey1=%AppData%\\L{i}|*.log\n" for i in range(n)) + extra


def serve(monkeypatch, text, url=winapp2.URL):
    asked = []

    class Answer(io.BytesIO):
        def geturl(self):
            return url

    def urlopen(req, timeout):
        asked.append(req)
        return Answer(text.encode("utf-8"))
    monkeypatch.setattr(winapp2.urllib.request, "urlopen", urlopen)
    return asked


@pytest.mark.parametrize("text, reason", [
    (ini(n=50), "50 entrées"), ("<html>erreur</html>", "numéro de version"), (ini("260101"), "plus ancien"),
    (ini("261201", n=1100), "suspect"), (ini(extra="[X *]\nDetectFile=\\\\pirate\\x\n"), "chemin interdit"),
    (ini(extra="[X *]\nFileKey1=%AppData%\\..\\..\\x|*\n"), "chemin interdit")])
def test_a_suspicious_file_never_replaces_the_good_one(monkeypatch, text, reason):
    good = ini(n=2300)
    winapp2.local_path().write_text(good, encoding="utf-8")
    if reason == "chemin interdit":
        winapp2.local_path().write_text(ini(), encoding="utf-8")
        good = ini()
    serve(monkeypatch, text)
    with pytest.raises(ValueError, match=reason):
        winapp2.download()
    assert winapp2.installed_text() == good


def test_redirection_and_huge_file_are_refused(monkeypatch):
    serve(monkeypatch, ini(), url="https://ailleurs.example/Winapp2.ini")
    with pytest.raises(ValueError, match="redirigé"):
        winapp2.download()
    monkeypatch.setattr(winapp2, "MAX_BYTES", 100)
    serve(monkeypatch, ini())
    with pytest.raises(ValueError, match="gros"):
        winapp2.download()
    assert not winapp2.local_path().exists()


def test_rules_are_updated_once_a_week(monkeypatch):
    asked = serve(monkeypatch, ini())
    assert winapp2.update() and winapp2.version() == "261121"
    assert not winapp2.update() and len(asked) == 1
    old = time.time() - 8 * 24 * 3600
    os.utime(winapp2.local_path(), (old, old))
    assert not winapp2.update() and len(asked) == 2                    # même contenu : rien à recharger
    os.utime(winapp2.local_path(), (old, old))
    serve(monkeypatch, ini("261130"))
    assert engine.refresh_community() is not None and winapp2.version() == "261130"


def test_no_connection_keeps_the_rules(monkeypatch):
    def offline(*_a, **_k):
        raise OSError("pas de réseau")
    monkeypatch.setattr(winapp2.urllib.request, "urlopen", offline)
    assert engine.refresh_community() is None


# ------------------------------------------------------------------ cookies conservés
def test_sites_kept_without_being_chosen_are_forgotten():
    assert Settings().cookie_whitelist == []
    Settings(cookie_whitelist=list(OLD_DEFAULT_COOKIES)).save()
    assert Settings.load().cookie_whitelist == []
    chosen = sorted(OLD_DEFAULT_COOKIES)                               # enregistrée par la page Paramètres
    Settings(cookie_whitelist=chosen).save()
    assert Settings.load().cookie_whitelist == chosen
