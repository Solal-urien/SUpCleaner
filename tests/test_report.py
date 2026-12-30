"""Rapports exportés : contenu utile et anonyme."""
import json
import os
import time
from pathlib import Path
from types import SimpleNamespace

from supcleaner.core import report
from supcleaner.core.config import Settings
from supcleaner.core.models import CleanReport, ScanEntry


def test_report_gives_the_state_of_security_checks_only():
    from supcleaner import health
    from supcleaner.core.diagnostic import _diag_health
    health.save_last([health.Check("Sécurité", "Démarrage sécurisé", "warn", "désactivé"),
                      health.Check("Sécurité", "Antivirus", "ok", "NomDuProduit : actif, à jour"),
                      health.Check("Stockage", "Espace libre", "warn", "C: 12 Go libres")])
    text = "\n".join(_diag_health(health.load_last()))
    assert "Démarrage sécurisé (désactivé)" in text
    assert "12 Go" not in text and "NomDuProduit" not in text
    assert "NomDuProduit" not in json.dumps(health.load_last(), ensure_ascii=False)


def test_report_extension_labels():
    from supcleaner.core.report import _ext
    assert _ext(Path("a.automaticDestinations-ms")) == ".automaticdestinations-ms"
    assert _ext(Path("f_000123")) == "(sans extension)"
    assert _ext(Path("x.mon fichier secret")) == "(autre)"


def test_report_never_contains_a_path_or_a_name(tmp_path):
    secret = tmp_path / "Jean Dupont" / "impots 2025.pdf"
    secret.parent.mkdir()
    secret.write_bytes(b"x" * 5000)
    old = time.time() - 40 * 86400
    os.utime(secret, (old, old))
    full = ScanEntry("r1", "Règle r1", "Windows")
    full.add(secret, 5000)
    skipped = ScanEntry("r2", "Règle r2", "Windows", skipped_reason=f"Verrouillé : {secret}")
    rules = {k: SimpleNamespace(section="Windows", label=f"Règle {k}", origin="intégrée", default=k == "r1") for k in ("r1", "r2")}
    done = CleanReport(simulated=False, files_deleted=1, bytes_freed=5000,
                       errors=[f"{secret} : utilisé par un autre programme", f"échec : {secret}"])
    done.per_rule["Règle r1"] = 5000
    settings = Settings(cookie_whitelist=["banque-secrete.example"])
    text = report.build([full, skipped], rules, settings, done)
    for private in ("Jean", "Dupont", "impots", str(tmp_path), "banque-secrete"):
        assert private not in text
    assert "30 j à 1 an : 1" in text and "4 à 100 Ko : 1" in text and ".pdf : 1" in text
    assert "(motif masqué)" in text and "utilisé par un autre programme" in text
    assert "| Règle r1 | intégrée | oui |" in text and "| Règle r2 | intégrée |  |" in text
    assert "liste blanche de cookies : 1" in text and "Fichiers ignorés : 2" in text
