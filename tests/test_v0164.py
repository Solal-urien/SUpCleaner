"""0.16.4 : le test de mutation travaille sur une copie du projet."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import mutation  # noqa: E402


def test_mutation_uses_a_complete_copy(tmp_path):
    copy = mutation.copy_project(tmp_path / "copie")
    for cfg in (ROOT / "tools").glob("cosmic-ray*.toml"):
        import tomllib
        conf = tomllib.loads(cfg.read_text(encoding="utf-8"))["cosmic-ray"]
        assert (copy / conf["module-path"]).is_file()
        assert all((copy / w).is_file() for w in conf["test-command"].split() if w.startswith("tests/"))
    assert (copy / "pytest.ini").is_file() and not (copy / ".venv").exists() and not (copy / ".git").exists()
