"""Sky & Atmosphere panel: sky presets, sun position dial, clouds, fog, ambient light."""
from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import Qt, QPointF, QTimer, Signal, QRectF
from PySide6.QtGui import QPainter, QColor, QPen, QRadialGradient, QBrush, QFont
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QScrollArea, QCheckBox, QLabel, QPushButton,
                               QGridLayout, QSizePolicy)

from ..core.environment import SKY_PRESETS, apply_sky_preset
from ..core.scene import Scene
from ..core import mathutil as mu
from ..render.renderer import ViewSetup, RenderFlags
from .material_editor import array_to_pixmap
from .widgets import ColorButton, SliderField, section, hint


class SunDial(QWidget):
    """Top-down view of the sky dome. Drag the sun: centre = overhead, rim = horizon."""
    changed = Signal(float, float)   # azimuth, elevation

    def __init__(self):
        super().__init__()
        self.az = 135.0
        self.el = 35.0
        self.setFixedSize(150, 150)
        self.setToolTip("Drag the sun to position it. Centre = directly overhead, edge = on the horizon.\n"
                        "N/S/E/W show compass directions (S faces the default camera).")
        self.setCursor(Qt.CrossCursor)

    def set_sun(self, az, el):
        self.az, self.el = az, el
        self.update()

    def _center(self):
        return QPointF(self.width() / 2, self.height() / 2), min(self.width(), self.height()) / 2 - 12

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c, r = self._center()
        g = QRadialGradient(c, r)
        g.setColorAt(0, QColor("#2d5fa8"))
        g.setColorAt(0.85, QColor("#9cc3e6"))
        g.setColorAt(1, QColor("#e9d7b5"))
        p.setPen(QPen(QColor("#111"), 1.5))
        p.setBrush(QBrush(g))
        p.drawEllipse(c, r, r)
        p.setPen(QPen(QColor(255, 255, 255, 70), 1))
        p.setBrush(Qt.NoBrush)
        for k in (1 / 3, 2 / 3):
            p.drawEllipse(c, r * k, r * k)
        p.drawLine(QPointF(c.x() - r, c.y()), QPointF(c.x() + r, c.y()))
        p.drawLine(QPointF(c.x(), c.y() - r), QPointF(c.x(), c.y() + r))
        f = QFont("Segoe UI", 7)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#dfe3e8"))
        for t, dx, dy in (("N", 0, -1), ("S", 0, 1), ("E", 1, 0), ("W", -1, 0)):
            p.drawText(QRectF(c.x() + dx * (r + 7) - 8, c.y() + dy * (r + 7) - 8, 16, 16), Qt.AlignCenter, t)
        rr = r * (1 - max(min(self.el, 90), -10) / 90.0)
        a = math.radians(self.az)
        sx = c.x() + math.sin(a) * rr
        sy = c.y() + math.cos(a) * rr
        sun = QRadialGradient(QPointF(sx, sy), 10)
        sun.setColorAt(0, QColor("#fffbe0"))
        sun.setColorAt(1, QColor("#f5a623" if self.el > 0 else "#7a5a30"))
        p.setPen(QPen(QColor("#5a3d00"), 1))
        p.setBrush(QBrush(sun))
        p.drawEllipse(QPointF(sx, sy), 9, 9)

    def _set_from(self, pos):
        c, r = self._center()
        dx = pos.x() - c.x()
        dy = pos.y() - c.y()
        d = min(math.hypot(dx, dy), r)
        self.el = 90.0 * (1 - d / r)
        self.az = math.degrees(math.atan2(dx, dy)) % 360
        self.update()
        self.changed.emit(self.az, self.el)

    def mousePressEvent(self, e):
        self._set_from(e.position())

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.LeftButton:
            self._set_from(e.position())


