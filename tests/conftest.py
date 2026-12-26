"""Outils partagés par les tests."""
import os
import subprocess
import sys
import tempfile
import urllib.request

import pytest


def make_dir_link(target, link) -> None:
    """Crée un lien vers un dossier : lien symbolique, ou jonction sous Windows.

    Sous Windows, un lien symbolique exige l'administrateur ou le mode développeur ;
    une jonction (l'équivalent Windows, que SUpCleaner rencontre le plus) n'exige rien.
    """
    try:
        os.symlink(target, link, target_is_directory=True)
        return
    except OSError:
        if sys.platform != "win32":
            raise
    try:
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    except (ImportError, OSError) as e:
        pytest.skip(f"impossible de créer un lien de dossier ici : {e}")


@pytest.fixture(autouse=True)
def no_real_process(monkeypatch):
    """Les règles ignorent un programme ouvert : sans ceci, un vrai Chrome ouvert sur le PC fait
    échouer les tests. Un test qui veut un programme « ouvert » remplit lui-même Context._procs."""
    from supcleaner.cleaning.base import Context
    monkeypatch.setattr(Context, "running_processes", lambda self: self._procs or set())


# Dossiers personnels, partagés et de programmes : chaque test reçoit un faux PC vide
PC_DIRS = {"LOCALAPPDATA": "local", "APPDATA": "roaming", "PROGRAMDATA": "programdata", "PUBLIC": "public",
           "USERPROFILE": "profile", "ProgramFiles": "pf", "ProgramFiles(x86)": "pf86"}


@pytest.fixture(autouse=True)
def isolated_pc(monkeypatch, tmp_path_factory):
    """Aucun test ne lit ni ne supprime les vrais fichiers du PC.

    Constaté sur GitHub Actions : un test trouvait le vrai raccourci de Firefox sur le Bureau public.
    Deux protections : les dossiers de Windows pointent vers un dossier temporaire vide, et les
    fonctions de suppression refusent tout ce qui est hors du dossier temporaire ou du faux registre.
    """
    from supcleaner.core import fs, registry
    pc = tmp_path_factory.mktemp("pc")
    for var, sub in PC_DIRS.items():
        (pc / sub).mkdir()
        monkeypatch.setenv(var, str(pc / sub))

    allowed = [os.path.normcase(os.path.realpath(d)) for d in (tempfile.gettempdir(), tmp_path_factory.getbasetemp())]

    def guarded(real):
        def call(path, *args, **kwargs):
            # dossier parent résolu, mais pas l'élément lui-même : un lien est jugé là où il se trouve
            plain = str(path).removeprefix("\\\\?\\")
            where = os.path.normcase(os.path.realpath(os.path.dirname(os.path.abspath(plain))))
            if not any(where == a or where.startswith(a + os.sep) for a in allowed):
                pytest.fail(f"un test a voulu supprimer un vrai fichier : {path}")
            return real(path, *args, **kwargs)
        return call

    real_run, real_delete_tree = subprocess.run, registry.Registry.delete_tree

    def delete_tree(self, hive, path, *args, **kwargs):
        if subprocess.run is real_run:       # un test qui simule reg.exe peut vérifier la commande
            refuse(self, hive, path)
        return real_delete_tree(self, hive, path, *args, **kwargs)

    def refuse(self, hive, path, *args, **kwargs):
        pytest.fail(f"un test a voulu modifier le vrai registre : {hive}, {path}")

    def offline(*args, **kwargs):
        pytest.fail("un test a voulu aller sur Internet")
    monkeypatch.setattr(urllib.request, "urlopen", offline)
    for name in ("delete_file", "send_to_recycle_bin"):
        monkeypatch.setattr(fs, name, guarded(getattr(fs, name)))
    monkeypatch.setattr(registry.Registry, "delete_tree", delete_tree)
    for name in ("delete_value", "set_string", "set_binary", "set_dword"):
        monkeypatch.setattr(registry.Registry, name, refuse)       # FakeRegistry a ses propres versions


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """Application « installée », lancée depuis son exécutable."""
    from supcleaner.core import updater as up
    folder = tmp_path / "SUpCleaner"
    (folder / "_internal").mkdir(parents=True)
    (folder / "SUpCleaner.exe").write_text("vieux", encoding="utf-8")
    (folder / "_internal" / "disparu.dll").write_text("vieux", encoding="utf-8")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(folder / "SUpCleaner.exe"))
    monkeypatch.setattr(up, "_self_test", lambda exe: None)
    return up.app_folder()


# ---------------------------------------------------------------------------
# Hypothesis (tests par propriétés)
#   profil « supcleaner » (défaut) : déterministe, mêmes cas à chaque exécution
#   profil « explorer » : aléatoire et plus de cas, pour chercher de nouveaux bugs
#       $env:HYPOTHESIS_PROFILE = "explorer"; python -m pytest tests/test_properties.py
# ---------------------------------------------------------------------------
try:
    from hypothesis import HealthCheck, settings

    settings.register_profile("supcleaner", derandomize=True, max_examples=100, deadline=None,
                              suppress_health_check=[HealthCheck.too_slow])
    settings.register_profile("explorer", max_examples=1000, deadline=None,
                              suppress_health_check=[HealthCheck.too_slow])
    settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "supcleaner"))
except ImportError:  # Hypothesis absent : les tests de propriétés seront ignorés
    pass
