"""Recherche de texte sans tenir compte des accents ni des majuscules."""


def test_search_ignores_case_and_accents():
    from supcleaner.core.textsearch import matches
    assert matches("journaux evenements", "Journaux d'événements", "Windows")
    assert matches("CHROME cache", "Google Chrome › Cache Internet")
    assert not matches("chrome historique", "Google Chrome › Cache Internet")
    assert matches("   ", "n'importe quoi")
