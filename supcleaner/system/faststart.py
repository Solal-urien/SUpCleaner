"""Démarrage rapide de Windows : état et changement.

Avec lui, « Arrêter » ferme la session mais met le cœur de Windows (noyau et pilotes) en veille prolongée
dans hiberfil.sys, un fichier du disque. L'allumage est plus rapide, mais Windows ne repart pas de zéro :
seul « Redémarrer » le fait.
"""
from __future__ import annotations

from dataclasses import dataclass

from supcleaner.core import registry

POWER = r"SYSTEM\CurrentControlSet\Control\Session Manager\Power"
HIBERNATE = r"SYSTEM\CurrentControlSet\Control\Power"
POLICY = r"SOFTWARE\Policies\Microsoft\Windows\System"
NAME = "HiberbootEnabled"


@dataclass(frozen=True)
class FastStart:
    on: bool | None              # None : réglage illisible
    managed: bool = False        # imposé par une stratégie : SUpCleaner n'y touche pas
    hibernation: bool = True     # sans veille prolongée, le démarrage rapide ne fonctionne pas


def status() -> FastStart:
    reg = registry.REG
    power = reg.values("HKLM", HIBERNATE)
    hib = power.get("HibernateEnabled", power.get("HibernateEnabledDefault", 1)) != 0
    forced = reg.values("HKLM", POLICY).get(NAME)
    value = forced if forced is not None else reg.values("HKLM", POWER).get(NAME)
    on = None if value is None else bool(value) and hib
    return FastStart(on, forced is not None, hib)


def set_enabled(on: bool) -> FastStart:
    registry.REG.set_dword("HKLM", POWER, NAME, int(on))
    now = status()
    if now.on is not on:
        raise RuntimeError("Windows n'a pas gardé le changement (stratégie ou veille prolongée désactivée).")
    return now
