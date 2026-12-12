"""Icônes dessinées en code (aucun fichier externe), style trait fin arrondi."""
from __future__ import annotations

import math
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                           QPolygonF)

INK = QColor("#374151")
RED = QColor("#ef4444")
ORANGE = QColor("#f59e0b")
BLUE = QColor("#2563eb")
VIOLET = QColor("#8b5cf6")
GREEN = QColor("#16a34a")
ACCENT = QColor("#4f46e5")


def _pen(c=INK, w=2.0):
    p = QPen(c, w)
    p.setCapStyle(Qt.RoundCap)
    p.setJoinStyle(Qt.RoundJoin)
    return p


def _head(p: QPainter, a: QPointF, b: QPointF, size=7, color=INK):
    ang = math.atan2(b.y() - a.y(), b.x() - a.x())
    pts = [b, QPointF(b.x() - size * math.cos(ang - 0.5), b.y() - size * math.sin(ang - 0.5)),
           QPointF(b.x() - size * math.cos(ang + 0.5), b.y() - size * math.sin(ang + 0.5))]
    p.setBrush(color)
    p.setPen(_pen(color, 1.2))
    p.drawPolygon(QPolygonF(pts))
    p.setBrush(Qt.NoBrush)


def _text(p, s, txt, size=13, color=INK, bold=True, rect=None, family="Segoe UI"):
    f = QFont(family)
    f.setPixelSize(size)
    f.setBold(bold)
    p.setFont(f)
    p.setPen(color)
    p.drawText(rect or QRectF(0, 0, s, s), Qt.AlignCenter, txt)


# --------------------------------------------------------------------------- outils
def _select(p, s):
    poly = QPolygonF([QPointF(9, 5), QPointF(9, 24), QPointF(13.5, 19.5), QPointF(17, 27), QPointF(20, 25.7),
                      QPointF(16.6, 18.5), QPointF(23, 18.5)])
    p.setPen(_pen(INK, 1.7))
    p.setBrush(QColor("white"))
    p.drawPolygon(poly)


def _hand(p, s):
    p.setPen(_pen(INK, 1.9))
    p.setBrush(QColor("white"))
    path = QPainterPath(QPointF(10, 17))
    path.lineTo(10, 9)
    path.quadTo(10, 7, 12, 7)
    path.quadTo(14, 7, 14, 9)
    path.lineTo(14, 15)
    path.lineTo(14, 6.5)
    path.quadTo(14, 4.5, 16, 4.5)
    path.quadTo(18, 4.5, 18, 6.5)
    path.lineTo(18, 15)
    path.lineTo(18, 8)
    path.quadTo(18, 6, 20, 6)
    path.quadTo(22, 6, 22, 8)
    path.lineTo(22, 19)
    path.quadTo(22, 27, 15.5, 27)
    path.quadTo(11, 27, 8.5, 22)
    path.lineTo(6, 17.5)
    path.quadTo(5.5, 15, 8, 15.5)
    path.lineTo(10, 17)
    p.drawPath(path)


def _textool(p, s):
    p.setPen(_pen(INK, 2.4))
    p.drawLine(QPointF(8, 8), QPointF(24, 8))
    p.drawLine(QPointF(16, 8), QPointF(16, 25))
    p.setPen(_pen(INK, 1.6))
    p.drawLine(QPointF(12.5, 25), QPointF(19.5, 25))


def _arrow(p, s):
    p.setPen(_pen(RED, 2.4))
    p.drawLine(QPointF(7, 25), QPointF(22, 10))
    _head(p, QPointF(7, 25), QPointF(25.5, 6.5), 9, RED)


def _line(p, s):
    p.setPen(_pen(RED, 2.4))
    p.drawLine(QPointF(7, 25), QPointF(25, 7))


def _rect(p, s):
    p.setPen(_pen(RED, 2.2))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(6, 9, 20, 15), 2, 2)


