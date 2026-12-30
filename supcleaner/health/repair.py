"""« Réparer Windows » : DISM puis SFC, l'ordre recommandé par Microsoft.

DISM /RestoreHealth répare d'abord le magasin des composants (la copie de référence de
Windows) en téléchargeant les bons fichiers depuis Windows Update ; SFC /scannow compare
ensuite chaque fichier système protégé à cette référence et remplace ceux qui sont abîmés.
Lancé dans l'autre ordre, SFC risquerait de « réparer » avec une référence elle-même abîmée.
"""
from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass
from typing import Callable

from supcleaner.core import stream
from supcleaner.core.sysbin import SHUTDOWN, SYS32
from supcleaner.core.textsearch import fold

DISM = os.path.join(SYS32, "Dism.exe")
SFC = os.path.join(SYS32, "sfc.exe")

STEPS = [
    ("Réparation de l'image Windows (DISM)", [DISM, "/Online", "/Cleanup-Image", "/RestoreHealth"], stream.OEM),
    # SFC écrit en UTF-16 quand sa sortie est redirigée : détection automatique
    ("Vérification des fichiers système (SFC)", [SFC, "/scannow"], stream.AUTO_UTF16),
]

PERCENT = re.compile(r"(\d{1,3}(?:[.,]\d+)?)\s*%")

DISM_ERRORS = {
    0x800F081F: "fichiers de référence introuvables : Windows Update n'a pas pu les fournir",
    0x800F0906: "téléchargement impossible : vérifiez la connexion Internet et Windows Update",
    0x800F0907: "téléchargement bloqué par une stratégie de groupe",
    0x800F0950: "fichiers de référence introuvables",
    0x800F0915: "contenu de réparation introuvable : Windows Update ne fournit pas les fichiers de cette "
                "version exacte (problème connu après certaines mises à jour cumulatives de 24H2 et 25H2)",
    0x800705B4: "délai dépassé",
    0x80070005: "accès refusé : SUpCleaner doit être lancé en administrateur",
    740: "élévation requise : SUpCleaner doit être lancé en administrateur",
    87: "paramètre refusé par cette version de DISM",
}


@dataclass
class StepResult:
    title: str
    code: int
    summary: str
    ok: bool


# Codes où DISM n'a simplement pas trouvé de fichiers de référence : la réparation officielle qui
# reste est « Résoudre les problèmes à l'aide de Windows Update » (réinstallation sur place).
NO_SOURCE = {0x800F081F, 0x800F0915, 0x800F0950, 0x800F0906}


def needs_reinstall(results: list["StepResult"]) -> bool:
    return bool(results) and not results[0].ok and results[0].code & 0xFFFFFFFF in NO_SOURCE


class LineBuffer:
    """Recompose les lignes coupées entre deux morceaux de sortie (« Verifica » + « tion 45 % »)."""

    def __init__(self) -> None:
        self.pending = ""

    def feed(self, text: str) -> list[str]:
        parts = re.split(r"[\r\n]", self.pending + text)
        self.pending = parts.pop()
        return parts

    def flush(self) -> list[str]:
        rest, self.pending = self.pending, ""
        return [rest] if rest else []


def last_percent(text: str) -> float | None:
    """Dernier pourcentage affiché (DISM : « [=== 45.3% ===] », SFC : « Vérification 45 % terminée »)."""
    found = PERCENT.findall(text)
    if not found:
        return None
    v = float(found[-1].replace(",", "."))
    return v if 0 <= v <= 100 else None


def dism_summary(code: int) -> tuple[bool, str]:
    if code == 0:
        return True, "image Windows saine ou réparée"
    hr = code & 0xFFFFFFFF
    why = DISM_ERRORS.get(hr) or DISM_ERRORS.get(code)
    return False, f"échec (code 0x{hr:08X})" + (f" : {why}" if why else "")


def sfc_summary(text: str) -> tuple[bool, str]:
    """Conclusion de SFC, lue dans sa sortie (français ou anglais, accents ignorés)."""
    t = fold(text).replace("\u2019", "'")
    if "aucune violation" in t or "did not find any integrity violations" in t:
        return True, "aucun fichier système abîmé"
    if "pas pu effectuer" in t or "could not perform" in t or "n'a pas pu demarrer" in t \
            or "could not start" in t:
        return False, "SFC n'a pas pu s'exécuter (redémarrez puis relancez la réparation)"
    if any(k in t for k in ("pas pu en reparer", "pas pu reparer", "pas reussi a", "impossible de reparer",
                            "unable to fix")):
        return False, "fichiers abîmés trouvés, certains non réparés (détails dans C:\\Windows\\Logs\\CBS\\CBS.log)"
    if "repar" in t and ("corromp" in t or "endommag" in t) or "successfully repaired" in t:
        return True, "fichiers abîmés trouvés et réparés ; redémarrez pour terminer"
    if "en attente" in t or "repair pending" in t:
        return False, "une réparation attend un redémarrage : redémarrez puis relancez"
    return False, "résultat non reconnu : voir le journal"


