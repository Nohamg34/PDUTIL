"""Icônes dessinées en code (aucun fichier externe nécessaire)."""
from __future__ import annotations

import math
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

INK = QColor("#37474f")
ACCENT = QColor("#e53935")


def _pen(c=INK, w=2.2):
    p = QPen(c, w)
    p.setCapStyle(Qt.RoundCap)
    p.setJoinStyle(Qt.RoundJoin)
    return p


def _arrow_head(p: QPainter, a: QPointF, b: QPointF, size=7, color=INK):
    ang = math.atan2(b.y() - a.y(), b.x() - a.x())
    pts = [b,
           QPointF(b.x() - size * math.cos(ang - 0.45), b.y() - size * math.sin(ang - 0.45)),
           QPointF(b.x() - size * math.cos(ang + 0.45), b.y() - size * math.sin(ang + 0.45))]
    p.setBrush(color)
    p.setPen(_pen(color, 1))
    p.drawPolygon(QPolygonF(pts))


def _select(p, s):
    poly = QPolygonF([QPointF(9, 5), QPointF(9, 25), QPointF(14, 20), QPointF(18, 28), QPointF(21, 27),
                      QPointF(17, 19), QPointF(24, 19)])
    p.setPen(_pen(INK, 1.6))
    p.setBrush(QColor("white"))
    p.drawPolygon(poly)


def _hand(p, s):
    p.setPen(_pen())
    c = QPointF(16, 16)
    for dx, dy in ((0, -11), (0, 11), (-11, 0), (11, 0)):
        b = QPointF(16 + dx, 16 + dy)
        p.drawLine(c, b)
        _arrow_head(p, c, b, 6)
        p.setPen(_pen())


def _text(p, s):
    f = QFont("Georgia", 20, QFont.Bold)
    p.setFont(f)
    p.setPen(INK)
    p.drawText(QRectF(0, 0, s, s), Qt.AlignCenter, "T")


def _arrow(p, s):
    p.setPen(_pen(ACCENT, 2.6))
    a, b = QPointF(6, 26), QPointF(25, 7)
    p.drawLine(a, QPointF(22, 10))
    _arrow_head(p, a, b, 9, ACCENT)


def _line(p, s):
    p.setPen(_pen(ACCENT, 2.6))
    p.drawLine(QPointF(6, 26), QPointF(26, 6))


def _rect(p, s):
    p.setPen(_pen(ACCENT, 2.4))
    p.setBrush(Qt.NoBrush)
    p.drawRect(QRectF(5, 8, 22, 16))


def _ellipse(p, s):
    p.setPen(_pen(ACCENT, 2.4))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QRectF(4, 7, 24, 18))


def _freehand(p, s):
    path = QPainterPath(QPointF(4, 22))
    path.cubicTo(QPointF(10, 2), QPointF(14, 30), QPointF(20, 12))
    path.cubicTo(QPointF(23, 5), QPointF(27, 12), QPointF(28, 18))
    p.setPen(_pen(ACCENT, 2.4))
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)


def _highlight(p, s):
    p.fillRect(QRectF(4, 11, 24, 10), QColor(255, 235, 59, 220))
    p.setPen(_pen(INK, 1.6))
    p.drawLine(QPointF(6, 16), QPointF(26, 16))
    p.drawLine(QPointF(6, 26), QPointF(20, 26))
    p.drawLine(QPointF(6, 6), QPointF(22, 6))


def _note(p, s):
    p.setPen(_pen(QColor("#9e7d00"), 1.6))
    p.setBrush(QColor("#ffe066"))
    poly = QPolygonF([QPointF(6, 5), QPointF(26, 5), QPointF(26, 20), QPointF(19, 27), QPointF(6, 27)])
    p.drawPolygon(poly)
    p.drawLine(QPointF(10, 11), QPointF(22, 11))
    p.drawLine(QPointF(10, 16), QPointF(20, 16))


def _image(p, s):
    p.setPen(_pen(INK, 1.8))
    p.setBrush(QColor("#e3f2fd"))
    p.drawRect(QRectF(4, 6, 24, 20))
    p.setBrush(QColor("#43a047"))
    p.setPen(Qt.NoPen)
    p.drawPolygon(QPolygonF([QPointF(6, 24), QPointF(14, 14), QPointF(19, 20), QPointF(22, 17), QPointF(27, 24)]))
    p.setBrush(QColor("#fb8c00"))
    p.drawEllipse(QRectF(19, 9, 5, 5))


def _eraser(p, s):
    p.save()
    p.translate(16, 16)
    p.rotate(-40)
    p.setPen(_pen(INK, 1.6))
    p.setBrush(QColor("#f48fb1"))
    p.drawRoundedRect(QRectF(-11, -6, 14, 12), 2, 2)
    p.setBrush(QColor("white"))
    p.drawRoundedRect(QRectF(3, -6, 9, 12), 2, 2)
    p.restore()


def _curve_arrow(p, s, flip=False):
    p.save()
    if flip:
        p.translate(s, 0)
        p.scale(-1, 1)
    path = QPainterPath(QPointF(25, 24))
    path.cubicTo(QPointF(27, 10), QPointF(14, 6), QPointF(8, 14))
    p.setPen(_pen(INK, 2.4))
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)
    _arrow_head(p, QPointF(12, 9), QPointF(7, 16), 8)
    p.restore()