def _ellipse(p, s):
    p.setPen(_pen(RED, 2.2))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QRectF(5, 8, 22, 16))


def _freehand(p, s):
    path = QPainterPath(QPointF(5, 21))
    path.cubicTo(QPointF(9, 6), QPointF(13, 28), QPointF(18, 13))
    path.cubicTo(QPointF(21, 5), QPointF(26, 10), QPointF(27, 17))
    p.setPen(_pen(RED, 2.3))
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)


def _highlight(p, s):
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(253, 224, 71, 230))
    p.drawRoundedRect(QRectF(5, 11, 22, 10), 2, 2)
    p.setPen(_pen(INK, 1.7))
    p.drawLine(QPointF(8, 16), QPointF(24, 16))
    p.setPen(_pen(QColor("#9ca3af"), 1.7))
    p.drawLine(QPointF(8, 6.5), QPointF(20, 6.5))
    p.drawLine(QPointF(8, 25.5), QPointF(17, 25.5))


def _note(p, s):
    p.setPen(_pen(QColor("#a16207"), 1.5))
    p.setBrush(QColor("#fde68a"))
    poly = QPolygonF([QPointF(6, 6), QPointF(26, 6), QPointF(26, 20), QPointF(20, 26), QPointF(6, 26)])
    p.drawPolygon(poly)
    p.drawLine(QPointF(10, 12), QPointF(22, 12))
    p.drawLine(QPointF(10, 17), QPointF(18, 17))


def _image(p, s):
    p.setPen(_pen(INK, 1.7))
    p.setBrush(QColor("#eff6ff"))
    p.drawRoundedRect(QRectF(5, 7, 22, 18), 2.5, 2.5)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#22c55e"))
    p.drawPolygon(QPolygonF([QPointF(7, 23.5), QPointF(13.5, 15), QPointF(18, 20), QPointF(21, 17),
                             QPointF(25.5, 23.5)]))
    p.setBrush(QColor("#f59e0b"))
    p.drawEllipse(QRectF(19, 10, 4.5, 4.5))


def _eraser(p, s):
    p.save()
    p.translate(16, 16)
    p.rotate(-40)
    p.setPen(_pen(INK, 1.5))
    p.setBrush(QColor("#fda4af"))
    p.drawRoundedRect(QRectF(-11, -6, 14, 12), 2, 2)
    p.setBrush(QColor("white"))
    p.drawRoundedRect(QRectF(3, -6, 9, 12), 2, 2)
    p.restore()
    p.setPen(_pen(QColor("#9ca3af"), 1.4))
    p.drawLine(QPointF(14, 27), QPointF(27, 27))


# --------------------------------------------------------------------------- correction
def _strike(p, s):
    _text(p, s, "abc", 14, INK, True)
    p.setPen(_pen(RED, 2.4))
    p.drawLine(QPointF(4, 17), QPointF(28, 15))


def _replace(p, s):
    _text(p, s, "ab", 12, INK, True, QRectF(0, 0, s, 16))
    p.setPen(_pen(ORANGE, 2.2))
    p.drawLine(QPointF(7, 8.5), QPointF(25, 8.5))
    p.setPen(_pen(ORANGE, 1.8))
    path = QPainterPath(QPointF(9, 18))
    path.quadTo(9, 25, 16, 25)
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)
    _head(p, QPointF(14, 25), QPointF(19, 25), 5, ORANGE)
    _text(p, s, "xy", 10, ORANGE, True, QRectF(18, 18, 14, 13))


def _insert(p, s):
    p.setPen(_pen(QColor("#9ca3af"), 1.8))
    p.drawLine(QPointF(5, 22), QPointF(13, 22))
    p.drawLine(QPointF(19, 22), QPointF(27, 22))
    p.setPen(_pen(BLUE, 2.4))
    p.drawLine(QPointF(10, 27), QPointF(16, 17))
    p.drawLine(QPointF(16, 17), QPointF(22, 27))
    _text(p, s, "+", 15, BLUE, True, QRectF(9, 1, 14, 14))


