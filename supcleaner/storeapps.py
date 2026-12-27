"""Avis sur les applications du Store souvent préinstallées : sans risque, au choix ou à garder.

« Sans risque » veut dire que Windows fonctionne pareil sans elle, pas qu'elle est inutile. Le catalogue
vient de Win11Debloat (licence MIT) ; les applications qui peuvent contenir des données personnelles
(notes, listes, enregistrements) y sont passées « au choix ».
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

LABEL = {"safe": "Sans risque", "choice": "Au choix", "keep": "À garder"}
RANK = {"safe": 0, "choice": 1, "keep": 2, "": 3}


@dataclass(frozen=True)
class Advice:
    level: str = ""              # clé de LABEL, vide : application inconnue du catalogue
    about: str = ""

    @property
    def label(self) -> str:
        return LABEL.get(self.level, "")


@lru_cache(maxsize=1)
def catalog() -> dict[str, Advice]:
    path = Path(__file__).parent / "assets" / "storeapps.json"
    apps = json.loads(path.read_text(encoding="utf-8"))["apps"]
    return {name.lower(): Advice(level, about) for name, (level, about) in apps.items()}


def advice(package: str) -> Advice:
    """package : nom complet donné par Windows, « Éditeur.Nom_version_architecture__identifiant »."""
    name = package.split("_")[0].lower()
    known = catalog()
    if name in known:
        return known[name]
    # Certaines fiches ne donnent que l'éditeur ou que le nom, sans le préfixe variable
    parts = name.split(".")
    for part in (parts[-1], parts[0]):
        if len(parts) > 1 and part in known:
            return known[part]
    return Advice()