def _zoom(p, s, plus=True):
    p.setPen(_pen(INK, 2.4))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QRectF(5, 5, 16, 16))
    p.drawLine(QPointF(19, 19), QPointF(27, 27))
    p.drawLine(QPointF(9, 13), QPointF(17, 13))
    if plus:
        p.drawLine(QPointF(13, 9), QPointF(13, 17))


def _page(p, x=8, y=4, w=17, h=23, fill="white"):
    p.setPen(_pen(INK, 1.6))
    p.setBrush(QColor(fill))
    p.drawRect(QRectF(x, y, w, h))


def _open(p, s):
    p.setPen(_pen(QColor("#b26a00"), 1.6))
    p.setBrush(QColor("#ffca28"))
    p.drawPolygon(QPolygonF([QPointF(3, 8), QPointF(12, 8), QPointF(14, 11), QPointF(28, 11),
                             QPointF(28, 26), QPointF(3, 26)]))


def _save(p, s):
    p.setPen(_pen(QColor("#1565c0"), 1.6))
    p.setBrush(QColor("#42a5f5"))
    p.drawRoundedRect(QRectF(5, 5, 22, 22), 2, 2)
    p.setBrush(QColor("white"))
    p.drawRect(QRectF(10, 5, 12, 8))
    p.drawRect(QRectF(9, 17, 14, 10))


def _merge(p, s):
    _page(p, 3, 3, 12, 16)
    _page(p, 17, 3, 12, 16)
    p.setPen(_pen(ACCENT, 2.2))
    p.drawLine(QPointF(9, 21), QPointF(14, 27))
    p.drawLine(QPointF(23, 21), QPointF(18, 27))


def _rotate(p, s, left=False):
    p.save()
    if left:
        p.translate(s, 0)
        p.scale(-1, 1)
    p.setPen(_pen(INK, 2.4))
    p.setBrush(Qt.NoBrush)
    p.drawArc(QRectF(6, 6, 20, 20), 120 * 16, -270 * 16)
    _arrow_head(p, QPointF(9, 22), QPointF(6, 15), 8)
    p.restore()


def _trash(p, s):
    p.setPen(_pen(INK, 1.8))
    p.setBrush(QColor("#ef9a9a"))
    p.drawRect(QRectF(9, 10, 14, 17))
    p.drawLine(QPointF(6, 9), QPointF(26, 9))
    p.drawLine(QPointF(13, 6), QPointF(19, 6))


def _plug(p, s):
    p.setPen(_pen(QColor("#6d4c41"), 2.2))
    p.setBrush(QColor("#d7a86e"))
    p.drawRoundedRect(QRectF(8, 10, 16, 11), 3, 3)
    p.drawLine(QPointF(12, 10), QPointF(12, 4))
    p.drawLine(QPointF(20, 10), QPointF(20, 4))
    p.drawLine(QPointF(16, 21), QPointF(16, 28))


def _app(p, s):
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#d32f2f"))
    p.drawRoundedRect(QRectF(1, 1, s - 2, s - 2), s * 0.2, s * 0.2)
    p.setBrush(QColor("white"))
    p.drawRect(QRectF(s * 0.27, s * 0.18, s * 0.46, s * 0.62))
    p.setPen(_pen(QColor("#d32f2f"), max(1.0, s * 0.05)))
    for i in range(3):
        y = s * (0.32 + i * 0.12)
        p.drawLine(QPointF(s * 0.35, y), QPointF(s * 0.65, y))


DRAWERS = {
    "select": _select, "hand": _hand, "text": _text, "arrow": _arrow, "line": _line, "rect": _rect,
    "ellipse": _ellipse, "freehand": _freehand, "highlight": _highlight, "note": _note, "image": _image,
    "eraser": _eraser, "undo": _curve_arrow, "redo": lambda p, s: _curve_arrow(p, s, True),
    "zoom_in": _zoom, "zoom_out": lambda p, s: _zoom(p, s, False), "open": _open, "save": _save,
    "merge": _merge, "rotate_right": _rotate, "rotate_left": lambda p, s: _rotate(p, s, True),
    "delete": _trash, "mcp": _plug, "app": _app,
}


@lru_cache(maxsize=None)
def icon(name: str) -> QIcon:
    ic = QIcon()
    for size in (32, 64):
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(size / 32, size / 32)
        DRAWERS[name](p, 32)
        p.end()
        ic.addPixmap(pm)
    return ic


def app_pixmap(size: int) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    _app(p, size)
    p.end()
    return pm


def color_swatch(c: QColor | None, size: int = 20) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor("#555"), 1))
    if c is None:
        p.setBrush(QColor("white"))
        p.drawRect(1, 1, size - 3, size - 3)
        p.setPen(QPen(QColor("#e53935"), 2))
        p.drawLine(2, size - 2, size - 2, 2)
    else:
        p.setBrush(QBrush(c))
        p.drawRect(1, 1, size - 3, size - 3)
    p.end()
    return QIcon(pm)
