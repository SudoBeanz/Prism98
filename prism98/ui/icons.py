"""Hand-drawn (QPainter) icon set, so the app needs no external image assets.

Icons are drawn on a 64x64 canvas with shaded, slightly 3D shapes in the
spirit of classic 90s 3D software palettes.
"""
from __future__ import annotations

import math
from functools import lru_cache

from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import (QIcon, QPixmap, QPainter, QColor, QPen, QBrush, QLinearGradient,
                           QRadialGradient, QPolygonF, QPainterPath, QFont)

TEAL = QColor("#45c4bb")
BLUE = QColor("#5c9be0")
ORANGE = QColor("#f0a540")
RED = QColor("#e05a4a")
GREEN = QColor("#6cc25a")
YELLOW = QColor("#f4d35e")
GREY = QColor("#c9ced6")
DARK = QColor("#1c1d20")
WHITE = QColor("#f5f7fa")


def _pen(c, w=2.5):
    p = QPen(QColor(c), w)
    p.setJoinStyle(Qt.RoundJoin)
    p.setCapStyle(Qt.RoundCap)
    return p


def _poly(*pts):
    return QPolygonF([QPointF(x, y) for x, y in pts])


def _shade(c: QColor, f: float) -> QColor:
    return c.lighter(int(100 * f)) if f >= 1 else c.darker(int(100 / max(f, 0.05)))


# ------------------------------------------------------------------ shapes
def cube(p, c=TEAL, x=10, y=8, s=44):
    top = _poly((x + s * 0.5, y), (x + s, y + s * 0.25), (x + s * 0.5, y + s * 0.5), (x, y + s * 0.25))
    left = _poly((x, y + s * 0.25), (x + s * 0.5, y + s * 0.5), (x + s * 0.5, y + s), (x, y + s * 0.75))
    right = _poly((x + s * 0.5, y + s * 0.5), (x + s, y + s * 0.25), (x + s, y + s * 0.75), (x + s * 0.5, y + s))
    p.setPen(_pen(DARK, 1.5))
    p.setBrush(_shade(c, 1.45))
    p.drawPolygon(top)
    p.setBrush(_shade(c, 1.0))
    p.drawPolygon(left)
    p.setBrush(_shade(c, 0.65))
    p.drawPolygon(right)


def sphere(p, c=TEAL, cx=32, cy=32, r=22, lines=None):
    g = QRadialGradient(cx - r * 0.35, cy - r * 0.4, r * 1.4)
    g.setColorAt(0, _shade(c, 1.9))
    g.setColorAt(0.45, c)
    g.setColorAt(1, _shade(c, 0.35))
    p.setPen(_pen(DARK, 1.5))
    p.setBrush(QBrush(g))
    p.drawEllipse(QPointF(cx, cy), r, r)
    if lines == "uv":
        p.setPen(_pen(QColor(255, 255, 255, 110), 1.2))
        p.setBrush(Qt.NoBrush)
        for k in (0.35, 0.75):
            p.drawEllipse(QPointF(cx, cy), r * k, r)
        for dy in (-0.5, 0, 0.5):
            w = r * math.sqrt(1 - dy * dy)
            p.drawEllipse(QPointF(cx, cy + dy * r), w, r * 0.12)
    elif lines == "ico":
        p.setPen(_pen(QColor(255, 255, 255, 120), 1.2))
        pts = [(cx + r * math.cos(a), cy + r * math.sin(a)) for a in [i * math.pi / 3 + 0.5 for i in range(6)]]
        inner = [(cx + r * 0.45 * math.cos(a), cy + r * 0.45 * math.sin(a)) for a in [i * math.pi / 3 for i in range(6)]]
        for i in range(6):
            p.drawLine(QPointF(*inner[i]), QPointF(*inner[(i + 1) % 6]))
            p.drawLine(QPointF(*inner[i]), QPointF(*pts[i]))
            p.drawLine(QPointF(*inner[i]), QPointF(*pts[(i - 1) % 6]))
    elif lines == "quad":
        p.setPen(_pen(QColor(255, 255, 255, 100), 1.2))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(cx, cy), r * 0.55, r)
        p.drawEllipse(QPointF(cx, cy), r, r * 0.55)


def cylinder(p, c=TEAL, cone=False, x=14, w=36, top=10, bottom=52):
    g = QLinearGradient(x, 0, x + w, 0)
    g.setColorAt(0, _shade(c, 0.7))
    g.setColorAt(0.35, _shade(c, 1.5))
    g.setColorAt(1, _shade(c, 0.45))
    p.setPen(_pen(DARK, 1.5))
    p.setBrush(QBrush(g))
    path = QPainterPath()
    eh = 6
    if cone:
        path.moveTo(x + w / 2, top)
        path.lineTo(x + w, bottom)
        path.arcTo(QRectF(x, bottom - eh, w, eh * 2), 0, -180)
        path.closeSubpath()
        p.drawPath(path)
    else:
        path.moveTo(x, top)
        path.lineTo(x, bottom)
        path.arcTo(QRectF(x, bottom - eh, w, eh * 2), 180, 180)
        path.lineTo(x + w, top)
        path.closeSubpath()
        p.drawPath(path)
        p.setBrush(_shade(c, 1.6))
        p.drawEllipse(QRectF(x, top - eh, w, eh * 2))


