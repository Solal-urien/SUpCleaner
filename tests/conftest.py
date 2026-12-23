"""Outils partagés par les tests."""
import os
import sys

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
