"""Graphiques de l'historique : espace libéré par outil et dans le temps."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from PySide6.QtCore import QEvent, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPalette
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from supcleaner.core.models import human_size
from supcleaner.gui.theme import ACCENT

MONTHS = ("janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc.")
MAX_TOOLS = 5


@dataclass
class Bar:
    label: str          # « Doublons », « 23/12 »
    value: int          # octets
    runs: int           # nombre de passages réels
    detail: str = ""    # nom complet de la période, pour l'infobulle

    def tip(self) -> str:
        times = "aucun passage" if not self.runs else f"{self.runs} passage" + ("s" if self.runs > 1 else "")
        return f"{self.detail or self.label} : {human_size(self.value)} ({times})"


def tool_name(module: str) -> str:
    return "Nettoyage" if module == "cleaner" else module.capitalize()


def by_tool(runs: list[dict]) -> list[Bar]:
    """Un total par outil, du plus grand au plus petit ; les outils qui n'ont rien libéré sont omis."""
    size: Counter[str] = Counter()
    count: Counter[str] = Counter()
    for r in runs:
        if not r["simulated"]:
            name = tool_name(r["module"])
            size[name] += r["bytes"]
            count[name] += 1
    bars = [Bar(n, v, count[n]) for n, v in size.most_common() if v > 0]
    if len(bars) > MAX_TOOLS:
        rest = bars[MAX_TOOLS - 1:]
        bars = bars[:MAX_TOOLS - 1] + [Bar("Autres", sum(b.value for b in rest), sum(b.runs for b in rest))]
    return bars


