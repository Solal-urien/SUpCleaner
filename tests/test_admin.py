"""Demande des droits administrateur au lancement."""
import sys

import pytest

from supcleaner.core import admin


@pytest.mark.parametrize("frozen, argv, expected", [
    (True, ["SUpCleaner.exe"], True),
    (True, ["SUpCleaner.exe", "--admin"], True),
    (True, ["SUpCleaner.exe", admin.RELAUNCHED], False),      # jamais de relance en boucle
    (False, ["run.py"], False),
    (False, ["run.py", "--admin"], True),
    (False, ["run.py", "--admin", admin.RELAUNCHED], False),
])
def test_when_admin_rights_are_requested(monkeypatch, frozen, argv, expected):
    monkeypatch.setattr(sys, "frozen", frozen, raising=False)
    assert admin.wants_admin(argv) is expected


def test_relaunch_is_marked_once(monkeypatch):
    import ctypes
    from types import SimpleNamespace
    seen = []
    shell = SimpleNamespace(ShellExecuteW=lambda *a: (seen.append(a), 42)[1])
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(shell32=shell), raising=False)
    monkeypatch.setattr(admin, "IS_WINDOWS", True)
    monkeypatch.setattr(sys, "argv", ["run.py", "--admin", admin.RELAUNCHED])
    assert admin.relaunch_as_admin()
    assert seen[0][1] == "runas" and seen[0][3] == f"-m supcleaner {admin.RELAUNCHED}"
