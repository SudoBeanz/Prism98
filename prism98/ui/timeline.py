"""Timeline: shared time axis, dope sheet (tracks + keyframes) and the timeline panel."""
from __future__ import annotations

import math

from PySide6.QtCore import Qt, QObject, Signal, QRectF, QPointF, QRect, QPoint, QEvent
from PySide6.QtGui import QPainter, QColor, QPen, QFont, QPolygonF, QBrush
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QToolButton, QCheckBox, QComboBox, QScrollBar,
                               QStackedWidget, QMenu, QInputDialog, QLabel, QSizePolicy, QButtonGroup)

from ..anim import editing as ed
from ..anim.model import INTERPOLATIONS, PROPS, Marker, channel_label, parse_channel_id, target_name
from .icons import icon

PROP_COLORS = {
    "position": QColor("#f0a540"), "rotation": QColor("#6cd36a"), "scale": QColor("#5c9be0"),
    "visible": QColor("#e8e8e8"), "light.intensity": QColor("#f4d35e"), "light.color": QColor("#f4d35e"),
    "camera.focal_length": QColor("#57d4e6"), "material.color": QColor("#ec6fc4"),
    "material.opacity": QColor("#ec6fc4"),
}
AXIS_COLORS = [QColor("#ef5a4a"), QColor("#6cd36a"), QColor("#5c9be0")]
SEL_FILL = QColor("#fff2a8")
BG = QColor("#232528")
BG_ALT = QColor("#27292d")
HEADER_BG = QColor("#2e3135")
OUT_RANGE = QColor(0, 0, 0, 70)
PLAYHEAD = QColor("#ff5a4a")


class TimeView(QObject):
    """Horizontal mapping shared by the dope sheet and the graph editor."""
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.ppf = 8.0           # pixels per frame
        self.first = -4.0        # frame at the left edge of the key area

    def x(self, f, left):
        return left + (f - self.first) * self.ppf

    def f(self, x, left):
        return self.first + (x - left) / self.ppf

    def zoom_at(self, factor, x, left):
        fx = self.f(x, left)
        self.ppf = float(min(max(self.ppf * factor, 0.5), 200.0))
        self.first = fx - (x - left) / self.ppf
        self.changed.emit()

    def scroll(self, frames):
        self.first += frames
        self.changed.emit()

    def fit(self, lo, hi, width):
        span = max(hi - lo, 1.0)
        self.ppf = float(min(max((width - 40) / span, 0.5), 200.0))
        self.first = lo - 20 / self.ppf
        self.changed.emit()

    def tick_step(self):
        for s in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000):
            if s * self.ppf >= 42:
                return s
        return 2000


def draw_ruler(p: QPainter, tv: TimeView, rect: QRectF, anim, frame):
    p.fillRect(rect, QColor("#34373c"))
    left = rect.left()
    step = tv.tick_step()
    f0 = math.floor(tv.f(rect.left(), left) / step) * step
    f = f0
    p.setFont(QFont("Segoe UI", 7))
    while True:
        x = tv.x(f, left)
        if x > rect.right():
            break
        if x >= rect.left():
            p.setPen(QColor("#8c939b"))
            p.drawLine(QPointF(x, rect.bottom() - 6), QPointF(x, rect.bottom()))
            p.drawText(QRectF(x + 2, rect.top(), 50, rect.height() - 4), Qt.AlignLeft | Qt.AlignVCenter, f"{f:g}")
            if step >= 2:
                for k in range(1, 5):
                    xx = tv.x(f + step * k / 5, left)
                    p.setPen(QColor("#5b6067"))
                    p.drawLine(QPointF(xx, rect.bottom() - 3), QPointF(xx, rect.bottom()))
        f += step
    if anim is not None:
        for fr, col in ((anim.start, QColor("#45c4bb")), (anim.end, QColor("#45c4bb"))):
            x = tv.x(fr, left)
            if rect.left() <= x <= rect.right():
                p.setPen(QPen(col, 2))
                p.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
    x = tv.x(frame, left)
    if rect.left() - 20 <= x <= rect.right() + 20:
        p.setPen(Qt.NoPen)
        p.setBrush(PLAYHEAD)
        w = 30
        r = QRectF(x - w / 2, rect.top() + 1, w, rect.height() - 3)
        p.drawRoundedRect(r, 3, 3)
        p.setPen(QColor("white"))
        p.setFont(QFont("Segoe UI", 7, QFont.Bold))
        p.drawText(r, Qt.AlignCenter, f"{frame:g}")


