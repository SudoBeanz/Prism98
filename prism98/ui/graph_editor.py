"""Graph (curve) editor: animated values over time, editable keys and Bezier handles."""
from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import Qt, QRectF, QPointF, QEvent
from PySide6.QtGui import QPainter, QColor, QPen, QFont, QPainterPath

from ..anim import editing as ed
from ..anim.evaluator import eval_channel
from ..anim.model import channel_label, parse_channel_id, target_name, DEFAULT_BEZIER
from .timeline import draw_ruler, PROP_COLORS, AXIS_COLORS, PLAYHEAD, SEL_FILL

from PySide6.QtWidgets import QWidget

CURVE_PALETTE = [QColor("#f4d35e"), QColor("#ec6fc4"), QColor("#57d4e6"), QColor("#c39bff"), QColor("#9be37c")]


class GraphEditor(QWidget):
    RULER_H = 24

    def __init__(self, app, tv, dope):
        super().__init__()
        self.app = app
        self.ac = app.anim
        self.tv = tv
        self.dope = dope
        self.v_lo, self.v_hi = -1.0, 1.0
        self.hidden_curves = set()
        self._drag = None
        self._fitted_for = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        tv.changed.connect(self.update)
        for sig in (self.ac.animChanged, self.ac.selectionChanged, self.ac.frameChanged):
            sig.connect(self.update)
        app.doc.selectionChanged.connect(self.update)

    @property
    def left(self):
        return self.dope.header_w

    # ------------------------------------------------------------ curves
    def curves(self):
        """Channels to show: those of the selected objects (or all animated ones)."""
        a = self.ac.active()
        if a is None:
            return []
        sc = self.app.doc.scene
        sel = set(self.app.doc.selection)
        mats = {sc.objects[i].material for i in sel if i in sc.objects}
        out = []
        for cid, ch in a.channels.items():
            kind, tid, prop, comp = parse_channel_id(cid)
            if ch.hidden or len(ch.keys) == 0:
                continue
            if sel and not ((kind == "object" and tid in sel) or (kind == "material" and tid in mats)):
                continue
            out.append(ch)
        return out

    def color_of(self, ch, i):
        kind, tid, prop, comp = ch.parts
        if prop in ("position", "rotation", "scale"):
            return AXIS_COLORS[comp]
        if prop in ("light.color", "material.color"):
            return [QColor("#ff6b6b"), QColor("#7be07b"), QColor("#6b9bff")][comp]
        return PROP_COLORS.get(prop, CURVE_PALETTE[i % len(CURVE_PALETTE)])

    def fit_values(self):
        vals = []
        for ch in self.curves():
            if ch.cid in self.hidden_curves:
                continue
            vals += [k.value for k in ch.keys]
            if len(ch.keys) > 1:
                fs = np.linspace(ch.keys[0].frame, ch.keys[-1].frame, 60)
                vals += [eval_channel(ch, f) for f in fs]
        if not vals:
            self.v_lo, self.v_hi = -1.0, 1.0
        else:
            lo, hi = min(vals), max(vals)
            pad = max((hi - lo) * 0.12, 0.5)
            self.v_lo, self.v_hi = lo - pad, hi + pad
        self.update()

    def y(self, v):
        top, h = self.RULER_H + 4, max(self.height() - self.RULER_H - 10, 10)
        return top + (self.v_hi - v) / max(self.v_hi - self.v_lo, 1e-9) * h

    def v(self, y):
        top, h = self.RULER_H + 4, max(self.height() - self.RULER_H - 10, 10)
        return self.v_hi - (y - top) / h * (self.v_hi - self.v_lo)

    # ------------------------------------------------------------ painting
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        W, H = self.width(), self.height()
        left = self.left
        a = self.ac.active()
        curves = self.curves()
        key = tuple(c.cid for c in curves)
        if key != self._fitted_for:
            self._fitted_for = key
            self.fit_values()
        p.fillRect(self.rect(), QColor("#1f2124"))
        if a is not None:
            xs, xe = self.tv.x(a.start, left), self.tv.x(a.end, left)
            p.fillRect(QRectF(left, 0, max(0, xs - left), H), QColor(0, 0, 0, 60))
            p.fillRect(QRectF(max(xe, left), 0, max(0, W - xe), H), QColor(0, 0, 0, 60))
        # value grid
        span = self.v_hi - self.v_lo
        step = 10 ** math.floor(math.log10(max(span / 6, 1e-9)))
        for m in (1, 2, 5, 10):
            if span / (step * m) <= 8:
                step *= m
                break
        p.setFont(QFont("Segoe UI", 7))
        vv = math.floor(self.v_lo / step) * step
        while vv <= self.v_hi:
            y = self.y(vv)
            p.setPen(QColor(255, 255, 255, 40 if abs(vv) < step * 1e-6 else 14))
            p.drawLine(QPointF(left, y), QPointF(W, y))
            p.setPen(QColor("#7d848d"))
            p.drawText(QRectF(left + 3, y - 12, 60, 12), Qt.AlignLeft, f"{vv:g}")
            vv += step
        st = self.tv.tick_step()
        f = math.floor(self.tv.f(left, left) / st) * st
        while self.tv.x(f, left) <= W:
            x = self.tv.x(f, left)
            if x >= left:
                p.setPen(QColor(255, 255, 255, 12))
                p.drawLine(QPointF(x, self.RULER_H), QPointF(x, H))
            f += st
        # curves
        for i, ch in enumerate(curves):
            if ch.cid in self.hidden_curves:
                continue
            col = self.color_of(ch, i)
            path = QPainterPath()
            first = True
            for x in range(int(left), W + 2, 2):
                fr = self.tv.f(x, left)
                val = eval_channel(ch, fr)
                y = self.y(val)
                if first:
                    path.moveTo(x, y)
                    first = False
                else:
                    path.lineTo(x, y)
            c = QColor(col)
            c.setAlpha(110 if ch.muted else 230)
            p.setPen(QPen(c, 1.8))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
            keys = ch.keys
            for j, k in enumerate(keys):
                x, y = self.tv.x(k.frame, left), self.y(k.value)
                selected = (ch.cid, k.frame) in self.ac.sel
                if k.interp == "bezier" and j + 1 < len(keys) and selected:
                    for hx, hy, ax, ay in self._handles(k, keys[j + 1]):
                        p.setPen(QPen(QColor(255, 255, 255, 140), 1))
                        p.drawLine(QPointF(ax, ay), QPointF(hx, hy))
                        p.setPen(QPen(QColor("#111"), 1))
                        p.setBrush(QColor("#ffffff"))
                        p.drawEllipse(QPointF(hx, hy), 4, 4)
                p.setPen(QPen(QColor("#111"), 1.2))
                p.setBrush(SEL_FILL if selected else col)
                p.drawRect(QRectF(x - 4, y - 4, 8, 8))
        # legend / curve list in the header column
        p.fillRect(QRectF(0, 0, left, H), QColor("#2e3135"))
        p.setFont(QFont("Segoe UI", 8))
        sc = self.app.doc.scene
        y = self.RULER_H + 6
        self._legend = []
        if not curves:
            p.setPen(QColor("#8b929b"))
            p.drawText(QRectF(8, y, left - 12, 80), Qt.TextWordWrap,
                       "Select an animated object to see its curves.")
        for i, ch in enumerate(curves):
            kind, tid, prop, comp = ch.parts
            r = QRectF(6, y, left - 12, 18)
            col = self.color_of(ch, i)
            on = ch.cid not in self.hidden_curves
            p.setPen(QPen(QColor("#111"), 1))
            p.setBrush(col if on else QColor("#3a3d43"))
            p.drawRect(QRectF(r.left(), r.top() + 4, 10, 10))
            p.setPen(QColor("#dfe3e8") if on else QColor("#767c84"))
            name = target_name(sc, kind, tid)
            p.drawText(QRectF(r.left() + 16, r.top(), r.width() - 16, 18), Qt.AlignVCenter,
                       f"{name}: {channel_label(prop, comp)}")
            self._legend.append((r, ch.cid))
            y += 19
        p.fillRect(QRectF(0, 0, left, self.RULER_H), QColor("#34373c"))
        p.setPen(QColor("#9aa1aa"))
        p.setFont(QFont("Segoe UI", 8, QFont.Bold))
        p.drawText(QRectF(8, 0, left, self.RULER_H), Qt.AlignVCenter, "Curves (click to show/hide)")
        draw_ruler(p, self.tv, QRectF(left, 0, W - left, self.RULER_H), a, self.ac.frame)
        x = self.tv.x(self.ac.frame, left)
        if left <= x <= W:
            p.setPen(QPen(PLAYHEAD, 1.5))
            p.drawLine(QPointF(x, self.RULER_H), QPointF(x, H))
        p.setPen(QColor("#15161a"))
        p.drawLine(QPointF(left, 0), QPointF(left, H))
        p.setPen(QColor("#7d848d"))
        p.setFont(QFont("Segoe UI", 7))
        p.drawText(QRectF(left + 8, H - 16, W - left - 16, 14), Qt.AlignRight,
                   "Drag keys to retime/revalue · drag white handles to shape Bezier segments · wheel zoom "
                   "(Ctrl = vertical) · middle-drag pan · F fit")
        p.end()

    def _handles(self, k0, k1):
        x1, y1, x2, y2 = k0.bezier
        df = k1.frame - k0.frame
        dv = k1.value - k0.value
        left = self.left
        h1 = (self.tv.x(k0.frame + x1 * df, left), self.y(k0.value + y1 * dv))
        h2 = (self.tv.x(k0.frame + x2 * df, left), self.y(k0.value + y2 * dv))
        a0 = (self.tv.x(k0.frame, left), self.y(k0.value))
        a1 = (self.tv.x(k1.frame, left), self.y(k1.value))
        return [(h1[0], h1[1], a0[0], a0[1]), (h2[0], h2[1], a1[0], a1[1])]

    # ------------------------------------------------------------- picking
    def hit(self, pos):
        a = self.ac.active()
        if a is None:
            return None
        best, bd = None, 8.0
        for ch in self.curves():
            if ch.cid in self.hidden_curves:
                continue
            for j, k in enumerate(ch.keys):
                if k.interp == "bezier" and j + 1 < len(ch.keys) and (ch.cid, k.frame) in self.ac.sel:
                    for hi, (hx, hy, _, _) in enumerate(self._handles(k, ch.keys[j + 1])):
                        d = math.hypot(hx - pos.x(), hy - pos.y())
                        if d < bd:
                            best, bd = ("handle", ch.cid, k.frame, hi), d
                x, y = self.tv.x(k.frame, self.left), self.y(k.value)
                d = math.hypot(x - pos.x(), y - pos.y())
                if d < bd:
                    best, bd = ("key", ch.cid, k.frame), d
        return best

    def mousePressEvent(self, e):
        self.setFocus()
        pos = e.position()
        if pos.x() < self.left:
            for r, cid in getattr(self, "_legend", []):
                if r.contains(pos):
                    self.hidden_curves ^= {cid}
                    self.update()
            return
        if e.button() == Qt.MiddleButton:
            self._drag = {"kind": "pan", "p": pos}
            return
        if pos.y() < self.RULER_H:
            if e.button() == Qt.LeftButton:
                self.ac.pause()
                self._drag = {"kind": "scrub"}
                self.ac.set_frame(self.tv.f(pos.x(), self.left))
            return
        h = self.hit(pos)
        if e.button() == Qt.RightButton:
            if h and h[0] == "key" and (h[1], h[2]) not in self.ac.sel:
                self.ac.select({(h[1], h[2])})
            self.app.show_key_menu(e.globalPosition().toPoint())
            return
        if e.button() != Qt.LeftButton:
            return
        if h is None:
            if not (e.modifiers() & Qt.ShiftModifier):
                self.ac.select(set())
            return
        if h[0] == "handle":
            self._drag = {"kind": "handle", "cid": h[1], "frame": h[2], "which": h[3]}
            return
        item = (h[1], h[2])
        if e.modifiers() & Qt.ShiftModifier:
            self.ac.select({item}, toggle=True)
            return
        if item not in self.ac.sel:
            self.ac.select({item})
        a = self.ac.active()
        orig = {(cid, f): a.channels[cid].key_at(f).value for cid, f in self.ac.sel
                if cid in a.channels and a.channels[cid].key_at(f)}
        self._drag = {"kind": "move", "p0": pos, "orig": orig, "df": 0.0, "dv": 0.0}

    def mouseMoveEvent(self, e):
        d = self._drag
        if d is None:
            return
        pos = e.position()
        a = self.ac.active()
        if d["kind"] == "pan":
            dx = pos.x() - d["p"].x()
            dy = pos.y() - d["p"].y()
            self.tv.scroll(-dx / self.tv.ppf)
            dv = dy / max(self.height() - self.RULER_H - 10, 10) * (self.v_hi - self.v_lo)
            self.v_lo += dv
            self.v_hi += dv
            d["p"] = pos
            self.update()
        elif d["kind"] == "scrub":
            self.ac.set_frame(self.tv.f(pos.x(), self.left))
        elif d["kind"] == "move":
            df = (pos.x() - d["p0"].x()) / self.tv.ppf
            df = float(round(df)) if self.ac.snap_frames else df
            dv = self.v(pos.y()) - self.v(d["p0"].y())
            if e.modifiers() & Qt.ControlModifier:
                df = 0.0                               # Ctrl: change value only
            for (cid, f), v0 in d["orig"].items():
                k = a.channels[cid].key_at(f)
                if k is not None:
                    k.value = v0 + dv
            d["df"], d["dv"] = df, dv
            self.ac.evaluate()
            self.update()
        elif d["kind"] == "handle":
            ch = a.channels.get(d["cid"])
            if ch is None:
                return
            k0 = ch.key_at(d["frame"])
            idx = ch.keys.index(k0)
            if idx + 1 >= len(ch.keys):
                return
            k1 = ch.keys[idx + 1]
            df = k1.frame - k0.frame
            dv = k1.value - k0.value
            hx = min(max((self.tv.f(pos.x(), self.left) - k0.frame) / df, 0.0), 1.0)
            hy = (self.v(pos.y()) - k0.value) / dv if abs(dv) > 1e-9 else 0.0
            x1, y1, x2, y2 = k0.bezier
            k0.bezier = (hx, hy, x2, y2) if d["which"] == 0 else (x1, y1, hx, hy)
            self.ac.evaluate()
            self.update()

    def mouseReleaseEvent(self, e):
        d = self._drag
        self._drag = None
        if d is None:
            return
        if d["kind"] == "move":
            sel = set(self.ac.sel)
            if abs(d["df"]) > 1e-9:
                self.ac.edit("Move Keyframes", lambda a: ed.move_keys(a, sel, d["df"], self.ac.snap_frames))
            elif abs(d["dv"]) > 1e-12:
                self.ac.edit("Change Key Value", lambda a: None)
        elif d["kind"] == "handle":
            self.ac.edit("Edit Bezier Handle", lambda a: None)

    def wheelEvent(self, e):
        dy = e.angleDelta().y() / 120.0
        pos = e.position()
        if e.modifiers() & Qt.ControlModifier:
            c = self.v(pos.y())
            fac = 1.2 ** -dy
            self.v_lo = c - (c - self.v_lo) * fac
            self.v_hi = c + (self.v_hi - c) * fac
            self.update()
        elif e.modifiers() & Qt.ShiftModifier:
            self.tv.scroll(-dy * 40 / self.tv.ppf)
        else:
            self.tv.zoom_at(1.18 ** dy, max(pos.x(), self.left), self.left)

    def event(self, e):
        if e.type() == QEvent.ShortcutOverride and e.key() in (Qt.Key_F, Qt.Key_Delete, Qt.Key_X) \
                and e.modifiers() == Qt.NoModifier:
            e.accept()
            return True
        return super().event(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_F:
            self.fit_values()
        elif e.key() in (Qt.Key_Delete, Qt.Key_X):
            self.ac.delete_selected()
        else:
            super().keyPressEvent(e)
