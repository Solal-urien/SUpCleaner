"""Démarrage : aucune suppression sans sauvegarde, restauration exacte."""
import pytest

from supcleaner import startup as st
from supcleaner.core import registry


@pytest.fixture
def reg(monkeypatch):
    fake = registry.FakeRegistry()
    monkeypatch.setattr(registry, "REG", fake)
    return fake


def test_startup_command_with_variables_is_restored_as_expandable(reg, monkeypatch):
    seen = {}
    monkeypatch.setattr(reg, "set_string", lambda h, p, n, d, view=64, expand=False: seen.update(expand=expand))
    reg.put("HKCU", st.RUN, {"App": r"%ProgramFiles%\App\app.exe"})
    st.delete(st._registry_items()[0])
    st.restore(0)
    assert seen["expand"] is True


def test_startup_entry_is_not_deleted_if_the_backup_fails(reg, monkeypatch):
    reg.put("HKCU", st.RUN, {"App": "app.exe"})
    item = st._registry_items()[0]

    def full(_rows):
        raise OSError("disque plein")
    monkeypatch.setattr(st, "_save_backups", full)
    with pytest.raises(OSError):
        st.delete(item)
    assert "App" in reg.values("HKCU", st.RUN)


def test_service_backup_survives_a_failed_restore(monkeypatch):
    item = st.StartupItem(st.KIND_SERVICE, "Svc", "x", True, "", "", service="Svc", start_mode="Auto")
    st._remember_service(item)

    def boom(*a, **k):
        raise RuntimeError("accès refusé")
    monkeypatch.setattr(st.ps, "run", boom)
    with pytest.raises(RuntimeError):
        st.restore(0)
    assert len(st.backups()) == 1


def test_service_that_refuses_to_stop_is_still_restored_on_wake():
    from supcleaner.perf import optimizer as opt
    modes = []

    def refuse(_name):
        raise RuntimeError("arrêt refusé")
    ops = opt.Ops(set_service_mode=lambda i, m: modes.append(m), stop_service=refuse,
                  start_service=lambda n: None)
    svc = st.StartupItem(st.KIND_SERVICE, "Svc", "x", True, "en cours", "", service="Svc", start_mode="Auto")
    errors = opt.sleep(opt.AppGroup("k", "App", items=[svc]), ops)
    assert errors and "k" in opt.load_state()
    opt.wake("k", ops)
    assert modes == ["Manual", "Auto"]