def key_shape(p, x, y, interp, fill, outline, size=5.0):
    if interp == "constant":
        p.setPen(QPen(outline, 1.2))
        p.setBrush(fill)
        p.drawRect(QRectF(x - size + 1, y - size + 1, 2 * size - 2, 2 * size - 2))
    elif interp in ("smooth", "linear") and interp == "smooth":
        p.setPen(QPen(outline, 1.2))
        p.setBrush(fill)
        p.drawEllipse(QPointF(x, y), size - 0.5, size - 0.5)
    else:
        s = size if interp != "linear" else size - 0.8
        poly = QPolygonF([QPointF(x, y - s), QPointF(x + s, y), QPointF(x, y + s), QPointF(x - s, y)])
        p.setPen(QPen(outline, 1.2))
        p.setBrush(fill)
        p.drawPolygon(poly)
        if interp == "bezier":
            p.setPen(Qt.NoPen)
            p.setBrush(outline)
            p.drawEllipse(QPointF(x, y), 1.4, 1.4)


class Row:
    __slots__ = ("kind", "key", "label", "cids", "level", "color", "target", "prop", "missing")

    def __init__(self, kind, key, label, cids, level, color, target=None, prop=None, missing=False):
        self.kind, self.key, self.label, self.cids, self.level = kind, key, label, cids, level
        self.color, self.target, self.prop, self.missing = color, target, prop, missing


