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
EXPLORER = CV + r"\Explorer\Advanced"
RECALL, COPILOT = "recall", "copilot"
SENT, ADS, SEARCH, AI, EDGE = "Données", "Suggestions", "Recherche", "IA", "Edge"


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
    family: str = ADS
    absent_is_cut: bool = False      # valeur absente : Windows n'a pas activé la fonction

    @property
    def needs_admin(self) -> bool:
        """Les stratégies d'un compte (HKCU, Software, Policies) sont elles aussi réservées à l'administrateur."""
        return self.hive == "HKLM" or self.path.lower().startswith("software\\policies\\")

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
            "ms-settings:privacy-feedback", family=SENT),
    Setting("tailored", "Expériences personnalisées",
            "Autorise Microsoft à se servir des données de diagnostic pour choisir les conseils et les publicités "
            "affichés dans Windows.",
            "HKCU", CV + r"\Privacy", ("TailoredExperiencesWithDiagnosticDataEnabled",), 0, "ms-settings:privacy",
            family=SENT),
    Setting("adid", "Identifiant de publicité",
            "Numéro propre à votre compte Windows, que les applications peuvent lire pour personnaliser leurs "
            "publicités. Couper ne réduit pas le nombre de publicités : elles sont seulement moins ciblées.",
            "HKCU", CV + r"\AdvertisingInfo", ("Enabled",), 0, "ms-settings:privacy", family=SENT),
    Setting("start", "Recommandations du menu Démarrer",
            "Conseils et applications du Microsoft Store proposés dans le menu Démarrer. Vos fichiers et "
            "applications récents restent affichés.",
            "HKCU", EXPLORER, ("Start_IrisRecommendations",), 0,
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
            "réautorise la fonction, mais ne les fait pas revenir.", AI),
    Setting("bing", "Résultats Web dans la recherche",
            "La recherche du menu Démarrer envoie ce que vous tapez à Bing pour proposer des pages Web. Couper ne garde "
            "que les applications, fichiers et réglages du PC, trouvés aussi vite qu'avant : le service Windows Search, qui "
            "tient l'index des fichiers, n'est pas touché. Le même réglage masque aussi les recherches récentes "
            "dans l'Explorateur.",
            "HKCU", r"Software\Policies\Microsoft\Windows\Explorer", ("DisableSearchBoxSuggestions",), 1,
            "ms-settings:search-permissions", family=SEARCH),
    Setting("edge", "Edge préchargé en arrière-plan",
            "Edge peut se charger à l'ouverture de session et rester actif une fois fermé, pour s'ouvrir plus vite. "
            "Couper libère de la mémoire vive (RAM, où tournent les programmes ouverts). Edge fonctionne toujours, et "
            "affichera « géré par votre organisation ».",
            "HKLM", r"SOFTWARE\Policies\Microsoft\Edge", ("StartupBoostEnabled", "BackgroundModeEnabled"), 0,
            family=EDGE),
    Setting("lockscreen", "Anecdotes et conseils de l'écran de verrouillage",
            "Textes affichés par-dessus l'image de l'écran de verrouillage. L'image elle-même ne change pas.",
            "HKCU", CDM, ("RotatingLockScreenOverlayEnabled", "SubscribedContent-338387Enabled"), 0,
            "ms-settings:lockscreen"),
    Setting("explorer", "Suggestions dans l'Explorateur de fichiers",
            "Bandeaux affichés dans l'Explorateur par les services de stockage en ligne, surtout OneDrive. Couper masque "
            "aussi leurs messages utiles, comme un espace en ligne presque plein.",
            "HKCU", EXPLORER, ("ShowSyncProviderNotifications",), 0),
    Setting("finish", "Écran « Terminer la configuration »",
            "Écran qui revient parfois à l'ouverture de session pour proposer OneDrive, Microsoft 365 ou Edge.",
            "HKCU", CV + r"\UserProfileEngagement", ("ScoobeSystemSettingEnabled",), 0, "ms-settings:notifications"),
    Setting("welcome", "Écran de nouveautés après une mise à jour",
            "Présentation des nouveautés et de suggestions après certaines mises à jour de Windows.",
            "HKCU", CDM, ("SubscribedContent-310093Enabled",), 0, "ms-settings:notifications"),
    Setting("silent", "Applications suggérées installées seules",
            "Windows peut ajouter de lui-même des applications promotionnelles du Store. Couper n'enlève pas celles qui "
            "sont déjà là : voyez le désinstalleur, onglet « Applications du Store ».",
            "HKCU", CDM, ("SilentInstalledAppsEnabled",), 0),
    Setting("track", "Suivi des applications lancées",
            "Windows note les applications que vous ouvrez pour classer le menu Démarrer et la recherche. Couper retire "
            "aussi la liste des applications les plus utilisées.",
            "HKCU", EXPLORER, ("Start_TrackProgs",), 0, "ms-settings:privacy", family=SENT),
    Setting("speech", "Reconnaissance vocale en ligne",
            "Envoie votre voix aux serveurs de Microsoft pour la transcrire. Couper arrête la dictée (Windows + H) et "
            "les applications qui s'en servent.",
            "HKCU", r"Software\Microsoft\Speech_OneCore\Settings\OnlineSpeechPrivacy", ("HasAccepted",), 0,
            "ms-settings:privacy-speech", family=SENT, absent_is_cut=True),
    Setting(COPILOT, "Application Copilot",
            "L'assistant de Microsoft est une application ordinaire du Store. L'ancien réglage qui le masquait est "
            "abandonné par Microsoft et ne vise pas l'application actuelle : la désinstaller est la méthode fiable, "
            "et elle se réinstalle depuis le Microsoft Store.", family=AI),
)
BY_ID = {s.id: s for s in SETTINGS}