def _comment(p, s):
    p.setPen(_pen(VIOLET, 1.8))
    p.setBrush(QColor("#ede9fe"))
    path = QPainterPath()
    path.addRoundedRect(QRectF(4, 5, 24, 17), 4, 4)
    tail = QPainterPath(QPointF(10, 21))
    tail.lineTo(9, 27.5)
    tail.lineTo(16, 21.5)
    p.drawPath(path.united(tail))
    p.setPen(_pen(VIOLET, 1.6))
    p.drawLine(QPointF(9, 11), QPointF(23, 11))
    p.drawLine(QPointF(9, 16), QPointF(19, 16))


# --------------------------------------------------------------------------- actions
def _curve_arrow(p, s, flip=False):
    p.save()
    if flip:
        p.translate(s, 0)
        p.scale(-1, 1)
    path = QPainterPath(QPointF(25, 23))
    path.cubicTo(QPointF(26, 10), QPointF(14, 7), QPointF(8.5, 14))
    p.setPen(_pen(INK, 2.1))
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)
    _head(p, QPointF(12, 9.5), QPointF(7, 16), 7.5)
    p.restore()


def _zoom(p, s, plus=True):
    p.setPen(_pen(INK, 2.0))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QRectF(5, 5, 16, 16))
    p.drawLine(QPointF(19, 19), QPointF(26.5, 26.5))
    p.drawLine(QPointF(9.5, 13), QPointF(16.5, 13))
    if plus:
        p.drawLine(QPointF(13, 9.5), QPointF(13, 16.5))


def _doc(p, x=8, y=4, w=17, h=23, fill="white", pen=INK):
    p.setPen(_pen(pen, 1.6))
    p.setBrush(QColor(fill))
    fold = 5
    poly = QPolygonF([QPointF(x, y), QPointF(x + w - fold, y), QPointF(x + w, y + fold), QPointF(x + w, y + h),
                      QPointF(x, y + h)])
    p.drawPolygon(poly)


def _open(p, s):
    p.setPen(_pen(QColor("#b45309"), 1.5))
    p.setBrush(QColor("#fbbf24"))
    p.drawPolygon(QPolygonF([QPointF(3, 8), QPointF(12, 8), QPointF(14.5, 11), QPointF(28, 11),
                             QPointF(28, 26), QPointF(3, 26)]))
    p.setBrush(QColor("#fcd34d"))
    p.drawPolygon(QPolygonF([QPointF(3, 26), QPointF(7, 15), QPointF(30, 15), QPointF(28, 26)]))


def _save(p, s):
    p.setPen(_pen(ACCENT, 1.6))
    p.setBrush(QColor("#c7d2fe"))
    p.drawRoundedRect(QRectF(5, 5, 22, 22), 3, 3)
    p.setBrush(QColor("white"))
    p.drawRect(QRectF(10, 5, 12, 7.5))
    p.drawRoundedRect(QRectF(9, 16.5, 14, 10.5), 1.5, 1.5)


def _merge(p, s):
    _doc(p, 3, 3, 12, 16)
    _doc(p, 17, 3, 12, 16)
    p.setPen(_pen(ACCENT, 2.1))
    p.drawLine(QPointF(9, 21), QPointF(15, 27.5))
    p.drawLine(QPointF(23, 21), QPointF(17, 27.5))


def _rotate(p, s, left=False):
    p.save()
    if left:
        p.translate(s, 0)
        p.scale(-1, 1)
    p.setPen(_pen(INK, 2.1))
    p.setBrush(Qt.NoBrush)
    p.drawArc(QRectF(6, 6, 20, 20), 120 * 16, -270 * 16)
    _head(p, QPointF(9, 22), QPointF(6, 15), 7)
    p.restore()


