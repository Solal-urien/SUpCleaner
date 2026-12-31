"""Paramètres utilisateur, stockés en JSON dans le dossier de données."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from supcleaner.core import fs
from supcleaner.core.paths import data_dir

# Sites conservés d'office jusqu'à la version 1.5.6, sans que l'utilisateur les ait choisis. Une liste modifiée est
# enregistrée triée : la retrouver dans cet ordre prouve que personne n'y a touché.
OLD_DEFAULT_COOKIES = ["google.com", "youtube.com", "microsoft.com", "live.com", "github.com"]


@dataclass
class Settings:
    secure_passes: int = 0           # (20) 0 = suppression normale, 1/3/7 passes
    temp_min_age_hours: int = 24     # fichiers temp récents ignorés (souvent en cours d'usage)
    cookie_whitelist: list[str] = field(default_factory=list)  # sites où rester connecté
    disabled_rules: list[str] = field(default_factory=list)  # règles décochées par l'utilisateur
    enabled_rules: list[str] = field(default_factory=list)   # règles « non défaut » cochées
    theme: str = "dark"
    winapp2_enabled: bool = True     # règles communautaires (si le fichier est téléchargé)
    winapp2_auto: bool = True        # les télécharger et les mettre à jour (une fois par semaine au plus)
    check_new_version: bool = True   # annonce des nouvelles versions (une question par jour à GitHub)
    window: str = ""                 # taille et position de la fenêtre (vide : plein écran)
    welcomed: bool = False           # avertissement du premier lancement déjà lu

    # --- persistance -------------------------------------------------------
    @staticmethod
    def path() -> Path:
        return data_dir() / "settings.json"

    @classmethod
    def load(cls) -> "Settings":
        p = cls.path()
        if not p.exists():
            return cls()
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls()
        if not isinstance(raw, dict):
            return cls()
        known = {k: v for k, v in raw.items() if k in cls.__dataclass_fields__}
        if known.get("cookie_whitelist") == OLD_DEFAULT_COOKIES:
            known["cookie_whitelist"] = []
        return cls(**known)

    def save(self) -> None:
        fs.write_json(self.path(), asdict(self), indent=2)

    def is_rule_checked(self, rule_id: str, default: bool) -> bool:
        if rule_id in self.disabled_rules:
            return False
        if rule_id in self.enabled_rules:
            return True
        return default

    def set_rule_checked(self, rule_id: str, checked: bool, default: bool) -> None:
        for lst in (self.disabled_rules, self.enabled_rules):
            if rule_id in lst:
                lst.remove(rule_id)
        if checked and not default:
            self.enabled_rules.append(rule_id)
        elif not checked and default:
            self.disabled_rules.append(rule_id)
