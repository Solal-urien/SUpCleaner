"""Pièges courants du français dans un projet Python (accents, encodages, caractères invisibles).

Ce que vérifie ce contrôle, sur tous les fichiers texte du projet :
- fichier en UTF-8, sans BOM (marque d'ordre des octets, invisible, qui gêne certains outils) ;
- accents « composés » (forme NFC) : « é » en un seul caractère, pas « e » + accent séparé,
  sinon deux textes identiques à l'écran sont différents pour Python (== et recherches échouent) ;
- pas de texte déjà abîmé par un mauvais encodage (« mojibake » : « Ã© » au lieu de « é ») ;
- pas de caractères invisibles (espace de largeur nulle, trait d'union conditionnel) ;
- pas de tiret cadratin ni demi-cadratin (règle du projet) ;
Et dans le code Python :
- pas d'espace insécable ni de guillemets typographiques hors des chaînes et commentaires ;
- pas d'accent dans les noms de variables ou de fonctions (permis par Python, mais piégeux) ;
- open(), read_text(), write_text() et subprocess en mode texte avec un encodage explicite :
  sans lui, Windows utilise son encodage historique (cp1252) et les accents sont abîmés.

    python tools/frcheck.py
"""
from __future__ import annotations

import ast
import io
import re
import sys
import tokenize
import unicodedata
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEXT_EXT = {".py", ".yaml", ".yml", ".md", ".txt", ".toml", ".ini", ".cfg", ".json"}
SKIP_DIRS = {".venv", "venv", ".git", "__pycache__", ".mypy_cache", ".pytest_cache", ".hypothesis", "build", "dist"}

# Séquences typiques d'un texte UTF-8 relu en cp1252 : « Ã© » (é), « Ã¨ » (è), « â€™ » (’), « Â » parasite
MOJIBAKE = re.compile("\\u00c3[\\u0080-\\u00bf]|\\u00e2\\u20ac.|\\u00c2[\\u00a0-\\u00bf]|\\ufffd")
INVISIBLE = {"\u200b": "espace de largeur nulle", "\u200c": "antiliant sans chasse", "\u200d": "liant sans chasse",
             "\u2060": "gluon de mots", "\u00ad": "trait d'union conditionnel", "\ufeff": "BOM au milieu du texte"}
DASHES = {"\u2014": "tiret cadratin", "\u2013": "tiret demi-cadratin"}
TYPO_IN_CODE = {"\u00a0": "espace insécable", "\u202f": "espace fine insécable", "\u2019": "apostrophe typographique",
                "\u00ab": "guillemet \u00ab", "\u00bb": "guillemet \u00bb", "\u201c": "guillemet \u201c", "\u201d": "guillemet \u201d"}
TEXT_CALLS = {"read_text", "write_text"}
SUBPROCESS = {"run", "Popen", "check_output", "check_call", "call"}


@dataclass
class Finding:
    file: str
    line: int
    message: str

    def __str__(self) -> str:
        return f"{self.file}:{self.line}: {self.message}"


def _line_of(text: str, index: int) -> int:
    return text.count("\n", 0, index) + 1


# ---------------------------------------------------------------------------- tous fichiers texte
def check_text(raw: bytes, name: str, own_file: bool = False) -> list[Finding]:
    out: list[Finding] = []
    if raw.startswith(b"\xef\xbb\xbf"):
        out.append(Finding(name, 1, "BOM en début de fichier : enregistrer en « UTF-8 » sans BOM"))
        raw = raw[3:]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        return out + [Finding(name, raw.count(b"\n", 0, e.start) + 1,
                              "fichier pas en UTF-8 (probablement cp1252) : le réenregistrer en UTF-8")]
    if not unicodedata.is_normalized("NFC", text):
        for i, ch in enumerate(text):
            if unicodedata.combining(ch):
                out.append(Finding(name, _line_of(text, i), f"accent décomposé (U+{ord(ch):04X}) : « "
                                   f"{text[max(0, i - 8):i + 1].strip()} » ; à retaper ou normaliser en NFC"))
                break
    if own_file:          # ce fichier contient les motifs recherchés, par définition
        return out
    for m in MOJIBAKE.finditer(text):
        out.append(Finding(name, _line_of(text, m.start()), f"texte abîmé par un mauvais encodage : « {m.group()} »"))
    for i, ch in enumerate(text):
        if ch in INVISIBLE:
            out.append(Finding(name, _line_of(text, i), f"caractère invisible : {INVISIBLE[ch]} (U+{ord(ch):04X})"))
        elif ch in DASHES:
            out.append(Finding(name, _line_of(text, i), f"{DASHES[ch]} : utiliser « : », « , » ou « - »"))
    return out


