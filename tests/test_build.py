"""Création de l'exécutable : recette, propriétés, ancien exe encore ouvert."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import build_exe  # noqa: E402


def test_every_data_file_is_in_the_pyinstaller_recipe():
    spec = (ROOT / "SUpCleaner.spec").read_text(encoding="utf-8")
    assets = ROOT / "supcleaner" / "assets"        # copié en entier par la recette
    kinds = {p.suffix for p in (ROOT / "supcleaner").rglob("*") if p.is_file() and p.parent != assets} - {".py", ".pyc"}
    assert kinds <= {".yaml", ".svg", ".ico", ".png"}, f"type de fichier absent de SUpCleaner.spec : {kinds}"
    assert '"*.yaml"' in spec and '"*.svg"' in spec and '"assets" / "*"' in spec


def test_version_shown_by_windows():
    sys.path.insert(0, str(ROOT / "tools"))
    import build_exe
    assert "(0, 12, 0, 0)" in build_exe.version_text("0.12.0")


def test_running_exe_is_detected_before_the_build(monkeypatch, tmp_path):
    (tmp_path / "a.exe").write_bytes(b"x")
    (tmp_path / "notes.txt").write_bytes(b"x")
    assert build_exe.locked_file(tmp_path) is None
    assert build_exe.locked_file(tmp_path / "absent") is None

    def refuse(self, *a, **k):
        raise PermissionError(13, "utilisé")
    monkeypatch.setattr(Path, "open", refuse)
    assert build_exe.locked_file(tmp_path) == tmp_path / "a.exe"


def test_github_can_neither_publish_nor_sign():
    """La création des versions reste sur le PC de l'auteur : GitHub Actions n'a que le droit de lire."""
    text = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    assert "contents: read" in text and "write" not in text and "secrets." not in text and "release create" not in text