def _trash(p, s):
    p.setPen(_pen(INK, 1.7))
    p.setBrush(QColor("#fecaca"))
    p.drawRoundedRect(QRectF(9, 10, 14, 17), 2, 2)
    p.drawLine(QPointF(6, 9), QPointF(26, 9))
    p.drawLine(QPointF(13, 5.5), QPointF(19, 5.5))
    p.drawLine(QPointF(13.5, 14), QPointF(13.5, 23))
    p.drawLine(QPointF(18.5, 14), QPointF(18.5, 23))


def _plug(p, s):
    p.setPen(_pen(ACCENT, 2.0))
    p.setBrush(QColor("#e0e7ff"))
    p.drawRoundedRect(QRectF(8, 10, 16, 11), 3, 3)
    p.drawLine(QPointF(12, 10), QPointF(12, 4.5))
    p.drawLine(QPointF(20, 10), QPointF(20, 4.5))
    p.drawLine(QPointF(16, 21), QPointF(16, 28))


def _export(p, s):
    _image(p, s)
    p.setPen(_pen(ACCENT, 2.3))
    p.drawLine(QPointF(22, 30), QPointF(22, 21))
    _head(p, QPointF(22, 26), QPointF(22, 18.5), 7, ACCENT)


def _review(p, s):
    p.setPen(_pen(INK, 1.6))
    p.setBrush(QColor("white"))
    p.drawRoundedRect(QRectF(6, 6, 20, 22), 2.5, 2.5)
    p.setBrush(QColor("#e0e7ff"))
    p.drawRoundedRect(QRectF(11, 3.5, 10, 5), 1.5, 1.5)
    p.setPen(_pen(RED, 1.8))
    p.drawLine(QPointF(10, 14), QPointF(22, 14))
    p.setPen(_pen(GREEN, 2.2))
    p.drawLine(QPointF(10, 21), QPointF(13, 24))
    p.drawLine(QPointF(13, 24), QPointF(19, 18))


def _pages(p, s):
    _doc(p, 11, 3, 15, 20, "#e5e7eb")
    _doc(p, 6, 8, 15, 20)


def _images_pdf(p, s):
    _doc(p, 9, 4, 18, 24)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#22c55e"))
    p.drawPolygon(QPolygonF([QPointF(12, 22), QPointF(16, 15), QPointF(19, 19), QPointF(21, 17), QPointF(24, 22)]))
    p.setBrush(QColor("#f59e0b"))
    p.drawEllipse(QRectF(19.5, 9, 4, 4))


def _app(p, s):
    g = QLinearGradient(0, 0, s, s)
    g.setColorAt(0, QColor("#6366f1"))
    g.setColorAt(1, QColor("#a855f7"))
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(g))
    p.drawRoundedRect(QRectF(1, 1, s - 2, s - 2), s * 0.24, s * 0.24)
    p.setBrush(QColor("white"))
    x, y, w, h, fold = s * 0.27, s * 0.18, s * 0.46, s * 0.62, s * 0.14
    p.drawPolygon(QPolygonF([QPointF(x, y), QPointF(x + w - fold, y), QPointF(x + w, y + fold),
                             QPointF(x + w, y + h), QPointF(x, y + h)]))
    p.setPen(_pen(QColor("#6366f1"), max(1.0, s * 0.045)))
    for i in range(3):
        yy = s * (0.40 + i * 0.11)
        p.drawLine(QPointF(s * 0.35, yy), QPointF(s * (0.65 if i < 2 else 0.55), yy))
    p.setPen(_pen(QColor("#ef4444"), max(1.2, s * 0.06)))
    p.drawLine(QPointF(s * 0.33, s * 0.62), QPointF(s * 0.70, s * 0.36))


