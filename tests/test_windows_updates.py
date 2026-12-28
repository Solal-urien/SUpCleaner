"""Mises à jour de Windows."""
from supcleaner.updates import drivers as dv


def test_windows_updates_parse_and_order():
    from supcleaner.updates import windows as wu
    ups = wu.parse([{"Id": "a" * 8 + "-1111-2222-3333-444455556666", "Title": "Mise à jour facultative", "KB": "",
                     "Severity": "", "Size": 10, "Recommended": False},
                    {"Id": "b" * 8 + "-1111-2222-3333-444455556666", "Title": "2026-12 .NET Framework", "KB": "5070001",
                     "Severity": "Important", "Size": 80_000_000, "Recommended": True, "Reboot": 1},
                    {"Id": "c" * 8 + "-1111-2222-3333-444455556666", "Title": "Security Update", "KB": "5070002,5070003",
                     "Severity": "Critical", "Size": 5, "Recommended": True}])
    assert [u.title for u in ups] == ["Security Update", "2026-12 .NET Framework", "Mise à jour facultative"]
    assert ups[0].kb == "KB5070002, KB5070003" and ups[0].severity == "Critique" and ups[1].reboot
    s = dv.install_script(["c" * 8 + "-1111-2222-3333-444455556666"], wu.SOFTWARE)
    assert "Type='Software' and IsHidden=0" in s and "Type='Driver'" not in s