def arrow(p, x1, y1, x2, y2, c=WHITE, w=4, head=10):
    p.setPen(_pen(c, w))
    ang = math.atan2(y2 - y1, x2 - x1)
    bx = x2 - math.cos(ang) * head * 0.8
    by = y2 - math.sin(ang) * head * 0.8
    p.drawLine(QPointF(x1, y1), QPointF(bx, by))
    p.setBrush(c)
    p.setPen(_pen(c, 1))
    left = (x2 - head * math.cos(ang - 0.45), y2 - head * math.sin(ang - 0.45))
    right = (x2 - head * math.cos(ang + 0.45), y2 - head * math.sin(ang + 0.45))
    p.drawPolygon(_poly((x2, y2), left, right))


def text(p, s, x, y, c=WHITE, size=16, bold=True):
    f = QFont("Segoe UI", size)
    f.setBold(bold)
    f.setPixelSize(size)
    p.setFont(f)
    p.setPen(QColor(c))
    p.drawText(QRectF(x - 30, y - 20, 60, 40), Qt.AlignCenter, s)


def mountain(p, c1=QColor("#6c8a4a"), x=4, y=12, w=56, h=42, snow=True):
    path = QPainterPath()
    pts = [(x, y + h), (x + w * 0.22, y + h * 0.45), (x + w * 0.38, y + h * 0.62), (x + w * 0.6, y + h * 0.05),
           (x + w * 0.82, y + h * 0.5), (x + w, y + h)]
    path.moveTo(*pts[0])
    for q in pts[1:]:
        path.lineTo(*q)
    path.closeSubpath()
    g = QLinearGradient(0, y, 0, y + h)
    g.setColorAt(0, QColor("#8b8378"))
    g.setColorAt(0.55, QColor("#7a6a52"))
    g.setColorAt(1, c1)
    p.setPen(_pen(DARK, 1.5))
    p.setBrush(QBrush(g))
    p.drawPath(path)
    if snow:
        p.setPen(Qt.NoPen)
        p.setBrush(WHITE)
        p.drawPolygon(_poly((x + w * 0.6, y + h * 0.05), (x + w * 0.68, y + h * 0.2), (x + w * 0.62, y + h * 0.17),
                            (x + w * 0.57, y + h * 0.24), (x + w * 0.53, y + h * 0.17)))


