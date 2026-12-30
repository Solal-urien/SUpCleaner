"""Signature des versions : clé de l'auteur, contrôle par l'application, préparation d'une version."""
import base64
import hashlib
import sys
from pathlib import Path

import pytest

from conftest import SIGNING_KEY, Ed25519PrivateKey, public_raw, signed
from supcleaner.core import signature

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import release  # noqa: E402

SHA = hashlib.sha256(b"zip").hexdigest()


def test_signature_covers_the_file_and_the_version():
    keys = [public_raw(Ed25519PrivateKey.generate()), public_raw(SIGNING_KEY)]       # ancienne et nouvelle clé
    signature.verify("1.2.3", SHA, signed(b"zip"), keys)
    signature.verify("v1.2.3", SHA.upper(), signed(b"zip"), keys)
    for version, sha, accepted in (("1.2.4", SHA, keys), ("1.2.3", "0" * 64, keys), ("1.2.3", SHA, keys[:1]),
                                   ("1.2.3", SHA, [])):
        with pytest.raises(ValueError, match="non valable"):
            signature.verify(version, sha, signed(b"zip"), accepted)


@pytest.mark.parametrize("text", ["", "<html>", "é", "AAAA", signed(b"zip")[:-5]])
def test_unreadable_signature_is_refused(text):
    with pytest.raises(ValueError, match="illisible"):
        signature.verify("1.2.3", SHA, text, [public_raw(SIGNING_KEY)])


def test_self_check_uses_the_official_example():
    assert signature.works()


def test_key_file(tmp_path):
    f = tmp_path / "cles.txt"
    assert signature.public_keys(f) == []
    f.write_text("# commentaire\n\n" + release.public_text(SIGNING_KEY) + "\n", encoding="utf-8")
    assert signature.public_keys(f) == [public_raw(SIGNING_KEY)]
    f.write_text("abîmé\n", encoding="utf-8")
    with pytest.raises(ValueError):
        signature.public_keys(f)


def test_the_delivered_key_file_is_readable():
    assert all(len(k) == 32 for k in signature.public_keys())       # absent tant que la clé n'est pas créée


@pytest.fixture
def keyboard(monkeypatch):
    """Réponses tapées au clavier, dans l'ordre."""
    answers = []
    monkeypatch.setattr(release.getpass, "getpass", lambda *_: answers.pop(0))
    return answers


def test_key_creation_then_signature(tmp_path, monkeypatch, keyboard, capsys):
    private, public = tmp_path / "secret" / "cle.pem", tmp_path / "cles.txt"
    keyboard.extend(["court"])
    assert release.new_key(private, public) == 1 and not private.exists() and not public.exists()
    keyboard.extend(["une phrase assez longue", "une autre phrase longue"])
    assert release.new_key(private, public) == 1 and not private.exists()
    keyboard.extend(["une phrase assez longue"] * 2)
    assert release.new_key(private, public) == 0
    assert b"ENCRYPTED" in private.read_bytes() and "PRIVATE" not in public.read_text(encoding="utf-8")
    assert release.new_key(private, public) == 1                      # jamais remplacée
    assert "phrase" not in capsys.readouterr().out

    real = signature.public_keys
    monkeypatch.setattr(signature, "public_keys", lambda: real(public))
    keyboard.extend(["mauvais mot de passe"])
    with pytest.raises(ValueError, match="mot de passe"):
        release.load_key(private)
    keyboard.extend(["une phrase assez longue"] * 2)
    archive = tmp_path / "SUpCleaner-1.2.3-windows.zip"
    archive.write_bytes(b"zip")
    sig = release.sign(archive, "1.2.3", release.load_key(private))
    assert sig.name == archive.name + ".sig" and len(base64.b64decode(sig.read_text(encoding="ascii"))) == 64
    signature.verify("1.2.3", SHA, sig.read_text(encoding="ascii"))
    monkeypatch.setattr(signature, "public_keys", list)
    with pytest.raises(ValueError, match="ne correspond pas"):
        release.load_key(private)


def test_nothing_is_built_without_a_key_or_with_unsaved_changes(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(release.build_exe, "main", lambda: pytest.fail("création lancée trop tôt"))
    monkeypatch.setattr(release, "uncommitted", lambda: " M supcleaner/x.py")
    assert release.main([]) == 1 and "commit" in capsys.readouterr().out
    monkeypatch.setattr(release, "uncommitted", lambda: "")
    monkeypatch.setattr(release, "check_tag", lambda _version: None)
    monkeypatch.setattr(release, "load_key", lambda: pytest.fail("mot de passe demandé trop tôt"))
    monkeypatch.setattr(release.build_exe, "still_open", lambda: "l'exécutable précédent est encore ouvert")
    assert release.main([]) == 1 and "encore ouvert" in capsys.readouterr().out
    monkeypatch.setattr(release.build_exe, "still_open", lambda: "")
    monkeypatch.setattr(release, "load_key", lambda: (_ for _ in ()).throw(ValueError("aucune clé privée")))
    assert release.main([]) == 1 and "aucune clé privée" in capsys.readouterr().out
