"""Animation properties panel (right side of the Animation workspace)."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, QPointF, QRectF
from PySide6.QtGui import QPainter, QColor, QPen, QPainterPath
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QComboBox, QPushButton, QLabel, QDoubleSpinBox,
                               QCheckBox, QScrollArea, QInputDialog, QGridLayout, QToolButton, QSpinBox,
                               QMessageBox)

from ..anim import editing as ed
from ..anim.interp import cubic_bezier, EASINGS
from ..anim.model import INTERPOLATIONS, PROPS, prop_applies, DEFAULT_BEZIER
from ..anim.presets import PRESETS
from .icons import icon
from .widgets import section, hint, heading

FPS_CHOICES = ["12", "24", "30", "48", "60"]
SPEEDS = [("0.25×", 0.25), ("0.5×", 0.5), ("1× (normal)", 1.0), ("1.5×", 1.5), ("2×", 2.0)]


class EasePreview(QWidget):
    """Little picture of the easing curve of the selected key segment."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(120, 80)
        self.mode = "ease_in_out"
        self.bezier = DEFAULT_BEZIER

    def set_curve(self, mode, bezier):
        self.mode, self.bezier = mode, bezier
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#1b1c1f"))
        m = 10
        w, h = self.width() - 2 * m, self.height() - 2 * m
        p.setPen(QPen(QColor(255, 255, 255, 30), 1))
        p.drawRect(QRectF(m, m, w, h))
        path = QPainterPath()
        for i in range(61):
            t = i / 60
            if self.mode == "constant":
                y = 0.0 if t < 1 else 1.0
            elif self.mode == "bezier":
                y = cubic_bezier(t, *self.bezier)
            elif self.mode in EASINGS:
                y = EASINGS[self.mode](t)
            else:
                y = 3 * t * t - 2 * t ** 3
            pt = QPointF(m + t * w, m + (1 - y) * h)
            path.moveTo(pt) if i == 0 else path.lineTo(pt)
        p.setPen(QPen(QColor("#f0a540"), 2))
        p.drawPath(path)
        if self.mode == "bezier":
            x1, y1, x2, y2 = self.bezier
            for (ax, ay), (hx, hy) in (((0, 0), (x1, y1)), ((1, 1), (x2, y2))):
                a = QPointF(m + ax * w, m + (1 - ay) * h)
                b = QPointF(m + hx * w, m + (1 - hy) * h)
                p.setPen(QPen(QColor(255, 255, 255, 120), 1))
                p.drawLine(a, b)
                p.setBrush(QColor("white"))
                p.drawEllipse(b, 3, 3)


