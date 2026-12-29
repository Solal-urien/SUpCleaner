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


def test_difference_in_the_middle_of_a_big_file_is_seen(tmp_path):
    """Début et fin identiques : seule la lecture complète voit que ce ne sont pas des copies."""
    edge = b"e" * dup.PARTIAL
    tree(tmp_path / "d" / "A", {"video.bin": edge + b"1" * 100 + edge})
    tree(tmp_path / "d" / "B", {"video.bin": edge + b"2" * 100 + edge})
    assert dup.find_folders([str(tmp_path / "d")])[0] == []


def test_one_byte_files_are_compared(tmp_path):
    tree(tmp_path / "d" / "A", {"meme": b"m" * 300, "choix": b"1"})
    tree(tmp_path / "d" / "B", {"meme": b"m" * 300, "choix": b"2"})
    assert dup.find_folders([str(tmp_path / "d")])[0] == []


@pytest.mark.parametrize("cause", ["illisible", "en ligne", "fichier illisible"])
def test_anything_not_compared_excludes_all_parents(tmp_path, monkeypatch, cause):
    """Une partie non lue, même profonde, peut différer : aucun des dossiers qui la contiennent n'est proposé."""
    for n in ("A", "B"):
        tree(tmp_path / "d" / n, {"f": b"f" * 400, "1": {"2": {"special": b"s" * 77}}, "zz": {"ok": b"k" * 90}})
    if cause == "illisible":
        real = dup.os.scandir

        def scandir(path):
            if Path(path).name == "2":
                raise PermissionError(path)
            return real(path)
        monkeypatch.setattr(dup.os, "scandir", scandir)
    elif cause == "en ligne":
        monkeypatch.setattr(dup.fsinfo, "is_cloud_only", lambda st: st.st_size == 77)
    else:
        real_link = dup.fsinfo.is_link

        def is_link(e):
            if e.name == "special":
                raise OSError("illisible")
            return real_link(e)
        monkeypatch.setattr(dup.fsinfo, "is_link", is_link)
    groups, stats = dup.find_folders([str(tmp_path / "d")])
    assert [names(g) for g in groups] == [["zz", "zz"]]          # le reste de l'analyse continue
    assert (stats.errors, stats.skipped_cloud) == ((0, 2) if cause == "en ligne" else (2, 0))


def test_biggest_folders_come_first(tmp_path):
    for n, size in (("petit", 100), ("gros", 900), ("moyen", 500)):
        for copy in ("", " - Copie"):
            tree(tmp_path / "d" / (n + copy), {"f": n[:1].encode() * size})
    assert [g.size for g in dup.find_folders([str(tmp_path / "d")])[0]] == [900, 500, 100]


@pytest.mark.parametrize("changed, message", [("garde", "a disparu ou changé"), ("choisi", "modifié")])
@pytest.mark.parametrize("bigger", [True, False])
def test_folder_changed_since_the_scan_is_never_deleted(tmp_path, changed, message, bigger):
    for n in ("garde", "choisi"):
        tree(tmp_path / "d" / n, PHOTOS)
    for n in ("x1", "x2"):
        tree(tmp_path / "d" / n, {"f": b"x" * 50})
    groups, _ = dup.find_folders([str(tmp_path / "d")])
    (tmp_path / "d" / changed / "a.jpg").write_bytes(b"A" * (3001 if bigger else 2999))
    n, freed, errors = dup.delete_folders(groups, {str(tmp_path / "d" / "choisi"), str(tmp_path / "d" / "x2")})
    assert len(errors) == 1 and message in errors[0]
    assert (tmp_path / "d" / "choisi").exists() and (n, freed) == (1, 50)        # le groupe suivant est traité


def test_difference_hidden_in_a_subfolder_is_seen(tmp_path):
    """Même taille et même nom, tout au fond : seul le contenu des sous-dossiers les distingue."""
    for n, data in (("A", b"1"), ("B", b"2")):
        tree(tmp_path / "d" / n, {"f": b"f" * 400, "x": {"y": {"special": data * 80}}})
    assert dup.find_folders([str(tmp_path / "d")])[0] == []


def test_subfolder_already_scanned_from_another_root_counts_as_not_compared(tmp_path):
    tree(tmp_path / "d" / "A", {"f": b"f" * 400, "unique": {"photo": b"p" * 90}})
    tree(tmp_path / "d" / "B", {"f": b"f" * 400})
    assert dup.find_folders([str(tmp_path / "d" / "A" / "unique"), str(tmp_path / "d")])[0] == []


def test_failed_deletion_is_reported_and_the_rest_continues(tmp_path, monkeypatch):
    for n in ("a", "b", "c"):
        tree(tmp_path / "d" / n, {"f": b"f" * 40})
    real = dup.fs.send_to_recycle_bin

    def refuse_b(path):
        if path.name == "b":
            raise PermissionError("ouvert")
        real(path)
    monkeypatch.setattr(dup.fs, "send_to_recycle_bin", refuse_b)
    groups, _ = dup.find_folders([str(tmp_path / "d")])
    n, freed, errors = dup.delete_folders(groups, {str(tmp_path / "d" / x) for x in "bc"})
    assert (n, freed, len(errors)) == (1, 40, 1) and "ouvert" in errors[0]
    tree(tmp_path / "e", {x: b"z" * 30 for x in "abc"})
    groups, _ = dup.find([str(tmp_path / "e")])
    n, freed, errors = dup.delete(groups, {str(tmp_path / "e" / x) for x in "bc"})
    assert (n, freed, len(errors)) == (1, 30, 1) and "ouvert" in errors[0]