# ------------------------------------------------------------------ icons
def _draw(name: str, p: QPainter):
    n = name
    if n == "cube":
        cube(p)
    elif n == "sphere":
        sphere(p, lines="quad")
    elif n == "uvsphere":
        sphere(p, BLUE, lines="uv")
    elif n == "icosphere":
        sphere(p, QColor("#7fb46a"), lines="ico")
    elif n == "cylinder":
        cylinder(p)
    elif n == "cone":
        cylinder(p, QColor("#e2a04a"), cone=True)
    elif n == "torus":
        g = QRadialGradient(28, 26, 30)
        g.setColorAt(0, _shade(TEAL, 1.8))
        g.setColorAt(1, _shade(TEAL, 0.45))
        path = QPainterPath()
        path.addEllipse(QRectF(5, 14, 54, 36))
        path.addEllipse(QRectF(21, 26, 22, 11))
        path.setFillRule(Qt.OddEvenFill)
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(QBrush(g))
        p.drawPath(path)
    elif n == "plane":
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(_shade(TEAL, 1.2))
        p.drawPolygon(_poly((4, 38), (26, 22), (60, 26), (38, 44)))
        p.setPen(_pen(QColor(255, 255, 255, 90), 1))
        p.drawLine(QPointF(15, 30), QPointF(49, 35))
        p.drawLine(QPointF(32, 24), QPointF(21, 41))
    elif n == "circle":
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(_shade(TEAL, 1.25))
        p.drawEllipse(QRectF(6, 20, 52, 26))
        p.setBrush(Qt.NoBrush)
        p.setPen(_pen(QColor(255, 255, 255, 120), 1.2))
        p.drawEllipse(QRectF(14, 25, 36, 16))
    elif n == "pyramid":
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(_shade(ORANGE, 1.25))
        p.drawPolygon(_poly((32, 6), (8, 48), (32, 58)))
        p.setBrush(_shade(ORANGE, 0.7))
        p.drawPolygon(_poly((32, 6), (32, 58), (56, 46)))
    elif n == "capsule":
        g = QLinearGradient(18, 0, 46, 0)
        g.setColorAt(0, _shade(BLUE, 0.7))
        g.setColorAt(0.35, _shade(BLUE, 1.6))
        g.setColorAt(1, _shade(BLUE, 0.45))
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(QBrush(g))
        p.drawRoundedRect(QRectF(18, 4, 28, 56), 14, 14)
    elif n == "select":
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(WHITE)
        p.drawPolygon(_poly((18, 6), (18, 50), (28, 40), (36, 58), (43, 55), (35, 37), (48, 37)))
    elif n == "move":
        for (dx, dy, c) in ((1, 0, RED), (-1, 0, RED), (0, 1, BLUE), (0, -1, GREEN)):
            arrow(p, 32, 32, 32 + dx * 27, 32 + dy * 27, c, 4, 12)
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(WHITE)
        p.drawEllipse(QPointF(32, 32), 5, 5)
    elif n == "rotate":
        p.setPen(_pen(GREEN, 5))
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(10, 10, 44, 44), 30 * 16, 280 * 16)
        arrow(p, 48, 18, 54, 26, GREEN, 4, 14)
        p.setPen(_pen(RED, 3))
        p.drawEllipse(QRectF(22, 22, 20, 20))
    elif n == "scale":
        p.setPen(_pen(GREY, 2, ))
        p.setBrush(QColor(80, 90, 100))
        p.drawRect(QRectF(8, 26, 30, 30))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(GREY, 2, Qt.DashLine))
        p.drawRect(QRectF(8, 8, 48, 48))
        arrow(p, 30, 34, 54, 10, ORANGE, 4, 13)
    elif n == "duplicate":
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(_shade(TEAL, 0.8))
        p.drawRoundedRect(QRectF(8, 8, 32, 32), 4, 4)
        p.setBrush(_shade(TEAL, 1.4))
        p.drawRoundedRect(QRectF(24, 24, 32, 32), 4, 4)
        text(p, "+", 40, 40, DARK, 26)
    elif n == "delete":
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(QColor("#9aa0a8"))
        p.drawRect(QRectF(16, 18, 32, 40))
        p.drawRect(QRectF(11, 11, 42, 7))
        p.drawRect(QRectF(26, 6, 12, 5))
        p.setPen(_pen(DARK, 2.5))
        for x in (24, 32, 40):
            p.drawLine(QPointF(x, 24), QPointF(x, 52))
    elif n == "rename":
        p.setPen(_pen(GREY, 2))
        p.setBrush(QColor("#2a2c30"))
        p.drawRoundedRect(QRectF(4, 20, 56, 24), 3, 3)
        text(p, "Ab", 24, 32, WHITE, 16)
        p.setPen(_pen(ORANGE, 3))
        p.drawLine(QPointF(44, 14), QPointF(44, 50))
    elif n == "group":
        p.setPen(QPen(ORANGE, 2.5, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(4, 4, 56, 56), 6, 6)
        cube(p, TEAL, 10, 22, 26)
        sphere(p, BLUE, 44, 24, 11)
    elif n == "ungroup":
        cube(p, TEAL, 4, 26, 26)
        sphere(p, BLUE, 48, 18, 11)
        p.setPen(QPen(ORANGE, 2.5, Qt.DashLine))
        p.drawLine(QPointF(8, 8), QPointF(56, 56))
    elif n == "mirror":
        p.setPen(QPen(GREY, 2, Qt.DashLine))
        p.drawLine(QPointF(32, 4), QPointF(32, 60))
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(_shade(TEAL, 1.3))
        p.drawPolygon(_poly((28, 12), (28, 52), (6, 52)))
        p.setBrush(_shade(TEAL, 0.6))
        p.drawPolygon(_poly((36, 12), (36, 52), (58, 52)))
    elif n == "align":
        p.setPen(_pen(ORANGE, 3))
        p.drawLine(QPointF(10, 4), QPointF(10, 60))
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(_shade(TEAL, 1.2))
        p.drawRect(QRectF(12, 10, 40, 12))
        p.setBrush(_shade(BLUE, 1.2))
        p.drawRect(QRectF(12, 28, 26, 12))
        p.setBrush(_shade(GREEN, 1.0))
        p.drawRect(QRectF(12, 46, 46, 12))
    elif n == "snap_grid":
        p.setPen(_pen(QColor("#7d848d"), 1.5))
        for i in range(5):
            p.drawLine(QPointF(6 + i * 13, 6), QPointF(6 + i * 13, 58))
            p.drawLine(QPointF(6, 6 + i * 13), QPointF(58, 6 + i * 13))
        _magnet(p, 32, 34)
    elif n == "record":
        p.setPen(_pen(DARK, 1.5))
        g = QRadialGradient(28, 26, 26)
        g.setColorAt(0, QColor("#ff8a7a"))
        g.setColorAt(1, QColor("#c0281a"))
        p.setBrush(QBrush(g))
        p.drawEllipse(QPointF(32, 32), 20, 20)
    elif n == "key":
        p.setPen(_pen(DARK, 2))
        p.setBrush(YELLOW)
        p.drawPolygon(_poly((32, 6), (56, 32), (32, 58), (8, 32)))
        p.setBrush(QColor(255, 255, 255, 120))
        p.setPen(Qt.NoPen)
        p.drawPolygon(_poly((32, 14), (44, 28), (32, 32), (20, 28)))
    elif n in ("play", "pause", "stop", "first", "last", "prev_frame", "next_frame", "prev_key", "next_key",
               "loop"):
        c = QColor("#dfe3e8")
        p.setPen(_pen(DARK, 1.2))
        p.setBrush(c)
        if n == "play":
            p.setBrush(QColor("#7be07b"))
            p.drawPolygon(_poly((18, 10), (54, 32), (18, 54)))
        elif n == "pause":
            p.drawRect(QRectF(16, 12, 11, 40))
            p.drawRect(QRectF(37, 12, 11, 40))
        elif n == "stop":
            p.drawRect(QRectF(14, 14, 36, 36))
        elif n in ("first", "last"):
            p.save()
            if n == "last":
                p.translate(64, 0)
                p.scale(-1, 1)
            p.drawRect(QRectF(10, 12, 7, 40))
            p.drawPolygon(_poly((54, 12), (20, 32), (54, 52)))
            p.restore()
        elif n in ("prev_frame", "next_frame"):
            p.save()
            if n == "next_frame":
                p.translate(64, 0)
                p.scale(-1, 1)
            p.drawPolygon(_poly((46, 14), (18, 32), (46, 50)))
            p.restore()
        elif n in ("prev_key", "next_key"):
            p.save()
            if n == "next_key":
                p.translate(64, 0)
                p.scale(-1, 1)
            p.drawPolygon(_poly((40, 16), (14, 32), (40, 48)))
            p.setBrush(YELLOW)
            p.drawPolygon(_poly((50, 22), (60, 32), (50, 42), (40, 32)))
            p.restore()
        else:
            p.setPen(_pen(QColor("#57d4e6"), 5))
            p.setBrush(Qt.NoBrush)
            p.drawArc(QRectF(10, 14, 44, 36), 30 * 16, 300 * 16)
            arrow(p, 50, 18, 54, 28, QColor("#57d4e6"), 3, 12)
    elif n == "graph":
        p.setPen(_pen(GREY, 1.5))
        p.drawLine(QPointF(8, 56), QPointF(58, 56))
        p.drawLine(QPointF(8, 56), QPointF(8, 6))
        path = QPainterPath()
        path.moveTo(10, 52)
        path.cubicTo(30, 52, 34, 10, 56, 10)
        p.setPen(_pen(ORANGE, 4))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
    elif n == "timeline":
        p.setPen(_pen(GREY, 2))
        p.setBrush(QColor("#2a2c30"))
        p.drawRoundedRect(QRectF(4, 14, 56, 36), 4, 4)
        for x in (16, 30, 44):
            p.setBrush(YELLOW)
            p.setPen(_pen(DARK, 1))
            p.drawPolygon(_poly((x, 24), (x + 6, 32), (x, 40), (x - 6, 32)))
        p.setPen(_pen(RED, 3))
        p.drawLine(QPointF(36, 8), QPointF(36, 56))
    elif n == "snap":
        _magnet(p, 30, 38, 1.15)
        p.setPen(_pen(YELLOW, 3))
        for x1, y1, x2, y2 in ((44, 10, 52, 4), (48, 18, 58, 16), (38, 6, 40, 0)):
            p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
    elif n == "snap_object":
        cube(p, QColor("#6c7480"), 4, 22, 34)
        p.setPen(_pen(DARK, 1))
        p.setBrush(ORANGE)
        p.drawEllipse(QPointF(21, 22), 5, 5)
        _magnet(p, 44, 22, 0.75)
    elif n == "land":
        p.setPen(_pen(GREEN, 4))
        p.drawLine(QPointF(4, 56), QPointF(60, 56))
        cube(p, TEAL, 18, 4, 28)
        arrow(p, 32, 36, 32, 54, ORANGE, 4, 11)
    elif n == "reset":
        p.setPen(_pen(TEAL, 5))
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(10, 10, 44, 44), 100 * 16, 290 * 16)
        arrow(p, 22, 8, 12, 16, TEAL, 4, 14)
        text(p, "0", 32, 33, WHITE, 18)
    elif n == "extrude":
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(_shade(TEAL, 0.7))
        p.drawPolygon(_poly((6, 44), (30, 56), (58, 44), (34, 32)))
        p.setBrush(_shade(ORANGE, 1.2))
        p.drawPolygon(_poly((14, 28), (30, 36), (50, 28), (34, 20)))
        p.setPen(QPen(ORANGE, 2, Qt.DashLine))
        p.drawLine(QPointF(14, 28), QPointF(14, 46))
        p.drawLine(QPointF(50, 28), QPointF(50, 46))
        arrow(p, 32, 26, 32, 2, ORANGE, 4, 11)
    elif n == "inset":
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(_shade(TEAL, 0.9))
        p.drawRect(QRectF(6, 6, 52, 52))
        p.setBrush(_shade(ORANGE, 1.2))
        p.drawRect(QRectF(20, 20, 24, 24))
        p.setPen(_pen(DARK, 1.2))
        for a, b in (((6, 6), (20, 20)), ((58, 6), (44, 20)), ((6, 58), (20, 44)), ((58, 58), (44, 44))):
            p.drawLine(QPointF(*a), QPointF(*b))
    elif n == "bevel":
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(_shade(TEAL, 1.0))
        p.drawPolygon(_poly((6, 58), (6, 22), (22, 6), (58, 6), (58, 58)))
        p.setBrush(_shade(ORANGE, 1.3))
        p.drawPolygon(_poly((6, 22), (22, 6), (30, 14), (14, 30)))
    elif n == "loopcut":
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(_shade(TEAL, 0.9))
        p.drawRect(QRectF(6, 12, 52, 40))
        p.setPen(_pen(YELLOW, 3.5))
        p.drawLine(QPointF(32, 6), QPointF(32, 58))
        p.setPen(_pen(DARK, 1.2))
        p.drawLine(QPointF(19, 12), QPointF(19, 52))
        p.drawLine(QPointF(45, 12), QPointF(45, 52))
    elif n == "subdivide":
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(_shade(TEAL, 1.1))
        p.drawRoundedRect(QRectF(6, 6, 52, 52), 18, 18)
        p.setPen(_pen(QColor(255, 255, 255, 150), 1.3))
        for k in (19, 32, 45):
            p.drawLine(QPointF(k, 8), QPointF(k, 56))
            p.drawLine(QPointF(8, k), QPointF(56, k))
    elif n in ("union", "difference", "intersection"):
        a = QPainterPath()
        a.addEllipse(QRectF(4, 12, 36, 36))
        b = QPainterPath()
        b.addEllipse(QRectF(24, 12, 36, 36))
        p.setPen(_pen(GREY, 1.5))
        p.setBrush(Qt.NoBrush)
        p.drawPath(a)
        p.drawPath(b)
        res = {"union": a.united(b), "difference": a.subtracted(b), "intersection": a.intersected(b)}[n]
        p.setBrush(_shade(ORANGE if n != "union" else TEAL, 1.2))
        p.setPen(_pen(DARK, 1.5))
        p.drawPath(res)
    elif n in ("vertex_mode", "edge_mode", "face_mode"):
        pts = [(12, 22), (36, 10), (54, 18), (30, 30), (12, 46), (30, 56), (54, 42)]
        p.setPen(_pen(QColor("#8a9099"), 1.5))
        if n == "face_mode":
            p.setBrush(_shade(ORANGE, 1.1))
            p.drawPolygon(_poly(pts[0], pts[1], pts[2], pts[3]))
        p.setBrush(Qt.NoBrush)
        for a, b in ((0, 1), (1, 2), (2, 3), (3, 0), (0, 4), (4, 5), (5, 3), (5, 6), (6, 2)):
            if n == "edge_mode" and (a, b) == (3, 0):
                p.setPen(_pen(ORANGE, 4))
            else:
                p.setPen(_pen(QColor("#b6bcc4"), 2))
            p.drawLine(QPointF(*pts[a]), QPointF(*pts[b]))
        if n == "vertex_mode":
            for i, q in enumerate(pts):
                p.setPen(_pen(DARK, 1))
                p.setBrush(ORANGE if i == 3 else WHITE)
                p.drawEllipse(QPointF(*q), 4.5, 4.5)
    elif n == "edit_mode":
        cube(p, QColor("#5b6470"), 8, 8, 48)
        p.setPen(_pen(DARK, 1))
        for q in ((32, 8), (56, 20), (32, 32), (8, 20), (8, 44), (32, 56), (56, 44)):
            p.setBrush(ORANGE)
            p.drawEllipse(QPointF(*q), 4, 4)
    elif n == "object_mode":
        cube(p, TEAL, 8, 8, 48)
    elif n == "terrain":
        mountain(p)
    elif n == "water":
        p.setPen(Qt.NoPen)
        g = QLinearGradient(0, 20, 0, 60)
        g.setColorAt(0, QColor("#4aa3c9"))
        g.setColorAt(1, QColor("#1b4f78"))
        p.setBrush(QBrush(g))
        p.drawRoundedRect(QRectF(4, 22, 56, 36), 4, 4)
        p.setPen(_pen(WHITE, 2.5))
        for y in (32, 42, 52):
            path = QPainterPath()
            path.moveTo(8, y)
            for i in range(4):
                path.quadTo(14 + i * 12, y - 6, 20 + i * 12, y)
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
    elif n == "sky":
        g = QLinearGradient(0, 0, 0, 64)
        g.setColorAt(0, QColor("#2d63b5"))
        g.setColorAt(1, QColor("#b9d7f0"))
        p.setPen(_pen(DARK, 1.2))
        p.setBrush(QBrush(g))
        p.drawRoundedRect(QRectF(3, 3, 58, 58), 6, 6)
        _sun(p, 22, 22, 8, rays=False)
        p.setPen(Qt.NoPen)
        p.setBrush(WHITE)
        for cx, cy, r in ((34, 42, 9), (44, 38, 11), (54, 43, 8), (40, 46, 8)):
            p.drawEllipse(QPointF(cx, cy), r, r * 0.8)
    elif n == "point_light":
        g = QRadialGradient(32, 26, 20)
        g.setColorAt(0, QColor("#fff8d0"))
        g.setColorAt(1, YELLOW)
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(QBrush(g))
        p.drawEllipse(QPointF(32, 26), 17, 17)
        p.setBrush(QColor("#8d939c"))
        p.drawRect(QRectF(25, 41, 14, 14))
        p.setPen(_pen(YELLOW, 2))
        for a in range(0, 360, 45):
            r = math.radians(a)
            p.drawLine(QPointF(32 + 21 * math.cos(r), 26 + 21 * math.sin(r)),
                       QPointF(32 + 27 * math.cos(r), 26 + 27 * math.sin(r)))
    elif n == "sun_light":
        _sun(p, 32, 32, 14)
    elif n == "spot_light":
        p.setPen(Qt.NoPen)
        g = QLinearGradient(0, 14, 0, 60)
        g.setColorAt(0, QColor(255, 230, 120, 230))
        g.setColorAt(1, QColor(255, 230, 120, 30))
        p.setBrush(QBrush(g))
        p.drawPolygon(_poly((26, 16), (38, 16), (60, 60), (4, 60)))
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(QColor("#8d939c"))
        p.drawRoundedRect(QRectF(20, 2, 24, 16), 3, 3)
    elif n == "area_light":
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(QColor("#fff2b0"))
        p.drawPolygon(_poly((8, 10), (50, 4), (56, 22), (14, 28)))
        p.setPen(_pen(YELLOW, 2))
        for x in (16, 30, 44):
            p.drawLine(QPointF(x, 30), QPointF(x - 2, 56))
    elif n == "camera":
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(QColor("#5d6670"))
        p.drawRoundedRect(QRectF(4, 20, 38, 28), 4, 4)
        p.setBrush(QColor("#3c434b"))
        p.drawPolygon(_poly((42, 28), (60, 18), (60, 50), (42, 40)))
        p.setBrush(QColor("#8fd3ff"))
        p.drawEllipse(QPointF(18, 34), 7, 7)
        p.setBrush(QColor("#5d6670"))
        p.drawEllipse(QPointF(14, 13), 7, 7)
        p.drawEllipse(QPointF(31, 13), 7, 7)
    elif n == "render":
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(QColor("#2d63b5"))
        p.drawRect(QRectF(4, 8, 56, 44))
        mountain(p, x=6, y=24, w=52, h=28, snow=True)
        _sun(p, 46, 18, 5, rays=False)
        p.setPen(_pen(GREY, 3))
        p.setBrush(Qt.NoBrush)
        p.drawRect(QRectF(4, 8, 56, 44))
        p.setPen(_pen(ORANGE, 3))
        p.drawLine(QPointF(4, 58), QPointF(40, 58))
    elif n == "render_settings":
        _draw("render", p)
        _gear(p, 48, 48, 12)
    elif n == "material":
        sphere(p, QColor("#c46b38"))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 170))
        p.drawEllipse(QPointF(24, 22), 6, 4)
    elif n == "new":
        _page(p)
        text(p, "+", 42, 44, TEAL, 30)
    elif n == "open":
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(QColor("#d9a54a"))
        p.drawPolygon(_poly((4, 16), (22, 16), (28, 22), (54, 22), (54, 54), (4, 54)))
        p.setBrush(QColor("#f2c86a"))
        p.drawPolygon(_poly((10, 30), (60, 30), (54, 54), (4, 54)))
    elif n == "save":
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(QColor("#4f7bbd"))
        p.drawRoundedRect(QRectF(6, 6, 52, 52), 4, 4)
        p.setBrush(QColor("#e8ecf1"))
        p.drawRect(QRectF(16, 6, 30, 18))
        p.setBrush(QColor("#2c3e5c"))
        p.drawRect(QRectF(36, 9, 6, 12))
        p.setBrush(QColor("#dfe6ef"))
        p.drawRect(QRectF(14, 34, 36, 24))
    elif n == "undo":
        _curved_arrow(p, flip=False)
    elif n == "redo":
        _curved_arrow(p, flip=True)
    elif n == "search":
        p.setPen(_pen(GREY, 5))
        p.setBrush(QColor(80, 150, 200, 90))
        p.drawEllipse(QPointF(26, 26), 16, 16)
        p.setPen(_pen(ORANGE, 7))
        p.drawLine(QPointF(38, 38), QPointF(56, 56))
    elif n == "help":
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(BLUE)
        p.drawEllipse(QPointF(32, 32), 27, 27)
        text(p, "?", 32, 32, WHITE, 36)
    elif n == "frame":
        _brackets(p)
        sphere(p, TEAL, 32, 32, 11)
    elif n == "frame_all":
        _brackets(p)
        cube(p, TEAL, 14, 18, 18)
        sphere(p, BLUE, 42, 40, 8)
        sphere(p, ORANGE, 42, 22, 6)
    elif n == "wire":
        p.setPen(_pen(GREY, 1.6))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(32, 32), 24, 24)
        p.drawEllipse(QPointF(32, 32), 11, 24)
        p.drawEllipse(QPointF(32, 32), 24, 9)
        p.drawLine(QPointF(32, 8), QPointF(32, 56))
    elif n == "solid":
        sphere(p, QColor("#b0b5bc"))
    elif n == "matpreview":
        sphere(p, QColor("#c46b38"))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(60, 140, 200, 160))
        p.drawPie(QRectF(10, 10, 44, 44), 200 * 16, 120 * 16)
    elif n == "rendered":
        sphere(p, QColor("#c9a050"))
        _sun(p, 50, 14, 6, rays=True)
    elif n == "wire_overlay":
        sphere(p, QColor("#7c8590"))
        p.setPen(_pen(ORANGE, 1.4))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(32, 32), 10, 22)
        p.drawEllipse(QPointF(32, 32), 22, 8)
    elif n == "perspective":
        p.setPen(_pen(GREY, 2))
        p.setBrush(QColor(70, 150, 200, 80))
        p.drawPolygon(_poly((6, 14), (58, 4), (58, 60), (6, 50)))
        p.drawLine(QPointF(6, 32), QPointF(58, 32))
        p.drawLine(QPointF(32, 9), QPointF(32, 55))
    elif n == "camera_view":
        _brackets(p)
        _draw_small_camera(p)
    elif n == "grid":
        p.setPen(_pen(GREY, 1.5))
        for i in range(5):
            p.drawLine(QPointF(4 + i * 14, 8), QPointF(4 + i * 14, 56))
            p.drawLine(QPointF(4, 8 + i * 12), QPointF(60, 8 + i * 12))
    elif n == "import":
        _page(p)
        arrow(p, 56, 12, 32, 40, GREEN, 5, 14)
    elif n == "export":
        _page(p)
        arrow(p, 26, 40, 56, 10, ORANGE, 5, 14)
    elif n == "eye":
        p.setPen(_pen(GREY, 3))
        p.setBrush(QColor("#2a2c30"))
        path = QPainterPath()
        path.moveTo(4, 32)
        path.quadTo(32, 6, 60, 32)
        path.quadTo(32, 58, 4, 32)
        p.drawPath(path)
        p.setBrush(TEAL)
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(32, 32), 10, 10)
        p.setBrush(DARK)
        p.drawEllipse(QPointF(32, 32), 4, 4)
    elif n == "eye_off":
        _draw("eye", p)
        p.setPen(_pen(RED, 4))
        p.drawLine(QPointF(10, 54), QPointF(54, 10))
    elif n == "lock":
        p.setPen(_pen(GREY, 5))
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(18, 6, 28, 32), 0, 180 * 16)
        p.drawLine(QPointF(18, 22), QPointF(18, 28))
        p.drawLine(QPointF(46, 22), QPointF(46, 28))
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(ORANGE)
        p.drawRoundedRect(QRectF(12, 28, 40, 30), 4, 4)
    elif n == "unlock":
        p.setPen(_pen(QColor("#6e747c"), 5))
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(30, 2, 26, 30), 0, 180 * 16)
        p.drawLine(QPointF(56, 17), QPointF(56, 26))
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(QColor("#555b63"))
        p.drawRoundedRect(QRectF(8, 28, 40, 30), 4, 4)
    elif n == "collection":
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(QColor("#c9cfd6"))
        p.drawPolygon(_poly((4, 14), (24, 14), (30, 20), (60, 20), (60, 54), (4, 54)))
        p.setBrush(QColor("#e3e8ed"))
        p.drawRect(QRectF(4, 24, 56, 30))
    elif n == "group_obj":
        p.setPen(_pen(ORANGE, 3))
        p.drawLine(QPointF(32, 6), QPointF(32, 58))
        p.drawLine(QPointF(6, 32), QPointF(58, 32))
        p.drawLine(QPointF(14, 50), QPointF(50, 14))
    elif n == "settings":
        _gear(p, 32, 32, 24)
    elif n == "history":
        p.setPen(_pen(GREY, 3))
        p.setBrush(QColor("#2a2c30"))
        p.drawEllipse(QPointF(32, 32), 25, 25)
        p.setPen(_pen(TEAL, 4))
        p.drawLine(QPointF(32, 32), QPointF(32, 15))
        p.drawLine(QPointF(32, 32), QPointF(45, 38))
    elif n == "flip":
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(_shade(TEAL, 1.0))
        p.drawPolygon(_poly((6, 40), (32, 52), (58, 40), (32, 28)))
        arrow(p, 32, 40, 32, 6, ORANGE, 4, 11)
        arrow(p, 44, 12, 44, 30, BLUE, 3, 9)
    elif n == "merge":
        for x, y in ((10, 12), (54, 12), (10, 52), (54, 52)):
            arrow(p, x, y, 32 + (x - 32) * 0.3, 32 + (y - 32) * 0.3, GREY, 3, 9)
        p.setPen(_pen(DARK, 1))
        p.setBrush(ORANGE)
        p.drawEllipse(QPointF(32, 32), 6, 6)
    elif n == "make_face":
        p.setPen(_pen(DARK, 1.5))
        p.setBrush(_shade(ORANGE, 1.1))
        p.drawPolygon(_poly((8, 12), (56, 8), (52, 54), (12, 50)))
        for q in ((8, 12), (56, 8), (52, 54), (12, 50)):
            p.setBrush(WHITE)
            p.drawEllipse(QPointF(*q), 4.5, 4.5)
    elif n == "smooth":
        sphere(p, QColor("#aab3bd"))
    elif n == "flat":
        p.setPen(_pen(DARK, 1.5))
        pts = [(32, 6), (54, 18), (54, 46), (32, 58), (10, 46), (10, 18)]
        shades = [1.5, 1.1, 0.7, 0.55, 0.85, 1.25]
        for i in range(6):
            p.setBrush(_shade(QColor("#9aa4ae"), shades[i]))
            p.drawPolygon(_poly((32, 32), pts[i], pts[(i + 1) % 6]))
    elif n == "convert":
        mountain(p, x=2, y=4, w=34, h=28)
        arrow(p, 24, 40, 40, 52, ORANGE, 4, 10)
        cube(p, TEAL, 38, 30, 24)
    else:
        p.setPen(_pen(GREY, 2))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(8, 8, 48, 48), 6, 6)
        text(p, name[:2].upper(), 32, 32, WHITE, 18)