# Réglage de Paramètres pour les diagnostics, lu quand aucune stratégie n'est posée
TELEMETRY_USER = CV + r"\Policies\DataCollection"
# Interrupteur « Recherches Web » de Paramètres, présent sur les versions récentes de Windows 11
SEARCH_USER = CV + r"\SearchSettings"

SCRIPT = (r"[pscustomobject]@{Npu=@(Get-PnpDevice -Class ComputeAccelerator -PresentOnly "
          r"-ErrorAction SilentlyContinue).Count; "
          r"Copilot=@(Get-AppxPackage -Name Microsoft.Copilot -ErrorAction Stop).Count}")


@dataclass
class State:
    setting: Setting
    level: str
    text: str
    ours: bool = False               # modifié par SUpCleaner : « Rétablir » est possible

    @property
    def reverted(self) -> bool:
        """Coupé par SUpCleaner, puis réactivé depuis (mise à jour de Windows, Paramètres, autre outil)."""
        return self.ours and self.level in (OPEN, UNKNOWN)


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
    if s.id == "bing" and registry.REG.values("HKCU", SEARCH_USER).get("IsWebSuggestionsEnabled") == 0:
        return CUT
    if s.id == "edge" and not any(n in found for n in s.names):
        return UNKNOWN               # sans stratégie, c'est Edge qui décide, dans ses propres réglages
    default = s.cut if s.absent_is_cut else None
    return CUT if all(found.get(n, default) == s.cut for n in s.names) else OPEN


def reverted() -> list[Setting]:
    """Réglages coupés par SUpCleaner et réactivés depuis (lecture du registre seule, immédiate)."""
    saved = load_saved()
    return [s for s in SETTINGS if s.changeable and s.id in saved and _level(s) != CUT]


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
        st = State(s, level, text, ours)
        if st.reverted:
            st.text = "réactivé depuis"
        out.append(st)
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
    new = s.id not in saved          # déjà noté : c'est la première valeur qui compte
    if new:
        saved[s.id] = before
        fs.write_json(_file(), saved)
    try:
        for n in s.names:
            registry.REG.set_dword(s.hive, s.path, n, s.cut)
    except OSError:
        now = registry.REG.values(s.hive, s.path)
        if new and {n: now.get(n) for n in s.names} == before:      # rien n'a changé : rien à rétablir
            del saved[s.id]
            fs.write_json(_file(), saved)
        raise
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