def _month(d: date, back: int) -> date:
    n = d.year * 12 + d.month - 1 - back
    return date(n // 12, n % 12 + 1, 1)


def over_time(runs: list[dict], today: date) -> tuple[str, list[Bar]]:
    """(titre, périodes à intervalle régulier, périodes vides comprises) : jours, semaines ou mois."""
    real = [(datetime.fromisoformat(r["ts"]).date(), r["bytes"]) for r in runs if not r["simulated"]]
    first = min((d for d, _ in real), default=today)
    monday = today - timedelta(days=today.weekday())
    if first > today - timedelta(days=14):
        title = "14 derniers jours"
        starts = [today - timedelta(days=i) for i in range(13, -1, -1)]
        names = [(f"{d:%d/%m}", f"{d:%d/%m/%Y}") for d in starts]
    elif first >= monday - timedelta(weeks=11):
        title = "12 dernières semaines"
        starts = [monday - timedelta(weeks=i) for i in range(11, -1, -1)]
        names = [(f"{d:%d/%m}", f"Semaine du {d:%d/%m/%Y}") for d in starts]
    else:
        title = "12 derniers mois"
        starts = [_month(today, i) for i in range(11, -1, -1)]
        names = [(MONTHS[d.month - 1], f"{MONTHS[d.month - 1]} {d.year}") for d in starts]
    bars = [Bar(short, 0, 0, full) for short, full in names]
    for d, size in real:
        i = sum(s <= d for s in starts) - 1          # dernière période commencée à cette date
        if i >= 0:
            bars[i].value += size
            bars[i].runs += 1
    return title, bars


class _Chart(QWidget):
    """Base : titre, couleurs du thème et infobulle sur chaque barre (zone sensible plus large que la barre)."""

    def __init__(self) -> None:
        super().__init__()
        self.title = ""
        self.bars: list[Bar] = []
        self.zones: list[QRectF] = []
        self.setMinimumSize(200, 170)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_data(self, title: str, bars: list[Bar]) -> None:
        self.title, self.bars = title, bars
        self.setAccessibleName(title)
        self.setAccessibleDescription(" ; ".join(b.tip() for b in bars if b.value))
        self.update()

    def ink(self, strength: float) -> QColor:
        c = QColor(self.palette().color(QPalette.WindowText))
        c.setAlphaF(strength)
        return c

    def event(self, ev: QEvent) -> bool:
        if ev.type() == QEvent.ToolTip:
            for zone, bar in zip(self.zones, self.bars):
                if zone.contains(ev.pos()):
                    QToolTip.showText(ev.globalPos(), bar.tip(), self)
                    return True
            QToolTip.hideText()
            return True
        return super().event(ev)

    def paintEvent(self, _ev) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        bold = QFont(self.font()); bold.setWeight(QFont.DemiBold)
        p.setFont(bold); p.setPen(self.ink(1))
        p.drawText(QRectF(0, 0, self.width(), 22), Qt.AlignLeft | Qt.AlignVCenter, self.title)
        p.setFont(self.font())
        area = QRectF(0, 30, self.width(), self.height() - 30)
        self.zones = []
        if any(b.value for b in self.bars):
            self.draw(p, area)
        else:
            p.setPen(self.ink(0.65))
            p.drawText(area, Qt.AlignLeft | Qt.AlignTop, "Rien de libéré pour l'instant.")

    def draw(self, p: QPainter, area: QRectF) -> None:
        raise NotImplementedError


class ToolChart(_Chart):
    """Barres horizontales : nom de l'outil, barre, taille."""

    def draw(self, p: QPainter, area: QRectF) -> None:
        fm = p.fontMetrics()
        names = min(max(fm.horizontalAdvance(b.label) for b in self.bars) + 16, int(area.width() * 0.45))
        sizes = max(fm.horizontalAdvance(human_size(b.value)) for b in self.bars) + 8
        room = max(10.0, area.width() - names - sizes)
        top, step = max(b.value for b in self.bars), area.height() / MAX_TOOLS
        for i, b in enumerate(self.bars):
            line = QRectF(area.left(), area.top() + i * step, area.width(), step)
            self.zones.append(line)
            p.setPen(self.ink(0.8))
            p.drawText(QRectF(line.left(), line.top(), names - 12, step), Qt.AlignLeft | Qt.AlignVCenter,
                       fm.elidedText(b.label, Qt.ElideRight, names - 12))
            w = max(2.0, room * b.value / top)           # une petite valeur reste visible
            bar = QRectF(line.left() + names, line.center().y() - 6, w, 12)
            _fill(p, bar, square="left")
            p.setPen(self.ink(1))
            p.drawText(QRectF(bar.right() + 6, line.top(), sizes, step), Qt.AlignLeft | Qt.AlignVCenter,
                       human_size(b.value))


class TimeChart(_Chart):
    """Colonnes dans le temps ; seule la plus haute porte sa valeur, les autres sont dans l'infobulle."""

    def draw(self, p: QPainter, area: QRectF) -> None:
        n, top = len(self.bars), max(b.value for b in self.bars)
        slot, base = area.width() / n, area.bottom() - 22
        height = base - area.top() - 20                  # 20 : place de la valeur
        best = max(range(n), key=lambda i: self.bars[i].value)
        p.setPen(self.ink(0.25))
        p.drawLine(int(area.left()), int(base), int(area.right()), int(base))
        for i, b in enumerate(self.bars):
            zone = QRectF(area.left() + i * slot, area.top(), slot, area.height())
            self.zones.append(zone)
            if b.value:
                h, w = max(2.0, height * b.value / top), min(24.0, slot - 4)
                _fill(p, QRectF(zone.center().x() - w / 2, base - h, w, h), square="bottom")
                if i == best:
                    self._text(p, zone.center().x(), base - h - 20, human_size(b.value), 1)
        step = max(1, -(-60 * n // max(1, int(area.width()))))     # une étiquette tous les 60 pixels au moins
        for i in range(n - 1, -1, -step):                          # depuis la fin : aujourd'hui est toujours nommé
            self._text(p, area.left() + (i + 0.5) * slot, base + 4, self.bars[i].label, 0.65)

    def _text(self, p: QPainter, center: float, y: float, text: str, strength: float) -> None:
        w = p.fontMetrics().horizontalAdvance(text) + 4
        x = min(max(0.0, center - w / 2), self.width() - w)        # jamais coupé au bord
        p.setPen(self.ink(strength))
        p.drawText(QRectF(x, y, w, 18), Qt.AlignCenter, text)


def _fill(p: QPainter, r: QRectF, square: str) -> None:
    """Barre pleine : arrondie du côté de la valeur, droite du côté de l'origine."""
    radius = min(4.0, r.width() / 2, r.height() / 2)
    path = QPainterPath()
    path.addRoundedRect(r, radius, radius)
    flat = QPainterPath()
    flat.addRect(QRectF(r.left(), r.top(), r.width() / 2, r.height()) if square == "left"
                 else QRectF(r.left(), r.center().y(), r.width(), r.height() / 2))
    p.fillPath(path.united(flat), QColor(ACCENT))
