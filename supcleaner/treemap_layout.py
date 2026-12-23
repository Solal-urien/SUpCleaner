"""Disposition « squarified » d'une carte en boîtes (Bruls, Huizing, van Wijk, 2000).

Chaque valeur reçoit un rectangle d'aire proportionnelle, en gardant les rectangles
aussi proches que possible du carré (plus lisibles qu'une découpe en bandes).
"""
from __future__ import annotations

Rect = tuple[float, float, float, float]  # x, y, largeur, hauteur


def _worst(row: list[float], side: float) -> float:
    """Pire rapport d'allongement d'une rangée posée le long d'un côté."""
    s = sum(row)
    return max(side * side * max(row) / (s * s), (s * s) / (side * side * min(row)))


def squarify(values: list[float], x: float, y: float, w: float, h: float) -> list[Rect]:
    """Rectangles pour des valeurs > 0 (dans l'ordre donné ; trier par ordre décroissant de préférence).

    La somme des aires vaut w * h ; les rectangles ne se chevauchent pas.
    """
    if not values or w <= 0 or h <= 0:
        return [(x, y, 0.0, 0.0) for _ in values]
    total = float(sum(values))
    if total <= 0:
        return [(x, y, 0.0, 0.0) for _ in values]
    x0, y0, x1, y1 = x, y, x + w, y + h
    scale = w * h / total
    areas = [v * scale for v in values]
    out: list[Rect] = []
    i = 0
    while i < len(areas):
        side = min(w, h)
        row = [areas[i]]
        j = i + 1
        while j < len(areas) and _worst(row + [areas[j]], side) <= _worst(row, side):
            row.append(areas[j])
            j += 1
        s = sum(row)
        if w >= h:  # colonne à gauche
            col_w = s / h
            yy = y
            for a in row:
                rh = a / col_w
                out.append((x, yy, col_w, rh))
                yy += rh
            x += col_w
            w -= col_w
        else:       # rangée en haut
            row_h = s / w
            xx = x
            for a in row:
                rw = a / row_h
                out.append((xx, y, rw, row_h))
                xx += rw
            y += row_h
            h -= row_h
        i = j
    # bornage : les erreurs d'arrondi (rapports de taille extrêmes) ne sortent jamais du cadre
    clamped = []
    for rx, ry, rw, rh in out:
        rx, ry = max(rx, x0), max(ry, y0)
        clamped.append((rx, ry, max(0.0, min(rw, x1 - rx)), max(0.0, min(rh, y1 - ry))))
    return clamped