def run(on_progress: Callable[[int, float | None, str], None], cancel: threading.Event | None = None,
        runner: Callable = stream.run_stream) -> list[StepResult]:
    """Exécute les étapes ; on_progress(étape, pourcentage ou None, texte reçu).

    Arrêter une réparation en plein milieu peut laisser Windows dans un état intermédiaire :
    l'annulation ne prend effet qu'entre deux étapes.
    """
    results: list[StepResult] = []
    for i, (title, args, enc) in enumerate(STEPS):
        if cancel is not None and cancel.is_set():
            break
        buf: list[str] = []

        def on_text(t: str, i: int = i, buf: list[str] = buf) -> None:
            buf.append(t)
            on_progress(i, last_percent(t), t)
        on_progress(i, 0.0, "")
        code = runner(args, on_text, None, enc)
        text = "".join(buf)
        ok, summary = dism_summary(code) if i == 0 else sfc_summary(text)
        results.append(StepResult(title, code, summary, ok))
        if i == 0 and not ok and (code == 740 or code & 0xFFFFFFFF == 0x80070005):
            break      # pas les droits : SFC échouerait de la même façon
    return results


# ---------------------------------------------------------------------------------------------
# Clé de récupération BitLocker (affichée à l'écran seulement, jamais écrite dans un fichier)
# ---------------------------------------------------------------------------------------------
MANAGE_BDE = os.path.join(SYS32, "manage-bde.exe")
KEY = re.compile(r"\b\d{6}(?:-\d{6}){7}\b")


def parse_recovery_keys(text: str) -> list[str]:
    seen: list[str] = []
    for k in KEY.findall(text):
        if k not in seen:
            seen.append(k)
    return seen


def recovery_keys(drive: str | None = None) -> list[str]:
    drive = drive or os.environ.get("SystemDrive") or "C:"
    r = stream.run_capture([MANAGE_BDE, "-protectors", "-get", drive, "-Type", "RecoveryPassword"], timeout=60)
    return parse_recovery_keys(stream.decode(r.stdout, stream.OEM))


# Vérifié auprès de HP, Microsoft et Asus. Les réglages du BIOS restent en anglais sur beaucoup de PC.
FIRMWARE_SETTING = {
    "Démarrage sécurisé": ("Cherchez « Secure Boot » (menu Security, Boot ou System Configuration) et passez-le sur "
                           "Enabled. Si Windows ne démarre plus, remettez-le sur Disabled."),
    "Intégrité de la mémoire": ("Cherchez « Virtualization Technology », « VT-x » ou « SVM Mode » et passez-le sur Enabled. "
                                "Sur un HP : menu Configuration ou System Configuration ; sur un HP professionnel : Security "
                                "ou Advanced. Sur un Asus : Advanced. De retour dans Windows, activez Sécurité Windows > "
                                "Sécurité de l'appareil > Isolation du noyau."),
}
FIRMWARE_HELP = """\
Le BIOS (ou UEFI) est le programme de la carte mère, la carte qui relie tous les composants du PC. Il démarre avant Windows.

<b>1. Le plus simple : sans aucune touche</b><br>
Bouton « Redémarrer dans le BIOS… » de SUpCleaner (droits administrateur). Windows ouvre lui-même le BIOS.

<b>2. Par les Paramètres de Windows</b><br>
Windows 11 : Paramètres > Système > Récupération. Windows 10 : Paramètres > Mise à jour et sécurité > Récupération.<br>
Puis « Démarrage avancé » > Redémarrer maintenant > Dépannage > Options avancées > Changer les paramètres du \
microprogramme UEFI > Redémarrer.

<b>3. Au clavier</b><br>
Un seul appui ne suffit pas : le PC n'écoute la touche que pendant une seconde ou deux.<br>
• Éteignez vraiment le PC : maintenez Maj en cliquant sur « Arrêter ».<br>
• Allumez-le, puis <b>tapotez aussitôt la touche, deux ou trois fois par seconde</b>, jusqu'à l'affichage du menu.<br>
• Si Windows démarre, c'était trop tard : éteignez et recommencez, en tapotant dès l'allumage.<br>
• Toujours rien ? Essayez en gardant la touche enfoncée avant même d'allumer (Asus le conseille), ou avec la touche Fn.

<b>HP : tapotez Échap ; quand le menu de démarrage s'affiche, appuyez sur F10.</b><br>
Acer, Asus, Dell, Samsung, Toshiba : F2. MSI et PC montés : Suppr. Lenovo : F2 ou Fn+F2, F1 sur un PC de bureau, \
Entrée puis F1 sur un ThinkPad. Surface : bouton volume + maintenu.

<b>Dans le BIOS</b><br>
Flèches pour se déplacer, Entrée pour modifier, puis F10 pour enregistrer et quitter (sur la plupart des PC). \
Changez seulement le réglage cherché. Si le disque est chiffré (BitLocker), notez d'abord sa clé de récupération."""


def restart_to_firmware() -> None:
    """Redémarre tout de suite et ouvre le BIOS/UEFI, sans touche à presser au bon moment."""
    for _ in range(2):       # la première demande échoue sur certains PC, la seconde passe
        r = stream.run_capture([SHUTDOWN, "/r", "/fw", "/t", "0"], timeout=30)
        if r.returncode == 0:
            return
    raise RuntimeError(f"Ce PC refuse l'ouverture directe du BIOS (code {r.returncode}). Le bouton « Entrer dans "
                       "le BIOS : aide » donne les deux autres méthodes.")
