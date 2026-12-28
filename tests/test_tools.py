"""Outils de vérification du code."""
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import mutation  # noqa: E402
import stale  # noqa: E402


def test_cosmic_ray_config_uses_exact_python():
    fake = r"C:\Users\x y\Documents\supcleaner\.venv\Scripts\python.exe"
    for cfg in sorted((ROOT / "tools").glob("cosmic-ray*.toml")):
        out = mutation.venv_config(cfg, fake)
        conf = tomllib.loads(out.read_text(encoding="utf-8"))["cosmic-ray"]
        original = tomllib.loads(cfg.read_text(encoding="utf-8"))["cosmic-ray"]
        assert conf["test-command"] == f'"{fake}" ' + original["test-command"][len("python "):]
        assert conf["module-path"] == original["module-path"]


def test_check_no_longer_runs_mutation():
    import check
    assert not hasattr(check, "mutation") and all("cosmic" not in " ".join(c) for _, c in check.STEPS)


def test_mutation_score_ignores_incompetent():
    from collections import Counter
    assert mutation.score(Counter(killed=3, survived=1, incompetent=50)) == "75%"
    assert mutation.score(Counter(incompetent=2)) == "n/a"


def make_project(root: Path) -> None:
    for f in ("supcleaner/__init__.py", "supcleaner/core/fs.py", "tests/test_a.py", "tools/check.py"):
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        (root / f).write_text("x = 1\n", encoding="utf-8")


def test_stale_files_detected_and_cleaned(tmp_path):
    make_project(tmp_path)
    stale.write_manifest(tmp_path)
    assert stale.stale(tmp_path) == []
    (tmp_path / "tests" / "test_langcheck.py").write_text("x = 1\n", encoding="utf-8")   # ancienne version
    (tmp_path / "supcleaner" / "core" / "__pycache__").mkdir()
    (tmp_path / "supcleaner" / "core" / "__pycache__" / "fs.pyc").write_bytes(b"")          # ignoré
    assert stale.stale(tmp_path) == ["tests/test_langcheck.py"]


def test_no_manifest_means_nothing_to_compare(tmp_path):
    make_project(tmp_path)
    assert stale.stale(tmp_path) == []


def test_mutation_uses_a_complete_copy(tmp_path):
    copy = mutation.copy_project(tmp_path / "copie")
    for cfg in (ROOT / "tools").glob("cosmic-ray*.toml"):
        conf = tomllib.loads(cfg.read_text(encoding="utf-8"))["cosmic-ray"]
        assert (copy / conf["module-path"]).is_file()
        assert all((copy / w).is_file() for w in conf["test-command"].split() if w.startswith("tests/"))
    assert (copy / "pytest.ini").is_file() and not (copy / ".venv").exists() and not (copy / ".git").exists()


def test_mutation_reads_accents():
    code = "import sys; sys.stdout.write('échec : œuvre')"
    out = subprocess.run([sys.executable, "-c", code], env=mutation.utf8_env(), stdout=subprocess.PIPE).stdout
    assert out.decode("utf-8") == "échec : œuvre"


def test_author_key_is_never_a_leftover(tmp_path):
    make_project(tmp_path)
    stale.write_manifest(tmp_path)
    (tmp_path / "supcleaner" / "assets").mkdir()
    (tmp_path / "supcleaner" / "assets" / "release-keys.txt").write_text("clé", encoding="utf-8")
    assert stale.stale(tmp_path) == []
