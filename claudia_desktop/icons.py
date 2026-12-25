"""Small line icons and the logo, drawn as vectors so they stay sharp at any scale and need no files."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

# Each icon: strokes on a 24 x 24 grid. ("l", x, y, x, y, ...) a line, ("r", x, y, w, h, radius), ("c", cx, cy, r), ("a", x, y, w, h, start, span)
SHAPES: dict[str, list[tuple]] = {
    "fleet": [("r", 3, 4, 7, 7, 1.5), ("r", 14, 4, 7, 7, 1.5), ("r", 3, 14, 7, 7, 1.5), ("r", 14, 14, 7, 7, 1.5)],
    "ask": [("l", 5, 4.5, 19, 4.5, 20.5, 6, 20.5, 14.5, 19, 16, 11, 16, 7, 20, 7, 16, 5, 16, 3.5, 14.5, 3.5, 6, 5, 4.5)],
    "proposals": [("l", 9, 6, 20, 6), ("l", 9, 12, 20, 12), ("l", 9, 18, 20, 18), ("l", 3, 6, 4.4, 7.4, 6.6, 4.6), ("l", 3, 12, 4.4, 13.4, 6.6, 10.6), ("r", 3.4, 16.6, 3, 3, .6)],
    "builder": [("r", 3, 13, 8, 7, 1), ("r", 13, 13, 8, 7, 1), ("r", 8, 4, 8, 7, 1)],
    "changes": [("c", 12, 12, 8.5), ("l", 12, 7, 12, 12, 15.5, 14)],
    "spending": [("c", 12, 12, 8.5), ("l", 14.8, 9.2, 13.6, 8.2, 10.6, 8.2, 9.2, 9.4, 9.2, 10.8, 10.4, 11.8, 13.6, 12.2, 14.8, 13.2, 14.8, 14.6, 13.4, 15.8, 10.4, 15.8, 9.2, 14.8), ("l", 12, 6.6, 12, 17.4)],
    "settings": [("l", 4, 7, 20, 7), ("l", 4, 17, 20, 17), ("c", 9, 7, 2.6), ("c", 15, 17, 2.6)],
    "tools": [("l", 4, 5, 9, 10, 4, 15), ("l", 12, 18, 20, 18)],
    "log": [("l", 6, 3.5, 14.5, 3.5, 18.5, 7.5, 18.5, 20.5, 6, 20.5, 6, 3.5), ("l", 9, 11, 15.5, 11), ("l", 9, 15, 15.5, 15)],
    "phone": [("r", 6.5, 2.5, 11, 19, 2.4), ("l", 10.6, 18.4, 13.4, 18.4)],
    "stop": [("l", 8.3, 3, 15.7, 3, 21, 8.3, 21, 15.7, 15.7, 21, 8.3, 21, 3, 15.7, 3, 8.3, 8.3, 3), ("l", 12, 7.4, 12, 13), ("l", 12, 16.3, 12, 16.5)],
    "keys": [("r", 2.5, 6, 19, 12, 2), ("l", 6.4, 10, 6.6, 10), ("l", 10.1, 10, 10.3, 10), ("l", 13.8, 10, 14, 10), ("l", 17.4, 10, 17.6, 10), ("l", 8, 14.4, 16, 14.4)],
    "search": [("c", 10.5, 10.5, 6), ("l", 15, 15, 20, 20)],
    "refresh": [("a", 4.5, 4.5, 15, 15, 50, 285), ("l", 16.4, 2.6, 17.2, 6.6, 13.2, 7.4)],
    "right": [("l", 9, 5, 16, 12, 9, 19)],
    "down": [("l", 5, 9, 12, 16, 19, 9)],
    "back": [("l", 14.5, 5, 7.5, 12, 14.5, 19)],
}


def paint(p: QPainter, name: str, rect: QRectF, colour: QColor, width: float = 1.8) -> None:
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(rect.topLeft())
    p.scale(rect.width() / 24, rect.height() / 24)
    p.setPen(QPen(colour, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)
    for shape in SHAPES.get(name, []):
        kind, v = shape[0], shape[1:]
        if kind == "l":
            p.drawPolyline(QPolygonF([QPointF(v[i], v[i + 1]) for i in range(0, len(v), 2)]))
        elif kind == "r":
            p.drawRoundedRect(QRectF(*v[:4]), v[4], v[4])
        elif kind == "c":
            p.drawEllipse(QPointF(v[0], v[1]), v[2], v[2])
        elif kind == "a":
            p.drawArc(QRectF(*v[:4]), int(v[4] * 16), int(v[5] * 16))
    p.restore()


def icon(name: str, colour: QColor, size: int = 18) -> QIcon:
    out = QIcon()
    for ratio in (1, 2, 3):
        pm = QPixmap(size * ratio, size * ratio)
        pm.setDevicePixelRatio(ratio)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        paint(p, name, QRectF(0, 0, size, size), colour)
        p.end()
        out.addPixmap(pm)
    return out


def logo(p: QPainter, rect: QRectF) -> None:
    """Claudia's mark: three bars, violet, amber and cyan."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    w, h = rect.width(), rect.height()
    for colour, x, tall in (("#8b6cff", .02, .58), ("#ffb020", .36, .96), ("#4cc9f0", .70, .74)):
        path = QPainterPath()
        path.addRoundedRect(QRectF(rect.x() + x * w, rect.y() + (.98 - tall) * h, .28 * w, tall * h), .06 * w, .06 * w)
        p.fillPath(path, QColor(colour))
    p.restore()


def app_icon() -> QIcon:
    out = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        m = size * .06
        logo(p, QRectF(m, m, size - 2 * m, size - 2 * m))
        p.end()
        out.addPixmap(pm)
    return out


def status_shape(p: QPainter, tone: str, rect: QRectF, colour: QColor) -> None:
    """Status by shape as well as colour: disc running, triangle attention, square trouble, ring off, half disc busy."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(colour)
    r = rect
    if tone == "good":
        p.drawEllipse(r)
    elif tone == "warn":
        p.drawPolygon(QPolygonF([QPointF(r.center().x(), r.top()), r.bottomRight(), r.bottomLeft()]))
    elif tone == "bad":
        p.drawRoundedRect(r, 1.5, 1.5)
        p.setBrush(QColor("#111215") if colour.lightnessF() > .5 else QColor("#ffffff"))
        w = r.width()
        p.drawRect(QRectF(r.center().x() - w * .08, r.top() + w * .18, w * .16, w * .38))
        p.drawRect(QRectF(r.center().x() - w * .08, r.top() + w * .68, w * .16, w * .15))
    elif tone in ("busy", "accent"):
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(colour, r.width() * .16))
        inner = r.adjusted(1, 1, -1, -1)
        p.drawEllipse(inner)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(colour)
        p.drawPie(inner, 90 * 16, -180 * 16)
    else:
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(colour, r.width() * .18))
        p.drawEllipse(r.adjusted(1, 1, -1, -1))
    p.restore()
