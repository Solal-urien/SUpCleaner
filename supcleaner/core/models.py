"""Structures de données partagées par tous les modules."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ScanEntry:
    """Résultat d'analyse pour une règle (ex. « Cache de Chrome »)."""

    rule_id: str
    name: str
    section: str
    files: list[Path] = field(default_factory=list)
    sizes: list[int] = field(default_factory=list)  # taille de chaque fichier de `files`
    bytes: int = 0
    # Pour les éléments qui ne sont pas des fichiers (lignes SQLite, corbeille...)
    items: int = 0
    note: str = ""
    skipped_reason: str = ""  # ex. « Chrome est ouvert »
    overlap_files: int = 0     # fichiers comptés dans une autre règle
    overlap_bytes: int = 0
    shared: list[tuple[str, Path, int]] = field(default_factory=list)   # fichiers visés aussi par d'autres règles
    own: int = 0               # nombre de fichiers propres à la règle, au début de `files`

    @property
    def count(self) -> int:
        return len(self.files) + self.items

    def add(self, path: Path, size: int) -> None:
        self.files.append(path)
        self.sizes.append(size)
        self.bytes += size


@dataclass
class CleanReport:
    """Bilan d'un nettoyage (réel ou simulé)."""

    simulated: bool
    bytes_freed: int = 0
    files_deleted: int = 0
    items_deleted: int = 0
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)       # ce qui reste à la fin, et pourquoi
    per_rule: dict[str, int] = field(default_factory=dict)  # rule name -> bytes
    per_rule_time: dict[str, float] = field(default_factory=dict)  # rule name -> secondes
    duration_s: float = 0.0


def human_size(n: float) -> str:
    for unit in ("o", "Ko", "Mo", "Go", "To"):
        if abs(n) < 1024 or unit == "To":
            return f"{n:.0f} {unit}" if unit == "o" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} To"