# ---------------------------------------------------------------------------- code Python
def _kw(call: ast.Call, name: str) -> ast.expr | None:
    return next((k.value for k in call.keywords if k.arg == name), None)


def _is_true(node: ast.expr | None) -> bool:
    return isinstance(node, ast.Constant) and node.value is True


def _text_mode(call: ast.Call, pos: int) -> bool:
    """Mode d'ouverture texte (pas « b ») ; un mode calculé est supposé texte."""
    mode = _kw(call, "mode") or (call.args[pos] if len(call.args) > pos else None)
    if mode is None:
        return True
    return not (isinstance(mode, ast.Constant) and isinstance(mode.value, str) and "b" in mode.value)


def check_python(text: str, name: str) -> list[Finding]:
    out: list[Finding] = []
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError, SyntaxError) as e:
        return [Finding(name, getattr(e, "lineno", 0) or 0, f"illisible par Python : {e}")]
    for tok in tokens:
        typo = [c for c in tok.string if c in TYPO_IN_CODE]
        if tok.type == tokenize.NAME and typo:
            out.append(Finding(name, tok.start[0], f"{TYPO_IN_CODE[typo[0]]} dans le code (hors texte)"))
        elif tok.type == tokenize.NAME and not tok.string.isascii():
            out.append(Finding(name, tok.start[0], f"nom avec accent « {tok.string} » : préférer les lettres sans accent"))
        elif tok.type not in (tokenize.STRING, tokenize.COMMENT, tokenize.FSTRING_MIDDLE
                              if hasattr(tokenize, "FSTRING_MIDDLE") else tokenize.STRING):
            for ch in tok.string:
                if ch in TYPO_IN_CODE:
                    out.append(Finding(name, tok.start[0], f"{TYPO_IN_CODE[ch]} dans le code (hors texte)"))
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        return out + [Finding(name, e.lineno or 0, f"erreur de syntaxe : {e.msg}")]
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        fname = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
        has_enc = _kw(node, "encoding") is not None
        if fname == "open" and not has_enc:
            # open(chemin, mode) ou Path.open(mode)
            pos = 0 if isinstance(f, ast.Attribute) and not (isinstance(f.value, ast.Name) and f.value.id in ("io", "os")) else 1
            if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in ("os", "webbrowser"):
                continue    # os.open : descripteur bas niveau ; webbrowser.open : page web
            if _text_mode(node, pos):
                out.append(Finding(name, node.lineno, "open() en mode texte sans encoding=\"utf-8\""))
        elif fname in TEXT_CALLS and not has_enc and isinstance(f, ast.Attribute):
            out.append(Finding(name, node.lineno, f"{fname}() sans encoding=\"utf-8\""))
        elif fname in SUBPROCESS and isinstance(f, ast.Attribute) and not has_enc and \
                (_is_true(_kw(node, "text")) or _is_true(_kw(node, "universal_newlines"))):
            out.append(Finding(name, node.lineno, f"subprocess.{fname}(text=True) sans encoding= : la sortie "
                                                  "des outils Windows sera mal décodée"))
    return out


# ---------------------------------------------------------------------------- projet
def files(root: Path = ROOT):
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.suffix.lower() in TEXT_EXT and not any(d in SKIP_DIRS for d in p.relative_to(root).parts):
            yield p


def run(root: Path = ROOT) -> list[Finding]:
    out: list[Finding] = []
    me = Path(__file__).resolve()
    for p in files(root):
        rel = str(p.relative_to(root))
        raw = p.read_bytes()
        out += check_text(raw, rel, own_file=p.resolve() == me)
        if p.suffix == ".py":
            try:
                out += check_python(raw.decode("utf-8-sig"), rel)
            except UnicodeDecodeError:
                pass        # déjà signalé : pas en UTF-8
    return out


def main() -> int:
    found = run()
    for f in found:
        print(f)
    print("OK" if not found else f"{len(found)} problème(s)")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