class DopeSheet(QWidget):
    RULER_H = 24
    MARK_H = 16
    ROW_H = 21

    def __init__(self, app, tv: TimeView):
        super().__init__()
        self.app = app
        self.ac = app.anim
        self.tv = tv
        self.header_w = 240
        self.vscroll = 0
        self.expanded = set()
        self.collapsed_targets = set()
        self.only_selected = False
        self.show_hidden = False
        self._rows = []
        self._drag = None
        self._box = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumHeight(110)
        tv.changed.connect(self.update)
        for sig in (self.ac.animChanged, self.ac.selectionChanged, self.ac.frameChanged):
            sig.connect(self.update)
        app.doc.selectionChanged.connect(self.update)
        app.doc.sceneChanged.connect(self.update)
        self.setToolTip("")

    # --------------------------------------------------------------- rows
    @property
    def left(self):
        return self.header_w

    def top(self):
        return self.RULER_H + self.MARK_H

    def build_rows(self):
        a = self.ac.active()
        sc = self.app.doc.scene
        rows = []
        targets = list(a.targets()) if a else []
        sel = self.app.doc.selection
        # selected objects without keys appear too (with a hint)
        for oid in sel:
            if oid in sc.objects and ("object", oid) not in targets:
                targets.append(("object", oid))
        order = {oid: i for i, oid in enumerate(sc.order)}
        targets.sort(key=lambda t: (order.get(t[1], 10 ** 6) if t[0] == "object" else 10 ** 6, t[0]))
        if self.only_selected:
            mats = {sc.objects[i].material for i in sel if i in sc.objects}
            targets = [t for t in targets if (t[0] == "object" and t[1] in sel) or
                       (t[0] == "material" and t[1] in mats)]
        for kind, tid in targets:
            tkey = f"{kind}:{tid}"
            chans = a.channels_of(kind, tid) if a else []
            vis = [c for c in chans if self.show_hidden or not c.hidden]
            if chans and not vis:
                continue
            label = (a.track_names.get(tkey) if a else None) or target_name(sc, kind, tid)
            missing = (kind == "object" and tid not in sc.objects) or (kind == "material" and tid not in sc.materials)
            if not chans:
                rows.append(Row("hint", tkey, label + "   (no keys yet: press K)", [], 0, QColor("#8b929b"),
                                target=(kind, tid)))
                continue
            rows.append(Row("target", tkey, label, [c.cid for c in vis], 0, QColor("#dfe3e8"), target=(kind, tid),
                            missing=missing))
            if tkey in self.collapsed_targets:
                continue
            props = []
            for c in vis:
                p = c.parts[2]
                if p not in props:
                    props.append(p)
            for p in props:
                pc = [c for c in vis if c.parts[2] == p]
                gkey = f"{tkey}:{p}"
                n = PROPS[p][1]
                if n == 1:
                    rows.append(Row("channel", pc[0].cid, PROPS[p][0], [pc[0].cid], 1, PROP_COLORS[p],
                                    target=(kind, tid), prop=p))
                    continue
                rows.append(Row("group", gkey, PROPS[p][0], [c.cid for c in pc], 1, PROP_COLORS[p],
                                target=(kind, tid), prop=p))
                if gkey in self.expanded:
                    for c in pc:
                        comp = c.parts[3]
                        col = AXIS_COLORS[comp] if p in ("position", "rotation", "scale") else PROP_COLORS[p]
                        rows.append(Row("channel", c.cid, channel_label(p, comp), [c.cid], 2, col,
                                        target=(kind, tid), prop=p))
        self._rows = rows
        return rows

    def row_at(self, y):
        i = int((y - self.top()) // self.ROW_H) + self.vscroll
        if y < self.top() or i < 0 or i >= len(self._rows):
            return None, -1
        return self._rows[i], i

    def row_y(self, i):
        return self.top() + (i - self.vscroll) * self.ROW_H

    def visible_channels(self):
        out = []
        for r in self._rows:
            if r.kind == "channel":
                out.append(r.cid if hasattr(r, "cid") else r.key)
        return out

    def _row_keys(self, a, row):
        """[(frame, [(cid, interp)], all_selected)] for a row."""
        frames = {}
        for cid in row.cids:
            ch = a.channels.get(cid)
            if ch is None:
                continue
            for k in ch.keys:
                frames.setdefault(round(k.frame, 4), []).append((cid, k))
        out = []
        for f, items in sorted(frames.items()):
            selected = all((cid, k.frame) in self.ac.sel for cid, k in items)
            out.append((f, items, selected))
        return out

    # ------------------------------------------------------------ painting
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        W, H = self.width(), self.height()
        a = self.ac.active()
        rows = self.build_rows()
        left = self.left
        p.fillRect(self.rect(), BG)
        # rows background
        max_rows = int((H - self.top()) // self.ROW_H) + 1
        self.vscroll = max(0, min(self.vscroll, max(0, len(rows) - max_rows + 1)))
        for i in range(self.vscroll, min(len(rows), self.vscroll + max_rows)):
            y = self.row_y(i)
            r = rows[i]
            p.fillRect(QRectF(0, y, W, self.ROW_H), BG_ALT if i % 2 else BG)
            if r.kind == "target":
                p.fillRect(QRectF(0, y, W, self.ROW_H), QColor(255, 255, 255, 10))
        # out of range shading
        if a is not None:
            xs = self.tv.x(a.start, left)
            xe = self.tv.x(a.end, left)
            p.fillRect(QRectF(left, self.top(), max(0, xs - left), H), OUT_RANGE)
            p.fillRect(QRectF(max(xe, left), self.top(), max(0, W - xe), H), OUT_RANGE)
        # grid lines
        step = self.tv.tick_step()
        f = math.floor(self.tv.f(left, left) / step) * step
        p.setPen(QColor(255, 255, 255, 14))
        while True:
            x = self.tv.x(f, left)
            if x > W:
                break
            if x >= left:
                p.drawLine(QPointF(x, self.top()), QPointF(x, H))
            f += step
        # keys
        if a is not None:
            dfr = self._drag.get("dframe", 0.0) if self._drag and self._drag["kind"] == "move" else 0.0
            for i in range(self.vscroll, min(len(rows), self.vscroll + max_rows)):
                r = rows[i]
                if r.kind == "hint":
                    continue
                cy = self.row_y(i) + self.ROW_H / 2
                keys = self._row_keys(a, r)
                # segment lines on channel rows
                if r.kind == "channel" and len(keys) > 1:
                    ch = a.channels.get(r.cids[0])
                    muted = ch.muted if ch else False
                    for j in range(len(keys) - 1):
                        k0 = keys[j][1][0][1]
                        k1 = keys[j + 1][1][0][1]
                        x0, x1 = self.tv.x(k0.frame, left), self.tv.x(k1.frame, left)
                        if x1 < left or x0 > W:
                            continue
                        col = QColor(r.color)
                        col.setAlpha(60 if not muted else 25)
                        pen = QPen(col, 3 if abs(k0.value - k1.value) < 1e-9 else 1.5)
                        if k0.interp == "constant":
                            pen.setStyle(Qt.DashLine)
                        p.setPen(pen)
                        p.drawLine(QPointF(max(x0, left), cy), QPointF(x1, cy))
                for fr, items, selected in keys:
                    x = self.tv.x(fr + (dfr if selected else 0.0), left)
                    if x < left - 6 or x > W + 6:
                        continue
                    interp = items[0][1].interp
                    fill = SEL_FILL if selected else (r.color if r.kind != "target" else QColor("#c8ccd2"))
                    if r.kind == "channel" and a.channels.get(r.cids[0]) and a.channels[r.cids[0]].muted:
                        fill = QColor(fill)
                        fill.setAlpha(80)
                    size = 5.5 if r.kind == "target" else 5.0
                    key_shape(p, x, cy, interp, fill, QColor("#111") if not selected else QColor("#ff9f1c"), size)
        # box select
        if self._box is not None:
            p.setPen(QPen(QColor(255, 255, 255, 180), 1, Qt.DashLine))
            p.setBrush(QColor(69, 196, 187, 40))
            p.drawRect(self._box.normalized())
        # header column
        p.fillRect(QRectF(0, self.top(), left, H), HEADER_BG)
        p.setFont(QFont("Segoe UI", 8))
        for i in range(self.vscroll, min(len(rows), self.vscroll + max_rows)):
            r = rows[i]
            y = self.row_y(i)
            x = 6 + r.level * 14
            if r.kind in ("target", "group"):
                exp = (r.key not in self.collapsed_targets) if r.kind == "target" else (r.key in self.expanded)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor("#aab2bb"))
                cx, cy = x + 4, y + self.ROW_H / 2
                tri = [QPointF(cx - 3, cy - 4), QPointF(cx + 3, cy), QPointF(cx - 3, cy + 4)] if not exp else \
                    [QPointF(cx - 4, cy - 2), QPointF(cx + 4, cy - 2), QPointF(cx, cy + 3)]
                p.drawPolygon(QPolygonF(tri))
            x += 13
            if r.kind != "target":
                p.setPen(Qt.NoPen)
                p.setBrush(r.color)
                p.drawRoundedRect(QRectF(x, y + 6, 4, self.ROW_H - 12), 2, 2)
                x += 8
            font = QFont("Segoe UI", 8, QFont.Bold if r.kind == "target" else QFont.Normal)
            p.setFont(font)
            p.setPen(QColor("#e06c5a") if r.missing else (r.color if r.kind == "hint" else QColor("#dfe3e8")))
            p.drawText(QRectF(x, y, left - x - 50, self.ROW_H), Qt.AlignVCenter | Qt.AlignLeft, r.label)
            if r.kind != "hint" and a is not None:
                chans = [a.channels[c] for c in r.cids if c in a.channels]
                muted = chans and all(c.muted for c in chans)
                hidden = chans and all(c.hidden for c in chans)
                for j, (txt, on, tip) in enumerate((("M", muted, "mute"), ("H", hidden, "hide"))):
                    bx = left - 44 + j * 21
                    br = QRectF(bx, y + 3, 17, self.ROW_H - 6)
                    p.setPen(QPen(QColor("#15161a"), 1))
                    p.setBrush(QColor("#c0392b") if (on and txt == "M") else (QColor("#7a6a1a") if on else QColor("#3a3d43")))
                    p.drawRoundedRect(br, 3, 3)
                    p.setPen(QColor("white") if on else QColor("#9aa1aa"))
                    p.setFont(QFont("Segoe UI", 7, QFont.Bold))
                    p.drawText(br, Qt.AlignCenter, txt)
        p.setPen(QColor("#15161a"))
        p.drawLine(QPointF(left, 0), QPointF(left, H))
        # empty state
        if not rows:
            p.setPen(QColor("#8b929b"))
            p.setFont(QFont("Segoe UI", 9))
            p.drawText(QRectF(left + 20, self.top() + 10, W - left - 40, 60), Qt.AlignLeft | Qt.TextWordWrap,
                       "No animation yet. Select an object, move the playhead to a frame and press K "
                       "(or the ◆ Key button) to insert a keyframe. Move the playhead, change the object, and key again.")
        # ruler + marker strip
        p.fillRect(QRectF(0, 0, left, self.top()), QColor("#34373c"))
        p.setPen(QColor("#9aa1aa"))
        p.setFont(QFont("Segoe UI", 8, QFont.Bold))
        p.drawText(QRectF(8, 0, left - 10, self.RULER_H), Qt.AlignVCenter, (a.name if a else "No animation") +
                   (f"  ·  {a.fps:g} fps" if a else ""))
        draw_ruler(p, self.tv, QRectF(left, 0, W - left, self.RULER_H), a, self.ac.frame)
        mrect = QRectF(left, self.RULER_H, W - left, self.MARK_H)
        p.fillRect(mrect, QColor("#2b2d31"))
        if a is not None:
            p.setFont(QFont("Segoe UI", 7))
            for m in a.markers:
                x = self.tv.x(m.frame, left)
                if x < left or x > W:
                    continue
                p.setPen(Qt.NoPen)
                p.setBrush(QColor("#45c4bb"))
                p.drawPolygon(QPolygonF([QPointF(x, self.RULER_H + 2), QPointF(x + 5, self.RULER_H + 8),
                                         QPointF(x, self.RULER_H + self.MARK_H - 2)]))
                p.setPen(QColor("#bfe9e6"))
                p.drawText(QPointF(x + 7, self.RULER_H + 12), m.name)
                p.setPen(QPen(QColor(69, 196, 187, 60), 1, Qt.DotLine))
                p.drawLine(QPointF(x, self.top()), QPointF(x, H))
        # playhead line
        x = self.tv.x(self.ac.frame, left)
        if left <= x <= W:
            p.setPen(QPen(PLAYHEAD, 1.5))
            p.drawLine(QPointF(x, self.RULER_H), QPointF(x, H))
        p.end()

    # ------------------------------------------------------------- hit test
    def key_hit(self, pos):
        a = self.ac.active()
        if a is None or pos.x() < self.left:
            return None
        r, i = self.row_at(pos.y())
        if r is None or r.kind == "hint":
            return None
        best, bd = None, 7.0
        for fr, items, selected in self._row_keys(a, r):
            d = abs(self.tv.x(fr, self.left) - pos.x())
            if d < bd:
                best, bd = [(cid, k.frame) for cid, k in items], d
        return best

    def marker_hit(self, pos):
        a = self.ac.active()
        if a is None or not (self.RULER_H <= pos.y() <= self.top()):
            return None
        for m in a.markers:
            if abs(self.tv.x(m.frame, self.left) - pos.x()) < 6:
                return m
        return None

    # ---------------------------------------------------------------- mouse
    def mousePressEvent(self, e):
        self.setFocus()
        pos = e.position()
        mods = e.modifiers()
        if e.button() == Qt.MiddleButton:
            self._drag = {"kind": "pan", "x": pos.x()}
            return
        if pos.x() < self.left:
            self._header_press(e)
            return
        if pos.y() < self.RULER_H:
            if e.button() == Qt.LeftButton:
                self.ac.pause()
                self._drag = {"kind": "scrub"}
                self.ac.set_frame(self.tv.f(pos.x(), self.left))
            elif e.button() == Qt.RightButton:
                self._ruler_menu(e)
            return
        if pos.y() < self.top():
            m = self.marker_hit(pos)
            if e.button() == Qt.RightButton:
                self._marker_menu(e, m)
            elif m is not None:
                self._drag = {"kind": "marker", "marker": m, "x0": pos.x(), "f0": m.frame}
            return
        hit = self.key_hit(pos)
        if e.button() == Qt.RightButton:
            if hit and not set(hit) <= self.ac.sel:
                self.ac.select(hit)
            self._key_menu(e)
            return
        if e.button() != Qt.LeftButton:
            return
        if hit:
            if mods & Qt.ControlModifier:
                self.ac.select(hit, toggle=True)
                return
            if mods & Qt.ShiftModifier:
                self.ac.select(hit, add=True)
            elif not set(hit) <= self.ac.sel:
                self.ac.select(hit)
            self._drag = {"kind": "move", "x0": pos.x(), "dframe": 0.0}
            return
        self._drag = {"kind": "box", "p0": pos.toPoint(), "add": bool(mods & (Qt.ShiftModifier | Qt.ControlModifier))}

    def _header_press(self, e):
        pos = e.position()
        r, i = self.row_at(pos.y())
        if r is None:
            if e.button() == Qt.RightButton:
                self._header_menu(e, None)
            return
        if e.button() == Qt.RightButton:
            self._header_menu(e, r)
            return
        if r.kind != "hint":
            bx = pos.x() - (self.left - 44)
            if 0 <= bx < 42 and r.cids:
                which = "muted" if bx < 21 else "hidden"
                self._toggle_flag(r.cids, which)
                return
        if r.kind == "target":
            if pos.x() < 22 + r.level * 14:
                self.collapsed_targets ^= {r.key}
                self.update()
                return
        if r.kind == "group" and pos.x() < 22 + r.level * 14:
            self.expanded ^= {r.key}
            self.update()
            return
        # clicking a track selects its object and its keys
        kind, tid = r.target
        if kind == "object" and tid in self.app.doc.scene.objects:
            if self.app.doc.mode == "edit":
                self.app.doc.exit_edit()
            self.app.doc.select([tid])
        a = self.ac.active()
        if a is not None and r.cids:
            self.ac.select(ed.all_keys(a, set(r.cids)), add=bool(e.modifiers() & Qt.ShiftModifier))

    def mouseDoubleClickEvent(self, e):
        pos = e.position()
        if pos.x() < self.left:
            r, _ = self.row_at(pos.y())
            if r is not None and r.kind in ("target",):
                self.rename_track(r)
            elif r is not None and r.kind == "group":
                self.expanded ^= {r.key}
                self.update()
            return
        m = self.marker_hit(pos)
        if m is not None:
            self.rename_marker(m)

    def mouseMoveEvent(self, e):
        pos = e.position()
        d = self._drag
        if d is None:
            if pos.x() >= self.left and pos.y() >= self.top():
                hit = self.key_hit(pos)
                self.setCursor(Qt.SizeHorCursor if hit else Qt.ArrowCursor)
            else:
                self.setCursor(Qt.ArrowCursor)
            return
        if d["kind"] == "pan":
            self.tv.scroll(-(pos.x() - d["x"]) / self.tv.ppf)
            d["x"] = pos.x()
        elif d["kind"] == "scrub":
            self.ac.set_frame(self.tv.f(pos.x(), self.left))
        elif d["kind"] == "move":
            df = (pos.x() - d["x0"]) / self.tv.ppf
            d["dframe"] = float(round(df)) if self.ac.snap_frames else df
            self.update()
        elif d["kind"] == "marker":
            fr = d["f0"] + (pos.x() - d["x0"]) / self.tv.ppf
            d["marker"].frame = float(round(fr)) if self.ac.snap_frames else fr
            self.update()
        elif d["kind"] == "box":
            self._box = QRect(d["p0"], pos.toPoint())
            self.update()

    def mouseReleaseEvent(self, e):
        d = self._drag
        self._drag = None
        if d is None:
            return
        if d["kind"] == "move" and abs(d["dframe"]) > 1e-9:
            sel = set(self.ac.sel)
            self.ac.edit("Move Keyframes", lambda a: ed.move_keys(a, sel, d["dframe"], self.ac.snap_frames))
        elif d["kind"] == "marker":
            self.ac.edit("Move Marker", lambda a: None)
        elif d["kind"] == "box":
            box = self._box
            self._box = None
            if box is None or (abs(box.width()) < 3 and abs(box.height()) < 3):
                if not d["add"]:
                    self.ac.select(set())
            else:
                self._box_select(box.normalized(), d["add"])
        self.update()

    def _box_select(self, rect, add):
        a = self.ac.active()
        if a is None:
            return
        out = set()
        f0 = self.tv.f(rect.left(), self.left)
        f1 = self.tv.f(rect.right(), self.left)
        for i, r in enumerate(self._rows):
            y = self.row_y(i) + self.ROW_H / 2
            if not (rect.top() <= y <= rect.bottom()) or r.kind == "hint":
                continue
            for fr, items, _ in self._row_keys(a, r):
                if f0 <= fr <= f1:
                    out |= {(cid, k.frame) for cid, k in items}
        self.ac.select(out, add=add)

    def wheelEvent(self, e):
        dy = e.angleDelta().y() / 120.0
        pos = e.position()
        if e.modifiers() & Qt.ControlModifier or pos.y() < self.top():
            self.tv.zoom_at(1.18 ** dy, max(pos.x(), self.left), self.left)
        elif e.modifiers() & Qt.ShiftModifier:
            self.tv.scroll(-dy * 40 / self.tv.ppf)
        else:
            self.vscroll = max(0, self.vscroll - int(dy * 2))
            self.update()

    # ----------------------------------------------------------- keyboard
    SHORTCUT_KEYS = {Qt.Key_Delete, Qt.Key_X, Qt.Key_C, Qt.Key_V, Qt.Key_D, Qt.Key_A}

    def event(self, e):
        if e.type() == QEvent.ShortcutOverride and e.key() in self.SHORTCUT_KEYS:
            m = e.modifiers() & ~Qt.KeypadModifier
            k = e.key()
            if (k in (Qt.Key_Delete, Qt.Key_X) and m == Qt.NoModifier) or \
                    (k in (Qt.Key_C, Qt.Key_V) and m == Qt.ControlModifier) or \
                    (k == Qt.Key_D and m == Qt.ShiftModifier) or (k == Qt.Key_A and m == Qt.NoModifier):
                e.accept()
                return True
        return super().event(e)

    def keyPressEvent(self, e):
        k, m = e.key(), e.modifiers()
        if k in (Qt.Key_Delete, Qt.Key_X):
            self.ac.delete_selected()
        elif k == Qt.Key_C and m & Qt.ControlModifier:
            self.ac.copy()
        elif k == Qt.Key_V and m & Qt.ControlModifier:
            self.ac.paste()
        elif k == Qt.Key_D and m & Qt.ShiftModifier:
            self.ac.duplicate()
        elif k == Qt.Key_A:
            a = self.ac.active()
            if a is not None:
                allk = ed.all_keys(a)
                self.ac.select(set() if self.ac.sel == allk else allk)
        else:
            super().keyPressEvent(e)

    # -------------------------------------------------------------- menus
    def _toggle_flag(self, cids, which):
        a = self.ac.active()
        chans = [a.channels[c] for c in cids if c in a.channels]
        val = not all(getattr(c, which) for c in chans)

        def run(anim):
            for c in cids:
                if c in anim.channels:
                    setattr(anim.channels[c], which, val)
        self.ac.edit(("Mute" if which == "muted" else "Hide") + (" Track" if val else " Off"), run)

    def rename_track(self, r):
        a = self.ac.active()
        if a is None or r.kind != "target":
            return
        name, ok = QInputDialog.getText(self, "Rename Track", "Track name:", text=r.label)
        if ok:
            def run(anim):
                if name.strip():
                    anim.track_names[r.key] = name.strip()
                else:
                    anim.track_names.pop(r.key, None)
            self.ac.edit("Rename Track", run)

    def rename_marker(self, m):
        name, ok = QInputDialog.getText(self, "Rename Marker", "Marker name:", text=m.name)
        if ok and name.strip():
            m.name = name.strip()
            self.ac.edit("Rename Marker", lambda a: None)

    def add_marker(self, frame):
        def run(anim):
            anim.markers.append(Marker(float(frame), f"F{frame:g}"))
            anim.markers.sort(key=lambda m: m.frame)
        self.ac.ensure_active()
        self.ac.edit("Add Marker", run)

    def _ruler_menu(self, e):
        f = float(round(self.tv.f(e.position().x(), self.left)))
        m = QMenu(self)
        m.addAction(f"Add Marker at frame {f:g}").triggered.connect(lambda: self.add_marker(f))
        m.addAction(f"Set Start Frame to {f:g}").triggered.connect(lambda: self.ac.set_setting("start", f, "Set Start"))
        m.addAction(f"Set End Frame to {f:g}").triggered.connect(lambda: self.ac.set_setting("end", f, "Set End"))
        m.exec(e.globalPosition().toPoint())

    def _marker_menu(self, e, marker):
        f = float(round(self.tv.f(e.position().x(), self.left)))
        m = QMenu(self)
        if marker is not None:
            m.addAction("Jump to Marker").triggered.connect(lambda: self.ac.set_frame(marker.frame))
            m.addAction("Rename Marker…").triggered.connect(lambda: self.rename_marker(marker))

            def delete(anim):
                anim.markers = [x for x in anim.markers if x is not marker and
                                not (x.frame == marker.frame and x.name == marker.name)]
            m.addAction(icon("delete"), "Delete Marker").triggered.connect(lambda: self.ac.edit("Delete Marker", delete))
        else:
            m.addAction(f"Add Marker at frame {f:g}").triggered.connect(lambda: self.add_marker(f))
        m.exec(e.globalPosition().toPoint())

    def _header_menu(self, e, r):
        m = QMenu(self)
        a = self.ac.active()
        if r is not None and r.kind != "hint" and a is not None:
            if r.kind == "target":
                m.addAction("Rename Track…").triggered.connect(lambda: self.rename_track(r))
            m.addAction("Select All Keys on Track").triggered.connect(
                lambda: self.ac.select(ed.all_keys(a, set(r.cids))))
            m.addAction("Mute / Unmute").triggered.connect(lambda: self._toggle_flag(r.cids, "muted"))
            m.addAction("Hide / Show").triggered.connect(lambda: self._toggle_flag(r.cids, "hidden"))
            m.addAction("Make Loopable (end = start)").triggered.connect(
                lambda: self.ac.edit("Make Loop", lambda an: ed.make_loop(an, r.cids)))

            def delete(anim):
                for c in r.cids:
                    anim.channels.pop(c, None)
            m.addSeparator()
            m.addAction(icon("delete"), "Delete Animation Data").triggered.connect(
                lambda: self.ac.edit("Delete Track", delete))
            m.addSeparator()
        m.addAction("Expand All").triggered.connect(self.expand_all)
        m.addAction("Collapse All").triggered.connect(self.collapse_all)
        m.exec(e.globalPosition().toPoint())

    def expand_all(self):
        self.collapsed_targets = set()
        self.expanded = {r.key for r in self.build_rows() if r.kind == "group"}
        for _ in range(2):
            self.expanded |= {r.key for r in self.build_rows() if r.kind == "group"}
        self.update()

    def collapse_all(self):
        self.expanded = set()
        self.update()

    def _key_menu(self, e):
        self.app.show_key_menu(e.globalPosition().toPoint())


class TimelinePanel(QWidget):
    """Timeline dock contents: tool row, dope sheet / graph editor and a horizontal scrollbar."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.ac = app.anim
        self.tv = TimeView()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(2)
        bar = QHBoxLayout()
        bar.setSpacing(3)
        self.mode_group = QButtonGroup(self)
        self.btn_dope = self._tb("Dope Sheet", "Keyframes per track (the main timeline view)", checkable=True)
        self.btn_graph = self._tb("Graph Editor", "Curves: see and shape how values change over time",
                                  checkable=True)
        self.btn_dope.setChecked(True)
        for b in (self.btn_dope, self.btn_graph):
            self.mode_group.addButton(b)
            bar.addWidget(b)
        self.btn_dope.clicked.connect(lambda: self.set_mode("dope"))
        self.btn_graph.clicked.connect(lambda: self.set_mode("graph"))
        bar.addSpacing(10)
        self.snap = QCheckBox("Snap to frames")
        self.snap.setChecked(True)
        self.snap.setToolTip("Keys and the playhead land on whole frames")
        self.snap.toggled.connect(lambda v: setattr(self.ac, "snap_frames", v))
        bar.addWidget(self.snap)
        self.only_sel = QCheckBox("Only selected")
        self.only_sel.setToolTip("Show only tracks of the selected objects")
        bar.addWidget(self.only_sel)
        self.show_hidden = QCheckBox("Show hidden")
        self.show_hidden.setToolTip("Show tracks you have hidden with the H button")
        bar.addWidget(self.show_hidden)
        bar.addSpacing(10)
        bar.addWidget(QLabel("Interpolation:"))
        self.interp = QComboBox()
        self.interp.addItem("Set for selected keys…", None)
        for k, v in INTERPOLATIONS.items():
            self.interp.addItem(v, k)
        self.interp.setToolTip("Tweening between the selected keys and the next key on each track")
        self.interp.activated.connect(self._interp)
        bar.addWidget(self.interp)
        for txt, tip, fn in (("Copy", "Copy selected keys (Ctrl+C in the timeline)", self.ac.copy),
                             ("Paste", "Paste keys at the playhead (Ctrl+V)", self.ac.paste),
                             ("Duplicate", "Duplicate selected keys at the playhead (Shift+D)", self.ac.duplicate),
                             ("Delete", "Delete selected keys (Delete)", self.ac.delete_selected)):
            b = self._tb(txt, tip)
            b.clicked.connect(fn)
            bar.addWidget(b)
        b = self._tb("+ Marker", "Add a marker at the playhead (right-click the ruler for more)")
        b.clicked.connect(lambda: self.dope.add_marker(self.ac.frame))
        bar.addWidget(b)
        bar.addStretch(1)
        for txt, tip, fac in (("−", "Zoom out (Ctrl+wheel)", 1 / 1.4), ("+", "Zoom in (Ctrl+wheel)", 1.4)):
            b = self._tb(txt, tip)
            b.setFixedWidth(26)
            b.clicked.connect(lambda _=False, f=fac: self.tv.zoom_at(f, self._view_center(), self.dope.left))
            bar.addWidget(b)
        b = self._tb("Fit", "Show the whole animation range")
        b.clicked.connect(self.fit)
        bar.addWidget(b)
        lay.addLayout(bar)
        self.stack = QStackedWidget()
        self.dope = DopeSheet(app, self.tv)
        from .graph_editor import GraphEditor
        self.graph = GraphEditor(app, self.tv, self.dope)
        self.stack.addWidget(self.dope)
        self.stack.addWidget(self.graph)
        lay.addWidget(self.stack, 1)
        self.only_sel.toggled.connect(lambda v: (setattr(self.dope, "only_selected", v), self.dope.update(),
                                                 self.graph.update()))
        self.show_hidden.toggled.connect(lambda v: (setattr(self.dope, "show_hidden", v), self.dope.update()))
        self.hbar = QScrollBar(Qt.Horizontal)
        self.hbar.setToolTip("Scroll the timeline (or Shift+wheel / middle-drag)")
        self.hbar.valueChanged.connect(self._hbar_moved)
        lay.addWidget(self.hbar)
        self.tv.changed.connect(self._sync_hbar)
        self.ac.animChanged.connect(self._sync_hbar)
        self.ac.frameChanged.connect(self._follow_playhead)
        self._sync_hbar()

    def _tb(self, text, tip, checkable=False):
        b = QToolButton()
        b.setText(text)
        b.setToolTip(tip)
        b.setCheckable(checkable)
        b.setProperty("textual", True)
        return b

    def _view_center(self):
        return self.dope.left + (self.dope.width() - self.dope.left) / 2

    def set_mode(self, mode):
        self.stack.setCurrentIndex(1 if mode == "graph" else 0)
        self.btn_graph.setChecked(mode == "graph")
        self.btn_dope.setChecked(mode != "graph")
        if mode == "graph":
            self.graph.fit_values()

    def fit(self):
        a = self.ac.active()
        lo, hi = (a.start, a.end) if a else (1, 120)
        if a is not None and a.channels:
            klo, khi = a.key_range()
            lo, hi = min(lo, klo), max(hi, khi)
        self.tv.fit(lo, hi, self.dope.width() - self.dope.left)
        if self.stack.currentIndex() == 1:
            self.graph.fit_values()

    def _interp(self, i):
        mode = self.interp.itemData(i)
        self.interp.setCurrentIndex(0)
        if mode:
            self.ac.set_interpolation(mode)

    def _range(self):
        a = self.ac.active()
        lo, hi = (a.start, a.end) if a else (1, 120)
        if a is not None and a.channels:
            klo, khi = a.key_range()
            lo, hi = min(lo, klo), max(hi, khi)
        return lo - 50, hi + 50

    def _sync_hbar(self):
        lo, hi = self._range()
        vis = max((self.dope.width() - self.dope.left) / self.tv.ppf, 1)
        self.hbar.blockSignals(True)
        self.hbar.setRange(int(lo * 10), int(max(hi - vis, lo) * 10))
        self.hbar.setPageStep(int(vis * 10))
        self.hbar.setValue(int(self.tv.first * 10))
        self.hbar.blockSignals(False)

    def _hbar_moved(self, v):
        self.tv.first = v / 10.0
        self.tv.changed.emit()

    def _follow_playhead(self, f):
        if not self.ac.playing:
            return
        w = self.dope.width() - self.dope.left
        x = self.tv.x(f, 0)
        if x < 0 or x > w:
            self.tv.first = f - 10 / self.tv.ppf
            self.tv.changed.emit()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._sync_hbar()