class AnimationPanel(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.ac = app.anim
        self.doc = app.doc
        self._loading = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)
        scroll.setWidget(w)

        # ---------------------------------------------------------- animations
        box, form = section("Animation")
        self.anim_combo = QComboBox()
        self.anim_combo.setToolTip("Each animation (Idle, Walk, Door Open…) has its own keyframes and timeline")
        self.anim_combo.activated.connect(lambda i: self.ac.set_active(self.anim_combo.itemData(i)))
        form.addRow("Current:", self.anim_combo)
        row = QGridLayout()
        row.setSpacing(3)
        for i, (txt, tip, fn) in enumerate((("New", "Create a new, empty animation", self._new),
                             ("Duplicate", "Copy this animation (keys included)", self._dup),
                             ("Rename", "Rename this animation", self._rename),
                             ("Delete", "Delete this animation and its keyframes", self._delete))):
            b = QPushButton(txt)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            row.addWidget(b, i // 2, i % 2)
        form.addRow(row)
        lay.addWidget(box)

        # ------------------------------------------------------------ settings
        box, form = section("Timing and Playback")
        self.fps = QComboBox()
        self.fps.setEditable(True)
        self.fps.addItems(FPS_CHOICES)
        self.fps.setToolTip("Frames per second. Pick one or type a custom rate.")
        self.fps.activated.connect(lambda _: self._fps())
        self.fps.lineEdit().editingFinished.connect(self._fps)
        form.addRow("Frame rate (FPS):", self.fps)
        self.start = QSpinBox()
        self.end = QSpinBox()
        for sp in (self.start, self.end):
            sp.setRange(-100000, 100000)
            sp.setKeyboardTracking(False)
        self.start.valueChanged.connect(lambda v: self._set("start", float(v)))
        self.end.valueChanged.connect(lambda v: self._set("end", float(v)))
        rr = QHBoxLayout()
        rr.addWidget(self.start)
        rr.addWidget(QLabel("to"))
        rr.addWidget(self.end)
        form.addRow("Frames:", rr)
        self.duration = QLabel()
        self.duration.setProperty("hint", True)
        form.addRow("", self.duration)
        self.loop = QCheckBox("Loop playback")
        self.loop.toggled.connect(lambda v: self._set("loop", bool(v)))
        form.addRow(self.loop)
        self.speed = QComboBox()
        for t, v in SPEEDS:
            self.speed.addItem(t, v)
        self.speed.setToolTip("Playback speed (does not change the keyframes)")
        self.speed.activated.connect(lambda i: self._set("speed", self.speed.itemData(i)))
        form.addRow("Playback speed:", self.speed)
        self.default_interp = QComboBox()
        for k, v in INTERPOLATIONS.items():
            self.default_interp.addItem(v, k)
        self.default_interp.setToolTip("Interpolation given to newly inserted keys")
        self.default_interp.activated.connect(lambda i: self._set("default_interp", self.default_interp.itemData(i)))
        form.addRow("New keys use:", self.default_interp)
        r2 = QHBoxLayout()
        b = QPushButton("Range = keys")
        b.setToolTip("Set start/end to the first and last keyframe")
        b.clicked.connect(self._range_from_keys)
        r2.addWidget(b)
        b = QPushButton("Make loopable")
        b.setToolTip("Copy each track's first key to the end frame so the animation loops seamlessly")
        b.clicked.connect(self._make_loop)
        r2.addWidget(b)
        form.addRow(r2)
        lay.addWidget(box)

        # ------------------------------------------------------- selected keys
        box, form = section("Selected Keyframes")
        self.sel_info = QLabel()
        form.addRow(self.sel_info)
        self.k_frame = QDoubleSpinBox()
        self.k_frame.setRange(-100000, 100000)
        self.k_frame.setDecimals(2)
        self.k_frame.setKeyboardTracking(False)
        self.k_frame.valueChanged.connect(self._key_frame)
        form.addRow("Frame:", self.k_frame)
        self.k_value = QDoubleSpinBox()
        self.k_value.setRange(-1e7, 1e7)
        self.k_value.setDecimals(4)
        self.k_value.setKeyboardTracking(False)
        self.k_value.valueChanged.connect(self._key_value)
        form.addRow("Value:", self.k_value)
        self.k_interp = QComboBox()
        for k, v in INTERPOLATIONS.items():
            self.k_interp.addItem(v, k)
        self.k_interp.setToolTip("How values move from these keys to the next key on each track")
        self.k_interp.activated.connect(lambda i: self.ac.set_interpolation(self.k_interp.itemData(i)))
        form.addRow("Interpolation:", self.k_interp)
        brow = QHBoxLayout()
        self.preview = EasePreview()
        brow.addWidget(self.preview)
        grid = QGridLayout()
        self.bz = []
        for i, name in enumerate(("Out X", "Out Y", "In X", "In Y")):
            sp = QDoubleSpinBox()
            sp.setRange(-3, 4)
            sp.setDecimals(2)
            sp.setSingleStep(0.05)
            sp.setKeyboardTracking(False)
            sp.valueChanged.connect(self._bezier)
            grid.addWidget(QLabel(name), i // 2 * 2, i % 2)
            grid.addWidget(sp, i // 2 * 2 + 1, i % 2)
            self.bz.append(sp)
        brow.addLayout(grid)
        form.addRow(brow)
        self.bz_hint = hint("Bezier handles: Out = leaving this key (acceleration), In = arriving at the next "
                            "key (deceleration). Also draggable in the Graph Editor.")
        form.addRow(self.bz_hint)
        lay.addWidget(box)

        # ----------------------------------------------------------- object keys
        box, self.obj_form = section("Keyframe the Selected Object")
        self.obj_title = QLabel()
        self.obj_form.addRow(self.obj_title)
        self.prop_grid = QGridLayout()
        self.prop_grid.setSpacing(3)
        self.obj_form.addRow(self.prop_grid)
        row = QHBoxLayout()
        b = QPushButton(icon("record"), " Key All Transforms (K)")
        b.setProperty("accent", True)
        b.clicked.connect(lambda: self.ac.insert_keys())
        row.addWidget(b)
        b = QPushButton("Remove Keys Here")
        b.setToolTip("Delete the selected object's keys on the current frame (Alt+K)")
        b.clicked.connect(lambda: self.ac.remove_keys_here())
        row.addWidget(b)
        self.obj_form.addRow(row)
        self.quat = QCheckBox("Shortest-path rotation (quaternion)")
        self.quat.setToolTip("Interpolate this object's orientation along the shortest arc instead of per-axis "
                             "angles. Best when all three rotation axes are keyed together.")
        self.quat.toggled.connect(self._quat)
        self.obj_form.addRow(self.quat)
        lay.addWidget(box)

        # -------------------------------------------------------------- presets
        box, form = section("Animation Presets")
        self.preset = QComboBox()
        for k, (label, tip, dur, amt) in PRESETS.items():
            self.preset.addItem(label, k)
            self.preset.setItemData(self.preset.count() - 1, tip, Qt.ToolTipRole)
        self.preset.currentIndexChanged.connect(self._preset_defaults)
        form.addRow("Preset:", self.preset)
        self.p_dur = QSpinBox()
        self.p_dur.setRange(2, 10000)
        self.p_dur.setSuffix(" frames")
        form.addRow("Length:", self.p_dur)
        self.p_amt = QDoubleSpinBox()
        self.p_amt.setRange(-10000, 10000)
        self.p_amt.setDecimals(2)
        form.addRow("Amount:", self.p_amt)
        b = QPushButton("Apply Preset at Playhead")
        b.setToolTip("Writes ordinary keyframes on the selected objects starting at the current frame; "
                     "edit them freely afterwards")
        b.clicked.connect(lambda: self.ac.apply_preset(self.preset.currentData(), self.p_dur.value(),
                                                       self.p_amt.value()))
        form.addRow(b)
        self._preset_defaults()
        lay.addWidget(box)

        b = QPushButton(icon("render"), "  Render Animation…")
        b.clicked.connect(self.app.render_animation)
        lay.addWidget(b)
        lay.addStretch(1)

        self._pending = False
        for sig in (self.ac.animChanged, self.ac.selectionChanged, self.ac.frameChanged, self.doc.selectionChanged):
            sig.connect(self.refresh)
        self.refresh()

    # ----------------------------------------------------------- actions
    def _new(self):
        name, ok = QInputDialog.getText(self, "New Animation", "Name (e.g. Idle, Walk, Door Open):", text="Animation")
        if ok:
            self.ac.new_animation(name.strip() or "Animation")

    def _dup(self):
        a = self.ac.active()
        if a is not None:
            self.ac.new_animation(copy_from=a)

    def _rename(self):
        a = self.ac.active()
        if a is None:
            return
        name, ok = QInputDialog.getText(self, "Rename Animation", "Name:", text=a.name)
        if ok:
            self.ac.rename_animation(name)

    def _delete(self):
        a = self.ac.active()
        if a is None:
            return
        if QMessageBox.question(self, "Delete Animation", f"Delete the animation '{a.name}' and all its keyframes?\n"
                                "(You can undo this.)") == QMessageBox.Yes:
            self.ac.delete_animation()

    def _set(self, field, value):
        if self._loading:
            return
        self.ac.set_setting(field, value)
        if field in ("start", "end"):
            self.app.timeline.fit()

    def _fps(self):
        if self._loading:
            return
        try:
            v = float(self.fps.currentText())
            if 1 <= v <= 1000:
                self._set("fps", v)
                return
        except ValueError:
            pass
        a = self.ac.active()
        self.fps.setEditText(f"{a.fps:g}" if a else "24")

    def _range_from_keys(self):
        a = self.ac.active()
        if a is None or not a.channels:
            return
        lo, hi = a.key_range()

        def run(an):
            an.start, an.end = float(lo), float(hi)
        self.ac.edit("Range from Keys", run)
        self.app.timeline.fit()

    def _make_loop(self):
        a = self.ac.active()
        if a is None:
            return
        cids = list({c for c, _ in self.ac.sel}) or list(a.channels)
        self.ac.edit("Make Loopable", lambda an: ed.make_loop(an, cids))

    def _single(self):
        a = self.ac.active()
        if a is None or len(self.ac.sel) != 1:
            return None
        cid, f = next(iter(self.ac.sel))
        return cid, f

    def _key_frame(self, v):
        s = self._single()
        if s and not self._loading:
            cid, f = s
            self.ac.edit("Key Frame", lambda a: {ed.set_key_frame_value(a, cid, f, new_frame=v,
                                                                       snap=self.ac.snap_frames)})

    def _key_value(self, v):
        s = self._single()
        if s and not self._loading:
            cid, f = s
            self.ac.edit("Key Value", lambda a: {ed.set_key_frame_value(a, cid, f, new_value=v)},
                         merge_key=f"keyval:{cid}:{f}")

    def _bezier(self, *_):
        if self._loading:
            return
        vals = tuple(sp.value() for sp in self.bz)
        self.ac.set_interpolation("bezier", vals)

    def _quat(self, on):
        if self._loading:
            return
        oid = self.doc.selection[-1] if self.doc.selection else None
        if oid is None:
            return

        def run(a):
            if on:
                a.quat_rotation.add(oid)
            else:
                a.quat_rotation.discard(oid)
        self.ac.ensure_active()
        self.ac.edit("Rotation Mode", run)

    def _preset_defaults(self, *_):
        k = self.preset.currentData()
        if k in PRESETS:
            _, tip, dur, amt = PRESETS[k]
            self.p_dur.setValue(int(dur))
            self.p_amt.setValue(float(amt))
            self.preset.setToolTip(tip)

    # ----------------------------------------------------------- refresh
    def refresh(self, *_):
        if not self._pending:
            self._pending = True
            QTimer.singleShot(0, self._refresh)

    def _refresh(self):
        self._pending = False
        self._loading = True
        try:
            self._refresh_inner()
        finally:
            self._loading = False

    def _refresh_inner(self):
        sc = self.doc.scene
        a = self.ac.active()
        self.anim_combo.clear()
        for an in sc.animations:
            self.anim_combo.addItem(an.name, an.id)
        if a is None:
            self.anim_combo.addItem("(none yet: inserting a key creates one)", None)
        else:
            self.anim_combo.setCurrentIndex(max(self.anim_combo.findData(a.id), 0))
        if a is not None:
            if not self.fps.hasFocus():
                self.fps.setEditText(f"{a.fps:g}")
            for sp, v in ((self.start, a.start), (self.end, a.end)):
                if not sp.hasFocus():
                    sp.setValue(int(round(v)))
            self.loop.setChecked(a.loop)
            idx = self.speed.findData(a.speed)
            if idx < 0:
                self.speed.addItem(f"{a.speed:g}×", a.speed)
                idx = self.speed.count() - 1
            self.speed.setCurrentIndex(idx)
            self.default_interp.setCurrentIndex(max(self.default_interp.findData(a.default_interp), 0))
            frames = a.end - a.start + 1
            self.duration.setText(f"{frames:g} frames = {frames / max(a.fps, 1e-6):.2f} s at {a.fps:g} fps")
        # selected keys
        keys = ed.selected_keys(a, self.ac.sel) if a else []
        n = len(keys)
        self.sel_info.setText("No keyframes selected: click keys in the timeline." if n == 0 else
                              f"{n} keyframe(s) selected" + (" (frame/value editable)" if n == 1 else ""))
        single = n == 1
        self.k_frame.setEnabled(single)
        self.k_value.setEnabled(single)
        if single:
            cid, k = keys[0]
            if not self.k_frame.hasFocus():
                self.k_frame.setValue(k.frame)
            if not self.k_value.hasFocus():
                self.k_value.setValue(k.value)
        self.k_interp.setEnabled(n > 0)
        if n:
            modes = {k.interp for _, k in keys}
            k0 = keys[0][1]
            self.k_interp.setCurrentIndex(self.k_interp.findData(k0.interp) if len(modes) == 1 else -1)
            self.preview.set_curve(k0.interp, k0.bezier)
            is_bz = modes == {"bezier"}
            for sp, v in zip(self.bz, k0.bezier):
                sp.setEnabled(n > 0)
                if not sp.hasFocus():
                    sp.setValue(v)
        for sp in self.bz:
            sp.setEnabled(n > 0)
        # object keys
        while self.prop_grid.count():
            it = self.prop_grid.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        o = self.doc.active
        if o is None or o.id not in sc.objects:
            self.obj_title.setText("Select an object in the viewport or Scene list.")
            self.quat.setEnabled(False)
            return
        self.obj_title.setText(f"<b>{o.name}</b> at frame {self.ac.frame:g}   "
                               "<span style='color:#9aa1aa'>◆ keyed here · ◇ animated · ○ not animated</span>")
        props = [p for p in ("position", "rotation", "scale", "visible", "light.intensity", "light.color",
                             "camera.focal_length") if prop_applies(p, o)]
        targets = [("object", o.id, p) for p in props]
        if o.material and o.material in sc.materials:
            targets += [("material", o.material, "material.color"), ("material", o.material, "material.opacity")]
        for r, (kind, tid, p) in enumerate(targets):
            state = self.ac.key_state(kind, tid, p)
            sym = {"key": "◆", "anim": "◇"}.get(state, "○")
            b = QToolButton()
            b.setText(f"{sym}  Key {PROPS[p][0]}")
            b.setProperty("textual", True)
            b.setToolButtonStyle(Qt.ToolButtonTextOnly)
            b.setStyleSheet("QToolButton { text-align: left; }" + (
                "QToolButton { color: #f4d35e; font-weight: bold; }" if state == "key" else
                "QToolButton { color: #7be07b; }" if state == "anim" else ""))
            b.setToolTip(f"Insert a keyframe for {PROPS[p][0].lower()} at frame {self.ac.frame:g} "
                         "(only this property is keyed)")
            b.setSizePolicy(b.sizePolicy().horizontalPolicy().Expanding, b.sizePolicy().verticalPolicy())
            b.clicked.connect(lambda _=False, pp=p: self.ac.insert_keys(props=[pp], label=f"Key {PROPS[pp][0]}"))
            self.prop_grid.addWidget(b, r, 0)
            x = QToolButton()
            x.setText("✕")
            x.setToolTip(f"Remove the {PROPS[p][0].lower()} key on this frame")
            x.setEnabled(state == "key")
            x.clicked.connect(lambda _=False, pp=p: self.ac.remove_keys_here(props=[pp]))
            self.prop_grid.addWidget(x, r, 1)
        self.quat.setEnabled(True)
        self.quat.setChecked(bool(a and o.id in a.quat_rotation))