class EnvironmentPanel(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.doc = app.doc
        self._updaters = []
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

        self.preview = QLabel()
        self.preview.setFixedHeight(96)
        self.preview.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setStyleSheet("background:#1b1c1f; border:1px solid #111; border-radius:4px;")
        self.preview.setToolTip("Sky preview, looking toward the sun")
        lay.addWidget(self.preview)

        box, form = section("Sky Presets")
        grid = QGridLayout()
        grid.setSpacing(3)
        for i, name in enumerate(SKY_PRESETS):
            b = QPushButton(name)
            b.setToolTip(f"Apply the '{name}' sky, sun, cloud and fog settings")
            b.clicked.connect(lambda _=False, n=name: self._preset(n))
            grid.addWidget(b, i // 2, i % 2)
        form.addRow(grid)
        lay.addWidget(box)

        env = lambda: self.doc.scene.environment

        box, form = section("Sun")
        sun_on = self._check(form, "Sun shines on the scene", "sun_enabled",
                             "The sky's sun acts as the main light. Turn off for night or studio scenes.")
        dial_row = QHBoxLayout()
        self.dial = SunDial()
        self.dial.changed.connect(self._dial_changed)
        dial_row.addStretch(1)
        dial_row.addWidget(self.dial)
        dial_row.addStretch(1)
        form.addRow(dial_row)
        self._updaters.append(lambda: self.dial.set_sun(env().sun_azimuth, env().sun_elevation))
        self._slider(form, "Azimuth:", "sun_azimuth", 0, 360, 1, "Compass direction of the sun (degrees)")
        self._slider(form, "Elevation:", "sun_elevation", -20, 90, 1, "Height of the sun above the horizon (degrees)")
        self._slider(form, "Intensity:", "sun_intensity", 0, 10, 2, "Brightness of sunlight", soft_max=6)
        self._slider(form, "Disk size:", "sun_size", 0.2, 10, 2, "Apparent size of the sun disc in the sky")
        self._check(form, "Sun casts shadows", "sun_shadows")
        self._slider(form, "Shadow softness:", "sun_softness", 0, 5, 2, "Blurs the edges of sun shadows")
        lay.addWidget(box)

        box, form = section("Sky Colours")
        auto = self._check(form, "Automatic atmosphere (colours follow the sun)", "auto_atmosphere",
                           "Sky and sunlight colours change with the time of day: blue at noon, gold at sunset.")
        self._zen = self._color(form, "Zenith (top):", "sky_zenith")
        self._hor = self._color(form, "Horizon:", "sky_horizon")
        self._sun_col = self._color(form, "Sun colour:", "sun_color")
        self._color(form, "Ground:", "ground_color", "Colour of the ground below the horizon")
        self._slider(form, "Horizon height:", "horizon_offset", -0.4, 0.4, 3, "Raise or lower the horizon line")
        self._slider(form, "Exposure:", "exposure", 0.1, 4, 2, "Overall brightness of the image")

        def upd_auto():
            a = env().auto_atmosphere
            for b in (self._zen, self._hor, self._sun_col):
                b.setEnabled(not a)
        self._updaters.append(upd_auto)
        lay.addWidget(box)

        box, form = section("Clouds")
        self._check(form, "Show clouds", "clouds_enabled")
        self._slider(form, "Cover:", "cloud_cover", 0, 1, 2, "How much of the sky is cloudy")
        self._slider(form, "Scale:", "cloud_scale", 0.1, 5, 2, "Cloud size: higher values = smaller clouds")
        self._slider(form, "Softness:", "cloud_softness", 0.02, 1, 2, "Fluffy vs. crisp cloud edges")
        self._color(form, "Colour:", "cloud_color")
        self._slider(form, "Variation seed:", "cloud_seed", 0, 100, 1, "Changes the cloud pattern")
        lay.addWidget(box)

        box, form = section("Fog and Haze")
        self._check(form, "Enable fog", "fog_enabled", "Distance haze; essential for Bryce-style depth")
        self._slider(form, "Density:", "fog_density", 0, 0.2, 4, "Thickness of the fog", soft_max=0.06)
        self._slider(form, "Height falloff:", "fog_height", 0, 1, 3, "Higher values keep fog low in valleys")
        fa = self._check(form, "Fog colour matches the horizon", "fog_auto_color")
        self._fogc = self._color(form, "Fog colour:", "fog_color")
        self._updaters.append(lambda: self._fogc.setEnabled(not env().fog_auto_color))
        lay.addWidget(box)

        box, form = section("Ambient Light")
        self._slider(form, "Intensity:", "ambient_intensity", 0, 3, 2, "Soft fill light from the sky in every direction")
        self._color(form, "Tint:", "ambient_color")
        form.addRow(hint("Ambient light brightens shadows. Lower it for dramatic contrast."))
        lay.addWidget(box)
        lay.addStretch(1)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._render_preview)
        self.doc.sceneChanged.connect(self.refresh)
        self.refresh()

    # ------------------------------------------------------------ helpers
    def _commit(self, label, key):
        self.doc.commit(label, merge_key=key)

    def _set(self, field, value):
        setattr(self.doc.scene.environment, field, value)
        self._commit("Sky: " + field.replace("_", " "), "env:" + field)

    def _slider(self, form, label, field, lo, hi, dec, tip="", soft_max=None):
        s = SliderField(lo, hi, getattr(self.doc.scene.environment, field), decimals=dec, soft_max=soft_max)
        s.setToolTip(tip)
        s.valueChanged.connect(lambda v: self._set(field, float(v)))
        form.addRow(label, s)
        self._updaters.append(lambda: s.setValue(getattr(self.doc.scene.environment, field)))
        return s

    def _check(self, form, text, field, tip=""):
        c = QCheckBox(text)
        c.setToolTip(tip)
        c.toggled.connect(lambda v: self._set(field, bool(v)))
        form.addRow(c)

        def upd():
            c.blockSignals(True)
            c.setChecked(bool(getattr(self.doc.scene.environment, field)))
            c.blockSignals(False)
        self._updaters.append(upd)
        return c

    def _color(self, form, label, field, tip=""):
        b = ColorButton(getattr(self.doc.scene.environment, field), tip=tip or "Click to choose a colour")
        b.colorChanged.connect(lambda c: self._set(field, tuple(c)))
        form.addRow(label, b)
        self._updaters.append(lambda: b.setColor(getattr(self.doc.scene.environment, field)))
        return b

    def _dial_changed(self, az, el):
        e = self.doc.scene.environment
        e.sun_azimuth = round(az, 1)
        e.sun_elevation = round(el, 1)
        self._commit("Move Sun", "env:sun_dial")

    def _preset(self, name):
        apply_sky_preset(self.doc.scene.environment, name)
        self.doc.commit(f"Sky Preset: {name}")
        if self.app.viewport.shading in ("solid", "wire"):
            self.app.set_shading("rendered")

    def refresh(self):
        for u in self._updaters:
            try:
                u()
            except Exception:
                pass
        self._timer.start(120)

    def _render_preview(self):
        vp = self.app.viewport
        if vp.renderer is None or not self.isVisible():
            return
        w = max(self.preview.width() - 4, 64)
        h = 92
        sc = Scene()
        sc.environment = self.doc.scene.environment.copy()
        env = sc.environment
        az = math.radians(env.sun_azimuth)
        look = np.array([math.sin(az), 0.18, math.cos(az)])
        eye = np.array([0.0, 1.0, 0.0])
        view = mu.look_at(eye, eye + look)
        proj = mu.perspective(60, w / h, 0.1, 1000)
        try:
            vp.makeCurrent()
            arr = vp.renderer.render_to_array(sc, ViewSetup(view, proj, eye, w, h),
                                              RenderFlags(mode="rendered", fog=True, reflections=False))
            vp.doneCurrent()
        except Exception as e:  # pragma: no cover
            self.preview.setText(str(e))
            return
        self.preview.setPixmap(array_to_pixmap(arr[..., :3]))

    def showEvent(self, e):
        super().showEvent(e)
        self._timer.start(50)
