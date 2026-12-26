"""Confidentialité : réglages de Windows qui envoient des données ou affichent des recommandations.

Chaque réglage est une valeur du registre (la base où Windows range ses options), la même que celle
de l'application Paramètres ou d'une stratégie documentée par Microsoft. Avant le premier changement,
la valeur d'origine est notée dans privacy.json : « Rétablir » la remet exactement, y compris
« absente ». Rien n'est supprimé de Windows et aucun service n'est arrêté.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from supcleaner.core import fs, ps, registry
from supcleaner.core.paths import data_dir

CUT, OPEN, NONE, UNKNOWN = "cut", "open", "none", "unknown"      # coupé, actif, sans objet, non lu
CV = r"Software\Microsoft\Windows\CurrentVersion"
CDM = CV + r"\ContentDeliveryManager"
RECALL, COPILOT = "recall", "copilot"


@dataclass(frozen=True)
class Setting:
    id: str
    label: str
    about: str                       # à quoi sert ce réglage, ce qui change une fois coupé
    hive: str = ""
    path: str = ""
    names: tuple[str, ...] = ()
    cut: int = 0                     # donnée qui coupe la fonction
    uri: str = ""                    # page correspondante des Paramètres de Windows
    warning: str = ""                # conséquence définitive, à confirmer

    @property
    def needs_admin(self) -> bool:
        return self.hive == "HKLM"

    @property
    def changeable(self) -> bool:
        return bool(self.names)


SETTINGS = (
    Setting("diagnostics", "Données de diagnostic facultatives",
            "Windows envoie toujours à Microsoft des données obligatoires (matériel, état des mises à jour). Les "
            "données facultatives ajoutent par exemple l'activité des applications et des rapports d'erreurs plus "
            "détaillés. Couper garde seulement les données obligatoires. Paramètres affichera alors « géré par votre "
            "organisation » : c'est normal, le réglage passe par une stratégie (une consigne prioritaire sur "
            "Paramètres).",
            "HKLM", r"SOFTWARE\Policies\Microsoft\Windows\DataCollection", ("AllowTelemetry",), 1,
            "ms-settings:privacy-feedback"),
    Setting("tailored", "Expériences personnalisées",
            "Autorise Microsoft à se servir des données de diagnostic pour choisir les conseils et les publicités "
            "affichés dans Windows.",
            "HKCU", CV + r"\Privacy", ("TailoredExperiencesWithDiagnosticDataEnabled",), 0, "ms-settings:privacy"),
    Setting("adid", "Identifiant de publicité",
            "Numéro propre à votre compte Windows, que les applications peuvent lire pour personnaliser leurs "
            "publicités. Couper ne réduit pas le nombre de publicités : elles sont seulement moins ciblées.",
            "HKCU", CV + r"\AdvertisingInfo", ("Enabled",), 0, "ms-settings:privacy"),
    Setting("start", "Recommandations du menu Démarrer",
            "Conseils et applications du Microsoft Store proposés dans le menu Démarrer. Vos fichiers et "
            "applications récents restent affichés.",
            "HKCU", CV + r"\Explorer\Advanced", ("Start_IrisRecommendations",), 0,
            "ms-settings:personalization-start"),
    Setting("suggested", "Contenu suggéré dans Paramètres",
            "Suggestions de services et d'applications affichées dans l'application Paramètres.",
            "HKCU", CDM, ("SubscribedContent-338393Enabled", "SubscribedContent-353694Enabled",
                          "SubscribedContent-353696Enabled"), 0, "ms-settings:privacy"),
    Setting("tips", "Conseils et suggestions en notification",
            "Notifications par lesquelles Windows présente ses fonctions et ses services.",
            "HKCU", CDM, ("SubscribedContent-338389Enabled",), 0, "ms-settings:notifications"),
    Setting(RECALL, "Recall (captures de l'écran)",
            "Recall photographie régulièrement l'écran pour retrouver ce que vous avez vu. Il n'existe que sur les PC "
            "Copilot+, équipés d'un NPU (puce dédiée aux calculs d'IA), et ne démarre qu'avec votre accord. Couper "
            "interdit l'enregistrement des captures, même si quelqu'un l'active dans Paramètres.",
            "HKLM", r"SOFTWARE\Policies\Microsoft\Windows\WindowsAI", ("DisableAIDataAnalysis",), 1,
            "ms-settings:privacy", "Windows efface aussi les captures Recall déjà enregistrées : « Rétablir » "
            "réautorise la fonction, mais ne les fait pas revenir."),
    Setting(COPILOT, "Application Copilot",
            "L'assistant de Microsoft est une application ordinaire du Store. L'ancien réglage qui le masquait est "
            "abandonné par Microsoft et ne vise pas l'application actuelle : la désinstaller est la méthode fiable, "
            "et elle se réinstalle depuis le Microsoft Store."),
)
BY_ID = {s.id: s for s in SETTINGS}

# Réglage de Paramètres pour les diagnostics, lu quand aucune stratégie n'est posée
TELEMETRY_USER = CV + r"\Policies\DataCollection"

SCRIPT = (r"[pscustomobject]@{Npu=@(Get-PnpDevice -Class ComputeAccelerator -PresentOnly "
          r"-ErrorAction SilentlyContinue).Count; "
          r"Copilot=@(Get-AppxPackage -Name Microsoft.Copilot -ErrorAction Stop).Count}")


@dataclass
class State:
    setting: Setting
    level: str
    text: str
    ours: bool = False               # modifié par SUpCleaner : « Rétablir » est possible


# ---------------------------------------------------------------------------- valeurs d'origine
def _file() -> Path:
    return data_dir() / "privacy.json"


def load_saved() -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        # Ne jamais repartir de zéro : les valeurs d'origine seraient remplacées par les valeurs modifiées
        raise RuntimeError(f"le fichier des valeurs d'origine est illisible ({_file().name}) : {e}") from e
    if not isinstance(data, dict):
        raise RuntimeError(f"le fichier des valeurs d'origine est abîmé ({_file().name})")
    return data


# ---------------------------------------------------------------------------- lecture
def _level(s: Setting) -> str:
    found = registry.REG.values(s.hive, s.path)
    if s.id == "diagnostics":
        v = found.get("AllowTelemetry")
        if v is None:
            v = registry.REG.values("HKLM", TELEMETRY_USER).get("AllowTelemetry")
        return UNKNOWN if not isinstance(v, int) else CUT if v <= 1 else OPEN
    return CUT if all(found.get(n) == s.cut for n in s.names) else OPEN


def states(extra: dict | None, saved: dict | None = None) -> list[State]:
    """État de chaque réglage. extra : réponse de SCRIPT, None si la lecture a échoué."""
    saved = load_saved() if saved is None else saved
    out = []
    for s in SETTINGS:
        ours = s.id in saved
        if s.id == COPILOT:
            n = (extra or {}).get("Copilot")
            level = UNKNOWN if n is None else OPEN if n else NONE
            text = {UNKNOWN: "non lu", OPEN: "installée", NONE: "non installée"}[level]
        else:
            level = _level(s)
            text = {CUT: "coupé", OPEN: "actif", UNKNOWN: "non défini"}[level]
            if s.id == RECALL and level == OPEN:
                npu = (extra or {}).get("Npu")
                if npu == 0:
                    level, text = NONE, "sans objet (pas de NPU)"
                else:
                    text = "autorisé, si vous l'activez"
        out.append(State(s, level, text, ours))
    return out


def collect() -> list[State]:
    try:
        rows = ps.run_json(SCRIPT)
    except (ps.PowerShellError, OSError, ValueError):
        rows = []
    return states(rows[0] if rows else None)


# ---------------------------------------------------------------------------- modification
def cut(s: Setting) -> None:
    """Coupe un réglage, après avoir noté ses valeurs d'origine."""
    if not s.changeable:
        raise ValueError(f"{s.label} : pas de réglage à modifier")
    saved = load_saved()
    now = registry.REG.values(s.hive, s.path)
    before = {n: now.get(n) for n in s.names}
    if any(v is not None and not isinstance(v, int) for v in before.values()):
        raise RuntimeError(f"{s.label} : valeur d'un type inattendu, laissée telle quelle")
    if s.id not in saved:            # déjà noté : c'est la première valeur qui compte
        saved[s.id] = before
        fs.write_json(_file(), saved)
    for n in s.names:
        registry.REG.set_dword(s.hive, s.path, n, s.cut)
    if _level(s) != CUT:
        raise RuntimeError(f"{s.label} : Windows n'a pas gardé le changement")


def restore(s: Setting) -> None:
    """Remet exactement les valeurs d'avant SUpCleaner (une valeur absente est retirée)."""
    saved = load_saved()
    before = saved.get(s.id)
    if before is None:
        return
    for n in s.names:                # noms connus du programme, jamais ceux du fichier
        old = before.get(n)
        if old is not None:
            registry.REG.set_dword(s.hive, s.path, n, int(old))
        elif n in registry.REG.values(s.hive, s.path):
            registry.REG.delete_value(s.hive, s.path, n)
    del saved[s.id]
    fs.write_json(_file(), saved)


def apply(fn, chosen: list[Setting]) -> list[str]:
    """fn (cut ou restore) sur chaque réglage ; un échec n'arrête pas les autres. Renvoie les erreurs."""
    errors = []
    for s in chosen:
        try:
            fn(s)
        except Exception as e:
            errors.append(f"{s.label} : {e}")
    return errors
