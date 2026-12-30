"""Services Windows proposés à la désactivation : seulement ceux dont un PC personnel peut se passer.

La liste est volontairement courte : recherche, impression, Bluetooth, sécurité ou mises à jour n'y figurent pas.
Désactiver passe par set_service_mode, qui mémorise l'ancien réglage : « Restaurer » le remet.
"""
from __future__ import annotations

from dataclasses import dataclass

from supcleaner.startup import StartupItem, _service_items, set_service_mode


@dataclass(frozen=True)
class Advice:
    service: str
    name: str
    about: str                   # à quoi il sert
    lost: str                    # ce qui ne marche plus une fois désactivé
    optional: bool = False       # encore utile sur certains PC : proposé, mais pas coché d'office


ADVICE = (
    Advice("Fax", "Télécopie", "Envoie et reçoit des fax", "Le fax"),
    Advice("RetailDemo", "Mode démonstration", "Anime les PC exposés en magasin", "Rien sur un PC personnel"),
    Advice("MapsBroker", "Cartes téléchargées", "Donne aux applications l'accès aux cartes hors ligne",
           "Les cartes hors ligne"),
    Advice("WalletService", "Portefeuille", "Sert aux applications de portefeuille Windows", "Le portefeuille Windows"),
    Advice("WMPNetworkSvc", "Partage du Lecteur Windows Media", "Partage vos médias avec les appareils du réseau",
           "Ce partage vers une TV ou une enceinte"),
    Advice("AJRouter", "Routeur AllJoyn", "Relie certains objets connectés (norme AllJoyn)",
           "Le lien avec certains de ces objets"),
    Advice("XblAuthManager", "Xbox : connexion", "Connecte votre compte Xbox",
           "La connexion à Xbox et certains jeux", True),
    Advice("XblGameSave", "Xbox : sauvegardes", "Synchronise les parties avec Xbox",
           "Les sauvegardes de jeux Xbox en ligne", True),
    Advice("XboxNetApiSvc", "Xbox : réseau", "Aide les jeux à utiliser le réseau Xbox", "Le multijoueur Xbox", True),
    Advice("XboxGipSvc", "Xbox : accessoires", "Gère les accessoires Xbox branchés",
           "Peut-être vos manettes et casques Xbox", True),
    Advice("DiagTrack", "Télémétrie", "Envoie à Microsoft les données de diagnostic",
           "Peut-être les préversions de Windows (Insider)", True),
    Advice("dmwappushservice", "Gestion par une entreprise", "Reçoit des ordres de gestion à distance (WAP Push)",
           "Peut-être la gestion à distance (Intune)", True),
)


def collect() -> list[tuple[Advice, StartupItem]]:
    """Services de la liste présents sur ce PC, avec leur réglage actuel."""
    found = {i.service.lower(): i for i in _service_items(include_windows=True)}
    return [(a, found[a.service.lower()]) for a in ADVICE if a.service.lower() in found]


def disable(chosen: list[tuple[Advice, StartupItem]]) -> list[str]:
    """Désactive chaque service ; un échec n'arrête pas les autres. Renvoie les erreurs."""
    errors = []
    for a, item in chosen:
        try:
            set_service_mode(item, "Disabled")
        except Exception as e:
            errors.append(f"{a.name} ({a.service}) : {e}")
    return errors