def _sun(p, cx, cy, r, rays=True):
    if rays:
        p.setPen(_pen(ORANGE, 3))
        for a in range(0, 360, 45):
            t = math.radians(a)
            p.drawLine(QPointF(cx + (r + 4) * math.cos(t), cy + (r + 4) * math.sin(t)),
                       QPointF(cx + (r + 11) * math.cos(t), cy + (r + 11) * math.sin(t)))
    g = QRadialGradient(cx - r * 0.3, cy - r * 0.3, r * 1.3)
    g.setColorAt(0, QColor("#fffbe0"))
    g.setColorAt(1, QColor("#f5b52e"))
    p.setPen(_pen(QColor("#a86f10"), 1.2))
    p.setBrush(QBrush(g))
    p.drawEllipse(QPointF(cx, cy), r, r)


def _magnet(p, cx, cy, s=1.0):
    p.save()
    p.translate(cx, cy)
    p.scale(s, s)
    p.setPen(_pen(RED, 9))
    p.setBrush(Qt.NoBrush)
    p.drawArc(QRectF(-14, -14, 28, 28), 180 * 16, 180 * 16)
    p.drawLine(QPointF(-14, 0), QPointF(-14, -12))
    p.drawLine(QPointF(14, 0), QPointF(14, -12))
    p.setPen(_pen(WHITE, 9))
    p.drawLine(QPointF(-14, -12), QPointF(-14, -18))
    p.drawLine(QPointF(14, -12), QPointF(14, -18))
    p.restore()


