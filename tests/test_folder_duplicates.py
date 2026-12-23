"""Dossiers entiers en double."""
from pathlib import Path

import pytest

from conftest import make_dir_link
from supcleaner import duplicates as dup


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    (tmp_path / "local").mkdir()


def tree(root: Path, spec: dict) -> None:
    """spec : {nom: bytes | dict}"""
    root.mkdir(parents=True, exist_ok=True)
    for name, v in spec.items():
        if isinstance(v, dict):
            tree(root / name, v)
        else:
            (root / name).write_bytes(v)


PHOTOS = {"a.jpg": b"A" * 3000, "b.jpg": b"B" * 2000, "2024": {"c.jpg": b"C" * 1000, "vide.txt": b""}}


def names(g):
    return sorted(Path(f.path).name for f in g.files)


def test_copied_folder_found_once_at_top_level(tmp_path):
    tree(tmp_path / "docs" / "Photos", PHOTOS)
    tree(tmp_path / "docs" / "Photos - Copie", PHOTOS)
    groups, _ = dup.find_folders([str(tmp_path / "docs")])
    assert len(groups) == 1                               # pas le sous-dossier « 2024 » en plus
    g = groups[0]
    assert names(g) == ["Photos", "Photos - Copie"] and g.size == 6000 and g.nfiles == 4
    assert g.wasted == 6000


def test_same_structure_different_content(tmp_path):
    tree(tmp_path / "d" / "X", PHOTOS)
    other = dict(PHOTOS); other["a.jpg"] = b"Z" * 3000     # même taille, autre contenu
    tree(tmp_path / "d" / "Y", other)
    groups, _ = dup.find_folders([str(tmp_path / "d")])
    assert [names(g) for g in groups] == [["2024", "2024"]]  # seul le sous-dossier identique


def test_different_inner_names_are_not_duplicates(tmp_path):
    tree(tmp_path / "d" / "X", {"a.txt": b"1" * 500})
    tree(tmp_path / "d" / "Y", {"b.txt": b"1" * 500})
    assert dup.find_folders([str(tmp_path / "d")])[0] == []


def test_folder_with_git_is_never_proposed(tmp_path):
    proj = {"main.py": b"print(1)" * 100, ".git": {"HEAD": b"ref: main"}}
    tree(tmp_path / "d" / "projet", proj)
    proj2 = dict(proj); proj2[".git"] = {"HEAD": b"ref: autre"}   # historique différent
    tree(tmp_path / "d" / "projet - copie", proj2)
    assert dup.find_folders([str(tmp_path / "d")])[0] == []       # .git ignoré => non comparé
    assert dup.find_folders([str(tmp_path / "d")], skip_dev=False)[0] == []  # comparé : différent


def test_folder_with_link_is_never_proposed(tmp_path):
    tree(tmp_path / "ailleurs", {"x": b"x" * 100})
    for n in ("A", "B"):
        tree(tmp_path / "d" / n, {"f": b"f" * 400})
        make_dir_link(tmp_path / "ailleurs", tmp_path / "d" / n / "lien")
    assert dup.find_folders([str(tmp_path / "d")])[0] == []


def test_empty_and_tiny_folders_ignored(tmp_path):
    tree(tmp_path / "d" / "A", {"vide": b""}); tree(tmp_path / "d" / "B", {"vide": b""})
    (tmp_path / "d" / "C").mkdir(); (tmp_path / "d" / "D").mkdir()
    assert dup.find_folders([str(tmp_path / "d")])[0] == []
    tree(tmp_path / "e" / "A", {"f": b"1" * 50}); tree(tmp_path / "e" / "B", {"f": b"1" * 50})
    assert dup.find_folders([str(tmp_path / "e")], min_size=51)[0] == []
    assert len(dup.find_folders([str(tmp_path / "e")], min_size=50)[0]) == 1


def test_parent_with_single_child_reported_once(tmp_path):
    tree(tmp_path / "d" / "A", {"inner": {"f": b"q" * 700}})
    tree(tmp_path / "d" / "B", {"inner": {"f": b"q" * 700}})
    groups, _ = dup.find_folders([str(tmp_path / "d")])
    assert [names(g) for g in groups] == [["A", "B"]]


def test_delete_folders_keeps_one_and_rechecks(tmp_path):
    for n in ("P1", "P2", "P3"):
        tree(tmp_path / "d" / n, PHOTOS)
    groups, _ = dup.find_folders([str(tmp_path / "d")])
    paths = {n: str(tmp_path / "d" / n) for n in ("P1", "P2", "P3")}
    with pytest.raises(ValueError):
        dup.delete_folders(groups, set(paths.values()))
    (tmp_path / "d" / "P3" / "ajout.txt").write_bytes(b"nouveau")      # modifié après l'analyse
    n, freed, errors = dup.delete_folders(groups, {paths["P2"], paths["P3"]})
    assert n == 1 and freed == 6000 and "modifié" in errors[0]
    assert (tmp_path / "d" / "P1").exists() and not (tmp_path / "d" / "P2").exists()
    assert (tmp_path / "d" / "P3").exists()
