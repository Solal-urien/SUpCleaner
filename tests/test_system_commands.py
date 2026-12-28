"""Outils de Windows appelés par leur chemin complet."""


def test_system_commands_use_full_paths(monkeypatch, tmp_path):
    """Les commandes système partent bien avec leur chemin complet ET tous leurs arguments."""
    import subprocess
    from types import SimpleNamespace
    from supcleaner.core import ps, sysbin
    from supcleaner.core.registry import Registry
    from supcleaner.cleaning import special_rules
    from supcleaner.core.models import CleanReport, ScanEntry
    calls = []
    fake_run = lambda args, **kw: calls.append(args) or SimpleNamespace(returncode=0, stdout=b"ok", stderr=b"")
    monkeypatch.setattr(subprocess, "run", fake_run)
    R = Registry()
    assert R.export_key("HKCU", r"Software\X", str(tmp_path / "x.reg"), 32)
    R.delete_tree("HKLM", r"Software\Y")
    assert calls[0] == [sysbin.REG, "export", r"HKCU\Software\X", str(tmp_path / "x.reg"), "/y", "/reg:32"]
    assert calls[1] == [sysbin.REG, "delete", r"HKLM\Software\Y", "/f", "/reg:64"]
    monkeypatch.setattr(ps.sys, "platform", "win32")
    ps.run("Get-Date")
    assert calls[2][0] == sysbin.POWERSHELL and calls[2][-1].endswith("Get-Date")
    rule = special_rules.DnsCacheRule()
    rep = CleanReport(simulated=False)
    rule.clean(ScanEntry(rule.id, rule.name, rule.section, items=1), None, rep)
    assert calls[3] == [sysbin.IPCONFIG, "/flushdns"] and rep.items_deleted == 1