def _gear(p, cx, cy, r):
    p.setPen(_pen(DARK, 1.2))
    p.setBrush(QColor("#b9c0c8"))
    path = QPainterPath()
    n = 8
    for i in range(n * 2):
        a = i * math.pi / n
        rr = r if i % 2 == 0 else r * 0.75
        x = cx + rr * math.cos(a)
        y = cy + rr * math.sin(a)
        if i == 0:
            path.moveTo(x, y)
        else:
            path.lineTo(x, y)
    path.closeSubpath()
    hole = QPainterPath()
    hole.addEllipse(QPointF(cx, cy), r * 0.35, r * 0.35)
    p.drawPath(path.subtracted(hole))


def _page(p):
    p.setPen(_pen(DARK, 1.5))
    p.setBrush(QColor("#e6eaef"))
    p.drawPolygon(_poly((10, 4), (40, 4), (54, 18), (54, 60), (10, 60)))
    p.setBrush(QColor("#b8c0c9"))
    p.drawPolygon(_poly((40, 4), (40, 18), (54, 18)))


def _curved_arrow(p, flip):
    p.save()
    if flip:
        p.translate(64, 0)
        p.scale(-1, 1)
    p.setPen(_pen(TEAL, 6))
    p.setBrush(Qt.NoBrush)
    path = QPainterPath()
    path.moveTo(16, 26)
    path.cubicTo(30, 8, 60, 16, 54, 40)
    path.cubicTo(50, 52, 36, 56, 26, 52)
    p.drawPath(path)
    p.setPen(_pen(TEAL, 1))
    p.setBrush(TEAL)
    p.drawPolygon(_poly((6, 34), (12, 12), (26, 30)))
    p.restore()


def _brackets(p):
    p.setPen(_pen(GREY, 3.5))
    for (x, y, dx, dy) in ((6, 6, 1, 1), (58, 6, -1, 1), (6, 58, 1, -1), (58, 58, -1, -1)):
        p.drawLine(QPointF(x, y), QPointF(x + dx * 12, y))
        p.drawLine(QPointF(x, y), QPointF(x, y + dy * 12))


def _draw_small_camera(p):
    p.setPen(_pen(DARK, 1.2))
    p.setBrush(QColor("#7d8894"))
    p.drawRoundedRect(QRectF(16, 24, 22, 18), 3, 3)
    p.drawPolygon(_poly((38, 28), (48, 22), (48, 44), (38, 38)))


@lru_cache(maxsize=None)
def icon(name: str) -> QIcon:
    ic = QIcon()
    for size in (64, 32):
        pm = QPixmap(size, size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(size / 64.0, size / 64.0)
        _draw(name, p)
        p.end()
        ic.addPixmap(pm)
    return ic


def pixmap(name: str, size: int = 24) -> QPixmap:
    return icon(name).pixmap(size, size)
