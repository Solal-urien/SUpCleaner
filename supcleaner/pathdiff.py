"""Mise en évidence de la partie qui diffère entre plusieurs chemins (sans Qt)."""
from __future__ import annotations

import os


def path_diff_html(paths: list[str]) -> str:
    """Chemins complets alignés : partie commune en gris, partie qui diffère en couleur."""
    import html
    parts = [os.path.normpath(p).split(os.sep) for p in paths]
    common = 0
    while all(len(x) > common + 1 for x in parts) and len({x[common].lower() for x in parts}) == 1:
        common += 1
    rows = []
    for x in parts:
        head = os.sep.join(x[:common])
        tail = os.sep.join(x[common:])
        sep = os.sep if head else ""
        rows.append(f'<span style="color:#8a909b">{html.escape(head + sep)}</span>'
                    f'<b style="color:#e0a040">{html.escape(tail)}</b>')
    return '<div style="font-family:Consolas,monospace; white-space:pre">' + "<br>".join(rows) + "</div>"
