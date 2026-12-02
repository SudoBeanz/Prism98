"""Terrain Editor: presets, shape sliders, live 2D preview and live viewport updates."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt, QTimer, QSize
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QGridLayout,
                               QSpinBox, QToolButton, QSizePolicy, QCheckBox)

from ..terrain.generator import (PRESETS, PRESET_DEFAULTS, generate_heights, heights_to_mesh, preview_image)
from .icons import icon
from .material_editor import array_to_pixmap
from .widgets import SliderField, section, hint, heading


class TerrainEditor(QWidget):
    FIELDS = [
        ("height", "Terrain height", 0.1, 60, 2, 25, "Maximum elevation of the landscape (world units)"),
        ("mountain_height", "Mountain height", 0, 2, 2, None, "How tall the mountain ridges rise above the base land"),
        ("mountain_frequency", "Mountain frequency", 0.1, 5, 2, None, "Number of mountain ranges/features across the terrain"),
        ("roughness", "Roughness", 0, 1, 2, None, "Jaggedness: low = smooth and rolling, high = rugged"),
        ("noise_scale", "Noise scale", 0.1, 6, 2, None, "Size of the base land bumps (higher = more, smaller bumps)"),
        ("erosion", "Erosion", 0, 1, 2, None, "Carves river valleys and wears down steep slopes"),
        ("smoothing", "Smoothing", 0, 10, 0, None, "Blur passes that soften the surface"),
        ("size", "Terrain size", 2, 400, 1, 120, "Width and depth of the terrain (world units)"),
        ("resolution", "Resolution", 16, 512, 0, None, "Grid detail: more = finer terrain but slower"),
    ]

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.doc = app.doc
        self.target = None
        self._widgets = {}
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
        self.title = heading("Terrain Editor")
        lay.addWidget(self.title)
        self.info = hint("")
        lay.addWidget(self.info)

        self.empty_box = QWidget()
        el = QVBoxLayout(self.empty_box)
        el.setContentsMargins(0, 0, 0, 0)
        el.addWidget(hint("Select a terrain object to edit it, or create a new one:"))
        g = QGridLayout()
        for i, k in enumerate(PRESETS):
            b = QPushButton(icon("terrain"), " " + PRESETS[k])
            b.clicked.connect(lambda _=False, key=k: self._create(key))
            b.setToolTip(f"Create a new {PRESETS[k].lower()} terrain")
            g.addWidget(b, i // 2, i % 2)
        el.addLayout(g)
        lay.addWidget(self.empty_box)

        self.edit_box = QWidget()
        ed = QVBoxLayout(self.edit_box)
        ed.setContentsMargins(0, 0, 0, 0)
        ed.setSpacing(6)
        prow = QHBoxLayout()
        self.preview = QLabel()
        self.preview.setFixedSize(180, 180)
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setStyleSheet("background:#1b1c1f; border:1px solid #111; border-radius:4px;")
        self.preview.setToolTip("Top-down preview of the terrain (updates as you drag)")
        prow.addStretch(1)
        prow.addWidget(self.preview)
        prow.addStretch(1)
        ed.addLayout(prow)
        self.live = QCheckBox("Update the 3D viewport live")
        self.live.setChecked(True)
        self.live.setToolTip("When off, the viewport terrain only updates when you click Apply")
        ed.addWidget(self.live)

        box, form = section("Landscape Type")
        g = QGridLayout()
        g.setSpacing(3)
        self.preset_buttons = {}
        for i, k in enumerate(PRESETS):
            b = QPushButton(PRESETS[k])
            b.setCheckable(True)
            b.setToolTip(f"Reshape as {PRESETS[k].lower()} (keeps the seed and size)")
            b.clicked.connect(lambda _=False, key=k: self._set_preset(key))
            g.addWidget(b, i // 2, i % 2)
            self.preset_buttons[k] = b
        form.addRow(g)
        ed.addWidget(box)

        box, form = section("Shape")
        for key, label, lo, hi, dec, soft, tip in self.FIELDS:
            integer = key in ("smoothing", "resolution")
            s = SliderField(lo, hi, 0, decimals=dec, integer=integer, soft_max=soft)
            s.setToolTip(tip)
            s.valueChanged.connect(lambda v, k=key: self._changed(k, v))
            form.addRow(label + ":", s)
            self._widgets[key] = s
        seed_row = QHBoxLayout()
        self.seed = QSpinBox()
        self.seed.setRange(0, 999999)
        self.seed.setKeyboardTracking(False)
        self.seed.setToolTip("Random seed: each number gives a different landscape with the same settings")
        self.seed.valueChanged.connect(lambda v: self._changed("seed", v))
        dice = QToolButton()
        dice.setText("🎲 Randomize")
        dice.setToolButtonStyle(Qt.ToolButtonTextOnly)
        dice.setToolTip("Pick a random seed for a brand new landscape")
        dice.clicked.connect(self._randomize)
        seed_row.addWidget(self.seed, 1)
        seed_row.addWidget(dice)
        form.addRow("Seed:", seed_row)
        ed.addWidget(box)
        apply = QPushButton("Apply to Terrain")
        apply.setProperty("accent", True)
        apply.setToolTip("Rebuild the 3D terrain with the current settings")
        apply.clicked.connect(lambda: self._apply(force=True))
        ed.addWidget(apply)
        ed.addWidget(hint("Colours (grass, rock, snow) come from the terrain's material: open the Materials panel "
                          "to change the elevation bands."))
        lay.addWidget(self.edit_box)
        lay.addStretch(1)

        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.timeout.connect(self._update_preview)
        self._apply_timer = QTimer(self)
        self._apply_timer.setSingleShot(True)
        self._apply_timer.timeout.connect(self._apply)
        self.doc.selectionChanged.connect(self.sync)
        self.doc.sceneChanged.connect(self.sync)
        self._last_settings = None
        self.sync()

    # ----------------------------------------------------------- target
    def _target(self):
        a = self.doc.active
        return a if (a is not None and a.kind == "terrain" and a.terrain is not None) else None

    def sync(self):
        t = self._target()
        self.empty_box.setVisible(t is None)
        self.edit_box.setVisible(t is not None)
        if t is None:
            self.title.setText("Terrain Editor")
            self.info.setText("")
            self.target = None
            return
        self.target = t.id
        self.title.setText(f"Terrain Editor: {t.name}")
        s = t.terrain
        self.info.setText(f"{PRESETS.get(s.preset, s.preset)} · {s.resolution}×{s.resolution} grid · "
                          f"{t.mesh.n_faces:,} faces")
        for key, w in self._widgets.items():
            w.setValue(getattr(s, key))
        if not self.seed.hasFocus():
            self.seed.blockSignals(True)
            self.seed.setValue(s.seed)
            self.seed.blockSignals(False)
        for k, b in self.preset_buttons.items():
            b.setChecked(k == s.preset)
        key = repr(s.to_dict())
        if key != self._last_settings:
            self._last_settings = key
            self._preview_timer.start(30)

    def _create(self, preset):
        from ..app import operations as ops
        ops.add_terrain(self.doc, preset)
        self.app.viewport.frame_selected()
        if self.app.viewport.shading == "solid":
            self.app.set_shading("material")

    # ---------------------------------------------------------- changes
    def _obj(self):
        return self.doc.scene.objects.get(self.target) if self.target else None

    def _changed(self, key, value):
        o = self._obj()
        if o is None or o.terrain is None:
            return
        cur = getattr(o.terrain, key)
        value = type(cur)(value)
        if cur == value:
            return
        setattr(o.terrain, key, value)
        self._preview_timer.start(25)
        if self.live.isChecked():
            self._apply_timer.start(250 if key != "resolution" else 500)

    def _set_preset(self, key):
        o = self._obj()
        if o is None:
            return
        s = o.terrain
        s.preset = key
        for k, v in PRESET_DEFAULTS.get(key, {}).items():
            setattr(s, k, v)
        self._apply(force=True)

    def _randomize(self):
        o = self._obj()
        if o is None:
            return
        o.terrain.seed = int(np.random.default_rng().integers(1, 999999))
        self._apply(force=True)

    def _apply(self, force=False):
        o = self._obj()
        if o is None:
            return
        s = o.terrain
        h = generate_heights(s)
        o.mesh = heights_to_mesh(h, s.size)
        self.doc.commit("Edit Terrain", merge_key=f"terrain:{o.id}")

    def _update_preview(self):
        o = self._obj()
        if o is None:
            return
        s = o.terrain
        res = 128
        h = generate_heights(s, res)
        mat = self.doc.scene.material_of(o)
        if mat is not None and mat.kind == "terrain":
            colors = (mat.t_grass, mat.t_dirt, mat.t_rock, mat.t_snow)
            levels = (mat.t_dirt_level, mat.t_rock_level, mat.t_snow_level, mat.t_blend)
        else:
            colors = ((0.3, 0.45, 0.18), (0.45, 0.36, 0.24), (0.42, 0.4, 0.38), (0.95, 0.96, 0.98))
            levels = (0.22, 0.55, 0.8, 0.06)
        img = preview_image(h * (res / max(s.size, 1e-3)) * (40.0 / res), colors, levels, s.height)
        pm = array_to_pixmap(img.astype(np.float32) / 255.0)
        self.preview.setPixmap(pm.scaled(176, 176, Qt.KeepAspectRatio, Qt.SmoothTransformation))
