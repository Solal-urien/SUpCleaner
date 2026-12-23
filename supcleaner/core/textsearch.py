"""Recherche tolérante : sans tenir compte des majuscules ni des accents, tous les mots requis."""
from __future__ import annotations

import unicodedata


def fold(s: str) -> str:
    """« Éléments » -> « elements » : décompose les lettres accentuées puis retire les accents."""
    return "".join(c for c in unicodedata.normalize("NFKD", s.casefold()) if not unicodedata.combining(c))


def matches(query: str, *texts: str) -> bool:
    words = fold(query).split()
    hay = fold(" ".join(t for t in texts if t))
    return all(w in hay for w in words)