# --------------------------------------------------------------------------- 2.0
def _signature(p, s):
    p.setPen(_pen(BLUE, 2))
    path = QPainterPath(QPointF(4, 21))
    path.cubicTo(QPointF(7, 8), QPointF(11, 8), QPointF(10, 18))
    path.cubicTo(QPointF(9, 26), QPointF(15, 12), QPointF(17, 16))
    path.cubicTo(QPointF(19, 20), QPointF(21, 13), QPointF(24, 15))
    p.drawPath(path)
    p.setPen(_pen(INK, 1.4))
    p.drawLine(QPointF(4, 26.5), QPointF(28, 26.5))
    p.setPen(_pen(ORANGE, 2.2))
    p.drawLine(QPointF(22, 10), QPointF(28.5, 3.5))


def _redact(p, s):
    _doc(p)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#111827"))
    p.drawRoundedRect(QRectF(10, 10, 13, 4), 1, 1)
    p.drawRoundedRect(QRectF(10, 17, 9, 4), 1, 1)
    p.setPen(_pen(QColor("#9ca3af"), 1.3))
    p.drawLine(QPointF(11, 24.5), QPointF(21, 24.5))


def _link(p, s):
    p.setPen(_pen(BLUE, 2.4))
    p.setBrush(Qt.NoBrush)
    p.save()
    p.translate(16, 16)
    p.rotate(-45)
    p.drawRoundedRect(QRectF(-12, -4.5, 13, 9), 4.5, 4.5)
    p.drawRoundedRect(QRectF(-1, -4.5, 13, 9), 4.5, 4.5)
    p.restore()


def _bookmark(p, s):
    p.setPen(_pen(ACCENT, 1.6))
    p.setBrush(QColor("#c7d2fe"))
    p.drawPolygon(QPolygonF([QPointF(9, 4), QPointF(23, 4), QPointF(23, 28), QPointF(16, 22), QPointF(9, 28)]))


def _lock(p, s):
    p.setPen(_pen(INK, 2.2))
    p.setBrush(Qt.NoBrush)
    p.drawArc(QRectF(10, 4, 12, 14), 0, 180 * 16)
    p.drawLine(QPointF(10, 11), QPointF(10, 14))
    p.drawLine(QPointF(22, 11), QPointF(22, 14))
    p.setPen(_pen(QColor("#b45309"), 1.5))
    p.setBrush(QColor("#fbbf24"))
    p.drawRoundedRect(QRectF(7, 14, 18, 14), 2.5, 2.5)
    p.setPen(_pen(QColor("#78350f"), 2))
    p.drawLine(QPointF(16, 19), QPointF(16, 23))


def _compress(p, s):
    _doc(p, 9, 6, 14, 20)
    p.setPen(_pen(GREEN, 2.2))
    for y0, y1 in ((1.5, 9), (30.5, 23)):
        p.drawLine(QPointF(16, y0), QPointF(16, y1))
        d = 3 if y1 > y0 else -3
        p.drawLine(QPointF(16, y1), QPointF(13, y1 - d))
        p.drawLine(QPointF(16, y1), QPointF(19, y1 - d))


def _watermark(p, s):
    _doc(p)
    p.save()
    p.translate(16.5, 16)
    p.rotate(-45)
    _text(p, s, "W", 13, QColor(239, 68, 68, 150), True, QRectF(-10, -9, 20, 18))
    p.restore()


def _numbers(p, s):
    _doc(p)
    p.setPen(Qt.NoPen)
    p.setBrush(ACCENT)
    p.drawRoundedRect(QRectF(11.5, 19, 10, 7), 2, 2)
    _text(p, s, "1", 7, QColor("white"), True, QRectF(11.5, 19, 10, 7))
    p.setPen(_pen(QColor("#9ca3af"), 1.3))
    p.drawLine(QPointF(11, 10), QPointF(21, 10))
    p.drawLine(QPointF(11, 14), QPointF(19, 14))


