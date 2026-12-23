"""Contrôle des pièges du français (tools/frcheck.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import frcheck as fc  # noqa: E402


def msgs(found):
    return [f.message for f in found]


def test_encoding_problems():
    assert "BOM" in msgs(fc.check_text("\ufeffbonjour".encode("utf-8"), "a.py"))[0]
    assert "pas en UTF-8" in msgs(fc.check_text("règle".encode("cp1252"), "a.py"))[0]
    assert "mauvais encodage" in msgs(fc.check_text("R\u00c3\u00a9gles".encode("utf-8"), "a.py"))[0]
    assert "mauvais encodage" in msgs(fc.check_text("lâ\u20ac\u2122outil".encode("utf-8"), "a.py"))[0]
    assert fc.check_text("Règles écrites à la main, très lisibles.".encode("utf-8"), "a.py") == []


def test_decomposed_accent_and_invisible_characters():
    decomposed = "Re\u0301gles"                       # « e » + accent aigu séparé
    assert "accent décomposé" in msgs(fc.check_text(decomposed.encode("utf-8"), "a.py"))[0]
    assert "largeur nulle" in msgs(fc.check_text("mot\u200bmot".encode("utf-8"), "a.py"))[0]
    assert "cadratin" in msgs(fc.check_text("a \u2014 b".encode("utf-8"), "a.py"))[0]


def test_python_code_pitfalls():
    code = ('début = 1\n'                                     # nom avec accent
            'x = open("f.txt")\n'                                 # texte sans encodage
            'y = open("f.bin", "rb")\n'                           # binaire : correct
            'z = open("f.txt", "w", encoding="utf-8")\n'          # correct
            'p.read_text()\n'
            'p.write_text("é", encoding="utf-8")\n'
            'subprocess.run(["x"], text=True)\n'
            'subprocess.run(["x"], text=True, encoding="utf-8")\n'
            'webbrowser.open("https://exemple.fr")\n'
            'os.open("f", 0)\n'
            's = "Texte\u00a0: avec espace insécable"  # commentaire\u00a0: aussi permis\n')
    found = msgs(fc.check_python(code, "a.py"))
    assert len(found) == 4, found
    assert any("début" in m for m in found)
    assert sum("open()" in m for m in found) == 1
    assert any("read_text" in m for m in found) and any("subprocess.run" in m for m in found)


def test_typographic_characters_outside_strings():
    found = msgs(fc.check_python("x = 1\u00a0+ 2\n", "a.py"))
    assert found and ("insécable" in found[0] or "illisible" in found[0])


def test_project_is_clean():
    assert [str(f) for f in fc.run()] == []
