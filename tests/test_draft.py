"""Dépôt d'une version sur GitHub : brouillon seulement, et rien de perdu si gh manque ou échoue."""
import subprocess
import sys
from pathlib import Path

import pytest

from supcleaner import __version__

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import draft  # noqa: E402
import release  # noqa: E402

LOG = "# Versions\n\n## 1.2.10\n\n- autre\n\n## 1.2.1\n\n- un texte\n  sur deux lignes\n- deux\n\n## 1.2.0\n\n- vieux\n"


def test_notes_come_from_the_right_version():
    assert draft.notes(LOG, "1.2.1") == "- un texte sur deux lignes\n- deux\n"
    assert draft.notes(LOG, "1.2.0") == "- vieux\n"
    for text in ("", LOG.replace("## 1.2.1\n", "## 1.2.1 (en préparation)\n"), "## 1.2.1\n\n## 1.2.0\n- x\n"):
        with pytest.raises(ValueError, match="CHANGELOG"):
            draft.notes(text, "1.2.1")


def test_this_version_has_notes():
    root = Path(__file__).resolve().parents[1]
    assert draft.notes((root / "CHANGELOG.md").read_text(encoding="utf-8"), __version__).startswith("- ")


def fake_gh(monkeypatch, codes):
    """codes : code de retour de chaque commande (« auth status », « release view », « release create »)."""
    calls = []

    def run(args, **kw):
        calls.append((args[1:], kw.get("input")))
        return subprocess.CompletedProcess(args, codes[" ".join(args[1:3])], "https://exemple/brouillon\n", "refusé")
    monkeypatch.setattr(draft, "find_gh", lambda: "gh")
    monkeypatch.setattr(draft.subprocess, "run", run)
    return calls


def test_only_a_draft_is_created(monkeypatch):
    calls = fake_gh(monkeypatch, {"auth status": 0, "release view": 1, "release create": 0})
    files = [Path("a.zip"), Path("a.zip.sha256"), Path("a.zip.sig")]
    assert draft.create("x/y", "1.2.1", files, "é") == "https://exemple/brouillon"
    args, text = calls[-1]
    assert args[2:6] == ["v1.2.1", "a.zip", "a.zip.sha256", "a.zip.sig"] and text == "é"
    assert {"--draft", "--verify-tag"} <= set(args)
    assert not any("token" in a for call, _ in calls for a in call)


@pytest.mark.parametrize("codes, message", [
    ({"auth status": 1}, "connecté"),
    ({"auth status": 0, "release view": 0}, "existe déjà"),
    ({"auth status": 0, "release view": 1, "release create": 1}, "refusé")])
def test_failures_are_explained(monkeypatch, codes, message):
    fake_gh(monkeypatch, codes)
    with pytest.raises(ValueError, match=message):
        draft.create("x/y", "1.2.1", [], "")


def test_gh_is_optional(monkeypatch, tmp_path):
    monkeypatch.setenv("ProgramFiles", str(tmp_path))
    monkeypatch.setattr(draft.shutil, "which", lambda _name: None)
    with pytest.raises(ValueError, match="pas installé"):
        draft.create("x/y", "1.2.1", [], "")
    exe = tmp_path / "GitHub CLI" / "gh.exe"
    exe.parent.mkdir()
    exe.touch()
    assert draft.find_gh() == str(exe)


@pytest.mark.parametrize("works", [True, False])
def test_release_ends_with_the_draft_or_the_manual_steps(monkeypatch, capsys, works):
    def create(_repo, _version, files, text):
        assert len(files) == 3 and text
        if not works:
            raise ValueError("gh n'est pas installé")
        return "https://exemple/brouillon"
    for name, value in (("uncommitted", lambda: ""), ("check_tag", lambda _v: None), ("load_key", lambda: None),
                        ("sign", lambda archive, _v, _k: Path(f"{archive}.sig"))):
        monkeypatch.setattr(release, name, value)
    monkeypatch.setattr(release.build_exe, "main", lambda: 0)
    monkeypatch.setattr(release.build_exe, "still_open", lambda: "")
    monkeypatch.setattr(draft, "create", create)
    assert release.main([]) == 0
    out = capsys.readouterr().out
    assert ("https://exemple/brouillon" in out) is works
    assert ("windows.zip.sig" in out and "releases/new?tag=" in out) is not works


def test_tag_must_be_on_this_code(monkeypatch, tmp_path):
    def git(*args):
        subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@example.org", "-c", "commit.gpgsign=false",
                        "-c", "tag.gpgsign=false", *args], cwd=tmp_path, check=True, capture_output=True)
    monkeypatch.setattr(release, "ROOT", tmp_path)
    git("init")
    git("commit", "--allow-empty", "-m", "un")
    with pytest.raises(ValueError, match="n'existe pas"):
        release.check_tag("1.2.1")
    git("tag", "v1.2.1")
    release.check_tag("1.2.1")
    git("commit", "--allow-empty", "-m", "deux")
    with pytest.raises(ValueError, match="autre commit"):
        release.check_tag("1.2.1")
