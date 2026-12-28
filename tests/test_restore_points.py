"""Points de restauration."""
import pytest

from supcleaner.system import restore

ROWS = [{"SequenceNumber": 12, "Description": "Windows Update", "RestorePointType": 0,
         "Created": "2026-12-01T10:00:00.0000000+01:00"},
        {"SequenceNumber": 14, "Description": "SUpCleaner", "RestorePointType": 12,
         "Created": "2026-12-12T21:00:00.0000000+01:00"},
        {"SequenceNumber": 13, "Description": "Pilote", "RestorePointType": 10, "Created": "n/a"}]


def test_points_sorted_and_typed():
    pts = restore.parse_points(ROWS)
    assert [p.seq for p in pts] == [12, 13, 14]
    assert pts[1].kind == "Installation de pilote" and pts[1].created is None
    assert pts[2].kind == "Modification des paramètres" and pts[2].created.day == 12


def test_newest_point_is_never_deleted():
    pts = restore.parse_points(ROWS)
    removed = []
    done = restore.delete([12, 14, 99], pts, remover=removed.append)
    assert done == removed == [12]          # 14 = le plus récent, 99 = inconnu


def test_delete_with_no_points_is_noop():
    assert restore.delete([1], [], remover=lambda s: pytest.fail("ne doit rien supprimer")) == []


def test_protection_status_reads_volume_list():
    vol = r"\\?\Volume{1234}\:(C%3A)"
    assert restore.parse_status({"Volumes": [vol], "System": "C:"}) == (True, "C")
    assert restore.parse_status({"Volumes": [r"\\?\Volume{9}\:(D%3A)"], "System": "C:"}) == (False, "C")
    assert restore.parse_status({}) == (False, "C")


def test_create_script_always_restores_frequency():
    s = restore.create_script("Avant l'essai")
    assert "Set-ItemProperty $k -Name $n -Value 0" in s
    assert s.index("try {") < s.index("Checkpoint-Computer") < s.index("finally {")
    assert "Remove-ItemProperty" in s and "-Value $old" in s       # état d'avant remis, même en cas d'erreur
    assert "'Avant l''essai'" in s                                  # apostrophe protégée


def test_enable_rejects_bad_letter():
    with pytest.raises(ValueError):
        restore.enable("C:; Remove-Item")