def _form(p, s):
    p.setPen(_pen(INK, 1.5))
    p.setBrush(QColor("white"))
    p.drawRoundedRect(QRectF(4, 6, 24, 8), 2, 2)
    p.drawRoundedRect(QRectF(4, 18, 8, 8), 2, 2)
    p.setPen(_pen(GREEN, 2))
    p.drawLine(QPointF(5.5, 22), QPointF(7.5, 24.5))
    p.drawLine(QPointF(7.5, 24.5), QPointF(11, 19))
    p.setPen(_pen(BLUE, 1.6))
    p.drawLine(QPointF(7, 10), QPointF(17, 10))
    p.setPen(_pen(QColor("#9ca3af"), 1.4))
    p.drawLine(QPointF(15, 22), QPointF(27, 22))


def _compare(p, s):
    _doc(p, 3, 6, 13, 20)
    _doc(p, 16, 6, 13, 20, fill="#dcfce7", pen=GREEN)
    p.setPen(_pen(ORANGE, 1.8))
    p.drawLine(QPointF(6, 13), QPointF(13, 13))
    p.drawLine(QPointF(19, 13), QPointF(26, 13))


def _crop(p, s):
    p.setPen(_pen(INK, 2.2))
    p.drawLine(QPointF(9, 3), QPointF(9, 23))
    p.drawLine(QPointF(9, 23), QPointF(29, 23))
    p.drawLine(QPointF(3, 9), QPointF(23, 9))
    p.drawLine(QPointF(23, 9), QPointF(23, 29))


def _ocr(p, s):
    p.setPen(_pen(INK, 2))
    for a, b, c in (((4, 10), (4, 4), (10, 4)), ((22, 4), (28, 4), (28, 10)),
                    ((4, 22), (4, 28), (10, 28)), ((22, 28), (28, 28), (28, 22))):
        p.drawLine(QPointF(*a), QPointF(*b))
        p.drawLine(QPointF(*b), QPointF(*c))
    _text(p, s, "Aa", 11, BLUE, True)


DRAWERS = {
    "select": _select, "hand": _hand, "text": _textool, "arrow": _arrow, "line": _line, "rect": _rect,
    "ellipse": _ellipse, "freehand": _freehand, "highlight": _highlight, "note": _note, "image": _image,
    "eraser": _eraser, "strike": _strike, "replace": _replace, "insert": _insert, "comment": _comment,
    "undo": _curve_arrow, "redo": lambda p, s: _curve_arrow(p, s, True),
    "zoom_in": _zoom, "zoom_out": lambda p, s: _zoom(p, s, False), "open": _open, "save": _save,
    "merge": _merge, "rotate_right": _rotate, "rotate_left": lambda p, s: _rotate(p, s, True),
    "delete": _trash, "mcp": _plug, "app": _app, "export": _export, "review": _review, "pages": _pages,
    "images_pdf": _images_pdf, "signature": _signature, "redact": _redact, "link": _link,
    "bookmark": _bookmark, "lock": _lock, "compress": _compress, "watermark": _watermark,
    "numbers": _numbers, "form": _form, "compare": _compare, "crop": _crop, "ocr": _ocr,
}


@lru_cache(maxsize=None)
def icon(name: str) -> QIcon:
    ic = QIcon()
    for size in (32, 64):
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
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
    p.setPen(QPen(QColor("#d1d5db"), 1))
    if c is None:
        p.setBrush(QColor("white"))
        p.drawRoundedRect(QRectF(1.5, 1.5, size - 3, size - 3), 4, 4)
        p.setPen(QPen(QColor("#ef4444"), 2))
        p.drawLine(4, size - 4, size - 4, 4)
    else:
        p.setBrush(QBrush(c))
        p.drawRoundedRect(QRectF(1.5, 1.5, size - 3, size - 3), 4, 4)
    p.end()
    return QIcon(pm)


def dot(color: str, size: int = 10) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(0, 0, size, size)
    p.end()
    return pm
