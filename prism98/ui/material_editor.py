"""Material editor: material library list, live preview sphere and all material settings."""
from __future__ import annotations

import os

import numpy as np
from PySide6.QtCore import Qt, QSize, QTimer
from PySide6.QtGui import QImage, QPixmap, QIcon
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QListWidget, QListWidgetItem, QPushButton,
                               QLabel, QLineEdit, QComboBox, QScrollArea, QCheckBox, QFileDialog, QMenu,
                               QToolButton, QSplitter, QFrame)

from ..app import operations as ops
from ..core.material import KINDS, TEXTURES, preset_library
from .icons import icon
from .widgets import ColorButton, SliderField, Vec3Field, section, hint

IMAGE_FILTER = "Images (*.png *.jpg *.jpeg *.bmp *.tga *.tif *.tiff);;All Files (*)"


def array_to_pixmap(arr) -> QPixmap:
    a = (np.clip(arr, 0, 1) * 255).astype(np.uint8)
    a = np.ascontiguousarray(a)
    h, w = a.shape[:2]
    img = QImage(a.data, w, h, 3 * w, QImage.Format_RGB888).copy()
    return QPixmap.fromImage(img)


class MaterialEditor(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.doc = app.doc
        self.current: str | None = None
        self._thumbs: dict = {}
        self._updaters = []
        self._sig = None
        self._pending = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(4)

        top = QHBoxLayout()
        self.preview = QLabel()
        self.preview.setFixedSize(150, 150)
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setStyleSheet("background: #1b1c1f; border: 1px solid #111; border-radius: 4px;")
        self.preview.setToolTip("Material preview")
        top.addWidget(self.preview)
        right = QVBoxLayout()
        self.list = QListWidget()
        self.list.setIconSize(QSize(28, 28))
        self.list.setToolTip("All materials in this scene. A material can be shared by many objects.")
        self.list.currentItemChanged.connect(self._list_changed)
        self.list.itemDoubleClicked.connect(lambda it: self._apply_current())
        right.addWidget(self.list, 1)
        btns = QHBoxLayout()
        btns.setSpacing(2)
        b_new = QToolButton()
        b_new.setText("New")
        b_new.setIcon(icon("new"))
        b_new.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        b_new.setToolTip("Create a new material (and apply it to the selected objects)")
        b_new.clicked.connect(self._new)
        b_preset = QToolButton()
        b_preset.setText("Presets")
        b_preset.setIcon(icon("material"))
        b_preset.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        b_preset.setPopupMode(QToolButton.InstantPopup)
        b_preset.setToolTip("Add a ready-made material: metals, glass, stone, terrain, ocean…")
        pm = QMenu(b_preset)
        for name in preset_library():
            pm.addAction(name).triggered.connect(lambda _=False, n=name: self._new(n))
        b_preset.setMenu(pm)
        b_dup = QToolButton()
        b_dup.setIcon(icon("duplicate"))
        b_dup.setToolTip("Duplicate the selected material")
        b_dup.clicked.connect(self._dup)
        b_del = QToolButton()
        b_del.setIcon(icon("delete"))
        b_del.setToolTip("Delete the selected material (objects using it fall back to the default)")
        b_del.clicked.connect(self._delete)
        for b in (b_new, b_preset, b_dup, b_del):
            btns.addWidget(b)
        right.addLayout(btns)
        top.addLayout(right, 1)
        lay.addLayout(top)
        self.apply_btn = QPushButton(icon("material"), "  Apply to Selected Objects")
        self.apply_btn.setProperty("accent", True)
        self.apply_btn.setToolTip("Assign this material to every selected mesh object (or double-click the list)")
        self.apply_btn.clicked.connect(self._apply_current)
        lay.addWidget(self.apply_btn)
        self.users_lbl = QLabel()
        self.users_lbl.setProperty("hint", True)
        lay.addWidget(self.users_lbl)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        lay.addWidget(self.scroll, 1)
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.timeout.connect(self._render_preview)
        self.doc.sceneChanged.connect(self._schedule)
        self.doc.selectionChanged.connect(self._follow_selection)
        self._built_for = None
        self._schedule()

    # ---------------------------------------------------------------- list
    def _schedule(self):
        if not self._pending:
            self._pending = True
            QTimer.singleShot(0, self._refresh)

    def _refresh(self):
        self._pending = False
        sc = self.doc.scene
        if self.current not in sc.materials:
            self.current = None
        sig = tuple((m.id, m.name) for m in sc.materials.values())
        if sig != self._sig:
            self._sig = sig
            self.list.blockSignals(True)
            self.list.clear()
            for m in sorted(sc.materials.values(), key=lambda m: m.name.lower()):
                it = QListWidgetItem(m.name)
                it.setData(Qt.UserRole, m.id)
                th = self._thumbs.get(m.id)
                it.setIcon(QIcon(th[1]) if th else icon("material"))
                self.list.addItem(it)
            self.list.blockSignals(False)
        if self.current is None and sc.materials:
            a = self.doc.active
            self.current = a.material if (a is not None and a.material in sc.materials) else \
                sorted(sc.materials.values(), key=lambda m: m.name.lower())[0].id
        self._select_in_list()
        if self._built_for != (self.current, sc.materials[self.current].kind if self.current else None,
                               sc.materials[self.current].texture if self.current else None):
            self._build()
        for u in self._updaters:
            try:
                u()
            except Exception:
                pass
        users = [o.name for o in sc.objects.values() if o.material == self.current] if self.current else []
        self.users_lbl.setText(("Used by: " + ", ".join(users[:6]) + (" …" if len(users) > 6 else ""))
                               if users else "Not used by any object yet.")
        self._preview_timer.start(80)

    def _select_in_list(self):
        self.list.blockSignals(True)
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(Qt.UserRole) == self.current:
                self.list.setCurrentItem(it)
        self.list.blockSignals(False)

    def _list_changed(self, cur, prev):
        if cur is not None:
            self.current = cur.data(Qt.UserRole)
            self._refresh()

    def _follow_selection(self):
        a = self.doc.active
        if a is not None and a.material in self.doc.scene.materials and a.material != self.current:
            self.current = a.material
            self._refresh()

    def show_material(self, mid):
        if mid in self.doc.scene.materials:
            self.current = mid
            self._refresh()

    # ------------------------------------------------------------- actions
    def _safe(self, fn):
        try:
            return fn()
        except ops.OpError as e:
            self.doc.message.emit(str(e), 5000)

    def _new(self, preset=None):
        mid = self._safe(lambda: ops.new_material(self.doc, preset))
        if mid:
            self.current = mid
            self._refresh()

    def _dup(self):
        if self.current:
            mid = self._safe(lambda: ops.duplicate_material(self.doc, self.current))
            if mid:
                self.current = mid
                self._refresh()

    def _delete(self):
        if self.current:
            ops.delete_material(self.doc, self.current)
            self.current = None
            self._refresh()

    def _apply_current(self):
        if self.current:
            self._safe(lambda: ops.assign_material(self.doc, self.current))

    # ----------------------------------------------------------- settings
    def _mat(self):
        return self.doc.scene.materials.get(self.current)

    def _set(self, field, value, label="Edit Material"):
        m = self._mat()
        if m is None:
            return
        setattr(m, field, value)
        self.doc.commit(label, merge_key=f"mat:{m.id}:{field}")

    def _build(self):
        self._updaters = []
        m = self._mat()
        self._built_for = (self.current, m.kind if m else None, m.texture if m else None)
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(6)
        if m is None:
            lay.addWidget(hint("No material selected. Click New or Presets to create one, then Apply it to "
                               "selected objects."))
            lay.addStretch(1)
            old = self.scroll.takeWidget()
            if old:
                old.deleteLater()
            self.scroll.setWidget(w)
            self.preview.clear()
            return
        box, form = section("Material")
        name = QLineEdit(m.name)
        name.editingFinished.connect(lambda: self._rename(name.text()))
        form.addRow("Name:", name)
        kind = QComboBox()
        for k, v in KINDS.items():
            kind.addItem(v, k)
        kind.setCurrentIndex(kind.findData(m.kind))
        kind.setToolTip("Standard: general surfaces · Terrain: colours by elevation and slope · Ocean: animated-looking water")
        kind.activated.connect(lambda i: (self._set("kind", kind.itemData(i), "Material Type"), self._refresh()))
        form.addRow("Type:", kind)
        self._updaters.append(lambda: None if name.hasFocus() else name.setText(self._mat().name))
        lay.addWidget(box)
        if m.kind == "standard":
            self._build_standard(lay, m)
        elif m.kind == "terrain":
            self._build_terrain(lay, m)
        else:
            self._build_ocean(lay, m)
        lay.addStretch(1)
        old = self.scroll.takeWidget()
        if old:
            old.deleteLater()
        self.scroll.setWidget(w)

    def _rename(self, text):
        m = self._mat()
        text = text.strip()
        if m and text and text != m.name:
            m.name = text
            self.doc.commit("Rename Material")

    def _color(self, form, label, field, tip=""):
        b = ColorButton(getattr(self._mat(), field), tip=tip or "Click to choose a colour")
        b.colorChanged.connect(lambda c: self._set(field, tuple(c)))
        form.addRow(label, b)
        self._updaters.append(lambda: b.setColor(getattr(self._mat(), field)))
        return b

    def _slider(self, form, label, field, lo, hi, decimals=2, tip="", soft_max=None, integer=False):
        s = SliderField(lo, hi, getattr(self._mat(), field), decimals=decimals, soft_max=soft_max, integer=integer)
        if tip:
            s.setToolTip(tip)
        s.valueChanged.connect(lambda v: self._set(field, int(v) if integer else float(v)))
        form.addRow(label, s)
        self._updaters.append(lambda: s.setValue(getattr(self._mat(), field)))
        return s

    def _build_standard(self, lay, m):
        box, form = section("Surface")
        self._color(form, "Base colour:", "base_color", "Main colour of the surface (tints image textures)")
        self._slider(form, "Roughness:", "roughness", 0, 1, tip="0 = mirror-glossy, 1 = completely matte")
        self._slider(form, "Metallic:", "metallic", 0, 1, tip="0 = plastic/stone, 1 = metal")
        self._slider(form, "Opacity:", "opacity", 0, 1,
                     tip="1 = solid, lower values make the material transparent (glass, crystal)")
        lay.addWidget(box)
        box, form = section("Emission (glow)")
        self._color(form, "Glow colour:", "emission_color")
        self._slider(form, "Strength:", "emission_strength", 0, 20, soft_max=5,
                     tip="Makes the surface glow. It does not light other objects.")
        lay.addWidget(box)
        box, form = section("Texture")
        tex = QComboBox()
        for k, v in TEXTURES.items():
            tex.addItem(v, k)
        tex.setCurrentIndex(tex.findData(m.texture))
        tex.setToolTip("Pattern applied over the surface")
        tex.activated.connect(lambda i: (self._set("texture", tex.itemData(i), "Texture Type"), self._refresh()))
        form.addRow("Pattern:", tex)
        if m.texture == "image":
            row = QHBoxLayout()
            path = QLineEdit(m.texture_path)
            path.setReadOnly(True)
            path.setPlaceholderText("No image chosen")
            pick = QPushButton("Browse…")
            pick.clicked.connect(lambda: self._pick_image("texture_path"))
            row.addWidget(path, 1)
            row.addWidget(pick)
            form.addRow("Image:", row)
            self._updaters.append(lambda: path.setText(self._mat().texture_path))
        elif m.texture != "none":
            self._color(form, "Second colour:", "color2", "Secondary colour of the procedural pattern")
            if m.texture in ("noise", "marble"):
                self._slider(form, "Detail:", "noise_detail", 1, 8, decimals=0, integer=True,
                             tip="Number of noise octaves (fine detail)")
        if m.texture != "none":
            self._slider(form, "Scale:", "texture_scale", 0.01, 50, soft_max=10,
                         tip="Pattern size: higher numbers repeat the pattern more often")
            self._slider(form, "Bump:", "bump_strength", 0, 5, soft_max=2,
                         tip="Uses the pattern brightness to fake surface relief")
        lay.addWidget(box)
        box, form = section("Texture Coordinates")
        mapping = QComboBox()
        mapping.addItem("Object (texture moves with the object)", False)
        mapping.addItem("World (texture stays fixed in space)", True)
        mapping.setCurrentIndex(1 if m.world_mapping else 0)
        mapping.activated.connect(lambda i: self._set("world_mapping", bool(mapping.itemData(i)), "Texture Mapping"))
        form.addRow("Space:", mapping)
        off = Vec3Field(step=0.1)
        off.setValue(m.texture_offset)
        off.valueChanged.connect(lambda v: self._set("texture_offset", tuple(float(x) for x in v)))
        form.addRow("Offset:", off)
        self._updaters.append(lambda: off.setValue(self._mat().texture_offset))
        self._slider(form, "Rotation:", "texture_rotation", -180, 180, decimals=1, tip="Rotate the pattern around the vertical axis")
        form.addRow(hint("Textures are projected from three sides (box/triplanar mapping), so they work on any "
                         "shape without UV unwrapping."))
        lay.addWidget(box)
        box, form = section("Normal Map")
        row = QHBoxLayout()
        np_ = QLineEdit(m.normal_map_path)
        np_.setReadOnly(True)
        np_.setPlaceholderText("No normal map")
        pick = QPushButton("Browse…")
        pick.clicked.connect(lambda: self._pick_image("normal_map_path"))
        clear = QPushButton("Clear")
        clear.clicked.connect(lambda: self._set("normal_map_path", "", "Clear Normal Map"))
        row.addWidget(np_, 1)
        row.addWidget(pick)
        row.addWidget(clear)
        form.addRow("Image:", row)
        self._updaters.append(lambda: np_.setText(self._mat().normal_map_path))
        self._slider(form, "Strength:", "normal_strength", 0, 4, tip="How strongly the normal map bends the lighting")
        lay.addWidget(box)

    def _build_terrain(self, lay, m):
        box, form = section("Elevation Bands")
        form.addRow(hint("Colours change with height (low → high) and slope. Steep slopes always show rock."))
        self._color(form, "Lowlands (grass):", "t_grass")
        self._color(form, "Foothills (dirt):", "t_dirt")
        self._color(form, "Highlands (rock):", "t_rock")
        self._color(form, "Peaks (snow):", "t_snow")
        lay.addWidget(box)
        box, form = section("Band Heights")
        self._slider(form, "Dirt starts at:", "t_dirt_level", 0, 1, tip="Fraction of the terrain height")
        self._slider(form, "Rock starts at:", "t_rock_level", 0, 1)
        self._slider(form, "Snow line:", "t_snow_level", 0, 1.2)
        self._slider(form, "Transition width:", "t_blend", 0.005, 0.3, decimals=3, tip="How soft the band edges are")
        self._slider(form, "Steep slope rock:", "t_slope", 0.05, 1, tip="Lower values put rock on gentler slopes")
        lay.addWidget(box)

    def _build_ocean(self, lay, m):
        box, form = section("Water")
        self._color(form, "Shallow colour:", "o_shallow")
        self._color(form, "Deep colour:", "o_deep")
        self._slider(form, "Wave scale:", "o_wave_scale", 0.01, 5, tip="Size of the ripples (higher = smaller waves)")
        self._slider(form, "Wave height:", "o_wave_height", 0, 2, tip="How choppy the surface looks")
        self._slider(form, "Reflectivity:", "o_reflectivity", 0, 1.5, tip="Strength of sky and scene reflections")
        self._slider(form, "Opacity:", "opacity", 0, 1, tip="Lower values let you see into the water")
        self._slider(form, "Roughness:", "roughness", 0, 1)
        form.addRow(hint("Reflections of the landscape appear in the Rendered view and final renders."))
        lay.addWidget(box)

    def _pick_image(self, field):
        path, _ = QFileDialog.getOpenFileName(self, "Choose Image", "", IMAGE_FILTER)
        if path:
            self._set(field, path, "Set Texture Image")

    # ------------------------------------------------------------ preview
    def _render_preview(self):
        m = self._mat()
        if m is None:
            return
        key = (m.id, repr(m.to_dict()))
        cached = self._thumbs.get(m.id)
        if cached and cached[0] == key[1]:
            self.preview.setPixmap(cached[2])
            return
        vp = self.app.viewport
        if vp.renderer is None or not self.isVisible():
            return
        try:
            vp.makeCurrent()
            arr = vp.renderer.render_material_preview(m, 148)
            vp.doneCurrent()
        except Exception as e:  # pragma: no cover
            self.preview.setText(f"Preview failed:\n{e}")
            return
        pm = array_to_pixmap(arr)
        thumb = pm.scaled(28, 28, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self._thumbs[m.id] = (key[1], thumb, pm)
        self.preview.setPixmap(pm)
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(Qt.UserRole) == m.id:
                it.setIcon(QIcon(thumb))

    def showEvent(self, e):
        super().showEvent(e)
        self._preview_timer.start(50)
