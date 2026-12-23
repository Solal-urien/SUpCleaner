"""Outils de vérification du code."""
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import mutation  # noqa: E402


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
