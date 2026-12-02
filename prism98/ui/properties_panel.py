"""Context-sensitive properties for the active object, edit selection or scene."""
from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QScrollArea, QLineEdit, QLabel, QComboBox, QCheckBox,
                               QHBoxLayout, QPushButton, QGridLayout, QDoubleSpinBox, QSpinBox, QSizePolicy)

from ..core import mathutil as mu
from ..core.scene import LIGHT_TYPES, CameraData
from ..modeling import editops
from .icons import pixmap, icon
from .widgets import (ColorButton, SliderField, Vec3Field, section, hint, heading, action_button, hline)

KIND_ICONS = {"mesh": "cube", "terrain": "terrain", "light": "point_light", "camera": "camera", "group": "group_obj"}
LIGHT_ICONS = {"point": "point_light", "sun": "sun_light", "spot": "spot_light", "area": "area_light"}


class PropertiesPanel(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.doc = app.doc
        self._key = None
        self._updaters = []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(self.scroll)
        self.doc.selectionChanged.connect(self.refresh)
        self.doc.modeChanged.connect(self.refresh)
        self.doc.sceneChanged.connect(self.refresh)
        self._pending = False
        self.refresh()

    # ------------------------------------------------------------ plumbing
    def structure_key(self):
        doc = self.doc
        a = doc.active
        sid = id(doc.scene)
        if doc.mode == "edit":
            return ("edit", sid, doc.edit_id, doc.elem_mode)
        if a is None:
            return ("none", sid)
        return ("obj", sid, a.id, a.kind, a.light.type if a.light else None, a.material is not None,
                a.kind == "terrain" and a.terrain is not None)

    def refresh(self):
        # coalesce bursts of signals
        if not self._pending:
            self._pending = True
            QTimer.singleShot(0, self._do_refresh)

    def _do_refresh(self):
        self._pending = False
        key = self.structure_key()
        if key != self._key:
            self._key = key
            self._rebuild()
        for u in list(self._updaters):
            try:
                u()
            except Exception:
                pass

    def _rebuild(self):
        self._updaters = []
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)
        doc = self.doc
        if doc.mode == "edit":
            self._build_edit(lay)
        elif doc.active is None:
            self._build_scene(lay)
        else:
            self._build_object(lay, doc.active)
        lay.addStretch(1)
        old = self.scroll.takeWidget()
        if old is not None:
            old.deleteLater()
        self.scroll.setWidget(w)

    def _commit(self, label, key):
        self.doc.commit(label, merge_key=key)

    # -------------------------------------------------------------- scene
    def _build_scene(self, lay):
        lay.addWidget(heading("Nothing selected"))
        lay.addWidget(hint("Click an object in the viewport or the Scene list to see and edit its properties. "
                           "Use the Create palette on the left to add objects, terrain, water, lights and cameras."))
        sc = self.doc.scene
        box, form = section("Scene")
        stats = QLabel()
        form.addRow("Contents:", stats)

        def upd_stats():
            kinds = {}
            for o in sc.objects.values():
                kinds[o.kind] = kinds.get(o.kind, 0) + 1
            plural = {"mesh": "meshes"}
            stats.setText(", ".join(f"{v} {k if v == 1 else plural.get(k, k + 's')}" for k, v in kinds.items())
                          or "empty")
        self._updaters.append(upd_stats)
        grid = QDoubleSpinBox()
        grid.setRange(0.01, 100)
        grid.setDecimals(2)
        grid.setSingleStep(0.25)
        grid.setToolTip("Spacing between grid lines; also used by Snap to Grid.")
        grid.valueChanged.connect(lambda v: (setattr(self.doc.scene, "grid_size", v),
                                             self._commit("Grid Size", "grid")))
        ext = QSpinBox()
        ext.setRange(4, 400)
        ext.setToolTip("Number of grid lines drawn on each side of the centre.")
        ext.valueChanged.connect(lambda v: (setattr(self.doc.scene, "grid_extent", int(v)),
                                            self._commit("Grid Extent", "gridext")))
        form.addRow("Grid size:", grid)
        form.addRow("Grid lines:", ext)

        def upd_grid():
            if not grid.hasFocus():
                grid.blockSignals(True)
                grid.setValue(self.doc.scene.grid_size)
                grid.blockSignals(False)
            if not ext.hasFocus():
                ext.blockSignals(True)
                ext.setValue(self.doc.scene.grid_extent)
                ext.blockSignals(False)
        self._updaters.append(upd_grid)
        cam_lbl = QLabel()
        form.addRow("Render camera:", cam_lbl)
        self._updaters.append(lambda: cam_lbl.setText(
            sc.objects[sc.active_camera].name if sc.active_camera in sc.objects else "(none - add a camera)"))
        lay.addWidget(box)
        box2, form2 = section("Quick Start")
        for cid in ("create_cube", "create_terrain_mountains", "create_water", "render_image"):
            form2.addRow(action_button(self.app.cmds.action(cid)))
        lay.addWidget(box2)

    # --------------------------------------------------------------- edit
    def _build_edit(self, lay):
        doc = self.doc
        o = doc.edit_obj
        lay.addWidget(heading(f"Edit Mode: {o.name if o else ''}"))
        lay.addWidget(hint("Pick the element type, then click to select (Shift adds). Use the gizmo or the fields "
                           "below to move the selection. Press Tab to return to Object Mode."))
        row = QHBoxLayout()
        for cid in ("elem_vertex", "elem_edge", "elem_face"):
            row.addWidget(action_button(self.app.cmds.action(cid)))
        lay.addLayout(row)
        box, form = section("Selection")
        info = QLabel()
        form.addRow("Selected:", info)
        med = Vec3Field(step=0.05)
        med.setToolTip("Centre of the selected elements (object space). Type a value to move them.")
        form.addRow("Centre:", med)
        state = {"base": None}

        def upd():
            o = doc.edit_obj
            if o is None:
                return
            verts = editops.selected_vertices(o.mesh, doc.elem_mode, doc.elem_sel)
            m = o.mesh
            info.setText(f"{len(doc.elem_sel)} {doc.elem_mode}(s), {len(verts)} vertices   "
                         f"(mesh: {m.n_verts} verts, {m.n_faces} faces)")
            med.setEnabled(len(verts) > 0)
            if len(verts):
                med.setValue(m.vertices[verts].mean(axis=0))

        def changed(v):
            o = doc.edit_obj
            if o is None:
                return
            verts = editops.selected_vertices(o.mesh, doc.elem_mode, doc.elem_sel)
            if not len(verts):
                return
            c = o.mesh.vertices[verts].mean(axis=0)
            o.mesh = editops.move_vertices(o.mesh, verts, np.asarray(v) - c)
            doc.commit("Move Elements", merge_key="editcentre")
        med.valueChanged.connect(changed)
        self._updaters.append(upd)
        lay.addWidget(box)
        box2, grid = self._tool_grid("Modelling Tools", ["extrude", "inset", "bevel", "loopcut", "subdivide",
                                                          "delete_elements", "merge", "make_face", "flip_normals",
                                                          "recalc_normals"])
        lay.addWidget(box2)
        box3, form3 = section("Selection Helpers")
        for cid in ("select_all", "invert_selection", "frame_selected", "toggle_edit"):
            form3.addRow(action_button(self.app.cmds.action(cid)))
        lay.addWidget(box3)

    def _tool_grid(self, title, ids):
        from PySide6.QtWidgets import QGroupBox
        box = QGroupBox(title)
        g = QGridLayout(box)
        g.setContentsMargins(6, 12, 6, 6)
        g.setSpacing(4)
        for i, cid in enumerate(ids):
            b = action_button(self.app.cmds.action(cid))
            g.addWidget(b, i // 2, i % 2)
        return box, g

    # ------------------------------------------------------------- object
    def _build_object(self, lay, o):
        doc = self.doc
        sc = doc.scene
        oid = o.id
        # header
        head = QHBoxLayout()
        ic = QLabel()
        ic_name = KIND_ICONS.get(o.kind, "cube")
        if o.kind == "light" and o.light:
            ic_name = LIGHT_ICONS.get(o.light.type, ic_name)
        ic.setPixmap(pixmap(ic_name, 32))
        head.addWidget(ic)
        name = QLineEdit(o.name)
        name.setToolTip("Object name (F2 to rename)")
        name.editingFinished.connect(lambda: self._rename(oid, name.text()))
        head.addWidget(name, 1)
        lay.addLayout(head)
        kind_lbl = QLabel()
        kind_lbl.setProperty("hint", True)
        lay.addWidget(kind_lbl)

        def upd_head():
            obj = sc.objects.get(oid)
            if obj is None:
                return
            if not name.hasFocus():
                name.setText(obj.name)
            n = len(doc.selection)
            kind = {"mesh": "Mesh object", "terrain": "Terrain", "light": LIGHT_TYPES.get(obj.light.type, "Light") if obj.light else "Light",
                    "camera": "Camera", "group": "Group"}[obj.kind]
            extra = f"  ·  {n} objects selected (editing the highlighted one)" if n > 1 else ""
            lock = "  ·  LOCKED" if sc.is_locked(oid) else ""
            kind_lbl.setText(kind + extra + lock)
        self._updaters.append(upd_head)

        # transform
        box, form = section("Transform")
        pos = Vec3Field(step=0.1)
        rot = Vec3Field(decimals=2, step=5, suffix="°")
        scl = Vec3Field(step=0.1)
        pos.setToolTip("Position (relative to the parent group)")
        rot.setToolTip("Rotation in degrees around X, Y and Z")
        scl.setToolTip("Scale factor on each axis")
        form.addRow("Position:", pos)
        form.addRow("Rotation:", rot)
        form.addRow("Scale:", scl)
        uni = QDoubleSpinBox()
        uni.setRange(0.001, 10000)
        uni.setDecimals(3)
        uni.setSingleStep(0.1)
        uni.setKeyboardTracking(False)
        uni.setToolTip("Set all three scale values at once")
        form.addRow("Uniform scale:", uni)

        def set_attr(attr, v, label):
            obj = sc.objects.get(oid)
            if obj is None:
                return
            if sc.is_locked(oid):
                doc.message.emit("This object is locked. Unlock it to change its transform.", 3000)
                self._key = None
                self.refresh()
                return
            setattr(obj, attr, np.asarray(v, dtype=float).copy())
            self._commit(label, f"{oid}:{attr}")

        pos.valueChanged.connect(lambda v: set_attr("position", v, "Move"))
        rot.valueChanged.connect(lambda v: set_attr("rotation", v, "Rotate"))
        scl.valueChanged.connect(lambda v: set_attr("scale", v, "Scale"))
        uni.valueChanged.connect(lambda v: set_attr("scale", np.array([v, v, v]), "Scale"))
        rr = QHBoxLayout()
        for cid in ("reset_position", "reset_rotation", "reset_scale"):
            b = action_button(self.app.cmds.action(cid), text_beside=False, size=16)
            rr.addWidget(b)
        rr.addWidget(action_button(self.app.cmds.action("land"), size=16))
        form.addRow("", rr)

        def upd_tr():
            obj = sc.objects.get(oid)
            if obj is None:
                return
            pos.setValue(obj.position)
            rot.setValue(obj.rotation)
            scl.setValue(obj.scale)
            if not uni.hasFocus():
                uni.blockSignals(True)
                uni.setValue(float(np.mean(np.abs(obj.scale))))
                uni.blockSignals(False)
            locked = sc.is_locked(oid)
            for w in (pos, rot, scl, uni):
                w.setEnabled(not locked)
        self._updaters.append(upd_tr)
        lay.addWidget(box)

        # object options
        box, form = section("Object")
        vis = QCheckBox("Visible")
        vis.setToolTip("Show or hide this object in the viewport and renders")
        lock = QCheckBox("Locked")
        lock.setToolTip("Locked objects can't be clicked in the viewport, moved or edited")
        row = QHBoxLayout()
        row.addWidget(vis)
        row.addWidget(lock)
        cast = None
        if o.kind in ("mesh", "terrain"):
            cast = QCheckBox("Casts shadows")
            row.addWidget(cast)
            cast.toggled.connect(lambda v: (setattr(sc.objects[oid], "cast_shadows", v),
                                            self._commit("Cast Shadows", f"{oid}:cast")))
        form.addRow(row)
        vis.toggled.connect(lambda v: (setattr(sc.objects[oid], "visible", v), self._commit("Visibility", None)))
        lock.toggled.connect(lambda v: (setattr(sc.objects[oid], "locked", v), self._commit("Lock", None)))
        coll = QComboBox()
        coll.setToolTip("Collection (folder) this object belongs to")
        coll.activated.connect(lambda i: self._move_collection(oid, coll.currentText()))
        form.addRow("Collection:", coll)
        parent_lbl = QLabel()
        form.addRow("Parent group:", parent_lbl)

        def upd_obj():
            obj = sc.objects.get(oid)
            if obj is None:
                return
            for w, v in ((vis, obj.visible), (lock, obj.locked)) + (((cast, obj.cast_shadows),) if cast else ()):
                w.blockSignals(True)
                w.setChecked(v)
                w.blockSignals(False)
            names = [c.name for c in sc.collections]
            coll.blockSignals(True)
            coll.clear()
            coll.addItems(names)
            root = (sc.ancestors(oid) or [obj])[-1]
            coll.setCurrentText(root.collection)
            coll.setEnabled(obj.parent is None)
            coll.blockSignals(False)
            parent_lbl.setText(sc.objects[obj.parent].name if obj.parent in sc.objects else "(none)")
        self._updaters.append(upd_obj)
        lay.addWidget(box)

        if o.kind in ("mesh", "terrain"):
            self._build_mesh(lay, o)
        if o.kind == "terrain":
            box, form = section("Terrain")
            form.addRow(hint("Shape this landscape in the Terrain Editor: presets, height, erosion, seed and more."))
            b = QPushButton(icon("terrain"), "  Open Terrain Editor")
            b.setProperty("accent", True)
            b.clicked.connect(self.app.show_terrain_editor)
            form.addRow(b)
            form.addRow(action_button(self.app.cmds.action("convert_terrain")))
            lay.addWidget(box)
        if o.kind == "light":
            self._build_light(lay, o)
        if o.kind == "camera":
            self._build_camera(lay, o)
        if o.kind == "group":
            box, form = section("Group")
            cnt = QLabel()
            form.addRow("Children:", cnt)
            self._updaters.append(lambda: cnt.setText(str(len(sc.children(oid))) if oid in sc.objects else ""))
            b = QPushButton("Select Children")
            b.clicked.connect(lambda: doc.select([c.id for c in sc.children(oid)]))
            form.addRow(b)
            form.addRow(action_button(self.app.cmds.action("ungroup")))
            lay.addWidget(box)

    def _rename(self, oid, text):
        from ..app import operations as ops
        ops.rename(self.doc, oid, text)

    def _move_collection(self, oid, name):
        from ..app import operations as ops
        ops.move_to_collection(self.doc, [oid], name)

    def _build_mesh(self, lay, o):
        doc = self.doc
        sc = doc.scene
        oid = o.id
        box, form = section("Surface")
        mat = QComboBox()
        mat.setToolTip("Material applied to this object. Edit materials in the Materials panel.")
        form.addRow("Material:", mat)

        def mat_chosen(i):
            mid = mat.itemData(i)
            from ..app import operations as ops
            ops.assign_material(doc, mid, [oid])
        mat.activated.connect(mat_chosen)
        row = QHBoxLayout()
        b1 = QPushButton(icon("material"), " Edit Material")
        b1.setToolTip("Open this object's material in the Materials panel")
        b1.clicked.connect(lambda: self.app.show_material_editor(sc.objects[oid].material))
        b2 = QPushButton("New")
        b2.setToolTip("Create a new material and apply it to the selected objects")
        b2.clicked.connect(lambda: self.app.cmds.action("new_material").trigger())
        row.addWidget(b1, 1)
        row.addWidget(b2)
        form.addRow("", row)
        shading = QComboBox()
        shading.addItem("Auto smooth (recommended)", "auto")
        shading.addItem("Smooth", "smooth")
        shading.addItem("Flat (faceted)", "flat")
        shading.setToolTip("How surface normals are interpolated. Auto smooth keeps sharp edges crisp.")
        shading.activated.connect(lambda i: (setattr(sc.objects[oid], "shading", shading.itemData(i)),
                                             self._commit("Shading", f"{oid}:shading")))
        form.addRow("Shading:", shading)
        angle = SliderField(1, 180, 40, decimals=0, integer=True, suffix="°")
        angle.setToolTip("Edges sharper than this angle stay crisp when using Auto smooth")
        angle.valueChanged.connect(lambda v: (setattr(sc.objects[oid], "smooth_angle", float(v)),
                                              self._commit("Smooth Angle", f"{oid}:angle")))
        form.addRow("Smooth angle:", angle)
        stats = QLabel()
        form.addRow("Geometry:", stats)

        def upd():
            obj = sc.objects.get(oid)
            if obj is None or obj.mesh is None:
                return
            mat.blockSignals(True)
            mat.clear()
            mat.addItem("Default (grey clay)", None)
            for m in sorted(sc.materials.values(), key=lambda m: m.name.lower()):
                mat.addItem(m.name, m.id)
            idx = mat.findData(obj.material)
            mat.setCurrentIndex(max(idx, 0))
            mat.blockSignals(False)
            shading.blockSignals(True)
            shading.setCurrentIndex(max(shading.findData(obj.shading), 0))
            shading.blockSignals(False)
            angle.setValue(obj.smooth_angle)
            angle.setEnabled(obj.shading == "auto")
            stats.setText(f"{obj.mesh.n_verts:,} vertices, {obj.mesh.n_faces:,} faces")
        self._updaters.append(upd)
        lay.addWidget(box)
        if o.kind == "mesh":
            box2, _ = self._tool_grid("Modify", ["toggle_edit", "subdivide", "bevel", "duplicate",
                                                 "mirror_x", "apply_transform"])
            lay.addWidget(box2)

    def _build_light(self, lay, o):
        doc = self.doc
        sc = doc.scene
        oid = o.id
        L = o.light
        box, form = section("Light")
        typ = QComboBox()
        for k, v in LIGHT_TYPES.items():
            typ.addItem(icon(LIGHT_ICONS[k]), v, k)
        typ.setToolTip("Point: shines in all directions · Sun: parallel rays from far away · "
                       "Spot: a cone of light · Area: a soft rectangular panel")

        def set_type(i):
            sc.objects[oid].light.type = typ.itemData(i)
            self._commit("Light Type", None)
        typ.activated.connect(set_type)
        form.addRow("Type:", typ)
        col = ColorButton(L.color)
        col.colorChanged.connect(lambda c: (setattr(sc.objects[oid].light, "color", c), self._commit("Light Colour", f"{oid}:lcol")))
        form.addRow("Colour:", col)
        maxi = 10.0 if L.type == "sun" else 2000.0
        inten = SliderField(0, maxi, L.intensity, decimals=2, soft_max=5.0 if L.type == "sun" else 500.0)
        inten.setToolTip("Brightness. Point/spot/area lights fade with distance (inverse square).")
        inten.valueChanged.connect(lambda v: (setattr(sc.objects[oid].light, "intensity", v), self._commit("Light Intensity", f"{oid}:lint")))
        form.addRow("Intensity:", inten)
        widgets = {"color": col, "intensity": inten}
        if L.type in ("point", "spot", "area"):
            rng = SliderField(0, 1000, L.range, decimals=1, soft_max=100)
            rng.setToolTip("Maximum reach of the light (0 = unlimited)")
            rng.valueChanged.connect(lambda v: (setattr(sc.objects[oid].light, "range", v), self._commit("Light Range", f"{oid}:lrange")))
            form.addRow("Range:", rng)
            widgets["range"] = rng
        if L.type == "spot":
            ang = SliderField(1, 170, L.spot_angle, decimals=1, suffix="°")
            ang.setToolTip("Width of the spotlight cone")
            ang.valueChanged.connect(lambda v: (setattr(sc.objects[oid].light, "spot_angle", v), self._commit("Spot Angle", f"{oid}:lang")))
            form.addRow("Cone angle:", ang)
            bl = SliderField(0, 1, L.spot_blend, decimals=2)
            bl.setToolTip("Softness of the cone edge")
            bl.valueChanged.connect(lambda v: (setattr(sc.objects[oid].light, "spot_blend", v), self._commit("Spot Blend", f"{oid}:lbl")))
            form.addRow("Edge softness:", bl)
            widgets.update(spot_angle=ang, spot_blend=bl)
        if L.type == "area":
            sz = SliderField(0.05, 50, L.size, decimals=2, soft_max=10)
            sz.setToolTip("Size of the light panel; bigger panels give softer shadows")
            sz.valueChanged.connect(lambda v: (setattr(sc.objects[oid].light, "size", v), self._commit("Light Size", f"{oid}:lsize")))
            form.addRow("Size:", sz)
            widgets["size"] = sz
        sh = QCheckBox("Cast shadows")
        if L.type == "point":
            sh.setEnabled(False)
            sh.setToolTip("Point-light shadows are not implemented yet. Use a Spot, Area or Sun light for shadows.")
        else:
            sh.setToolTip("Shadows from this light (Rendered view and final renders)")
        sh.toggled.connect(lambda v: (setattr(sc.objects[oid].light, "shadows", v), self._commit("Light Shadows", None)))
        form.addRow("", sh)
        soft = SliderField(0, 5, L.softness, decimals=2)
        soft.setToolTip("Shadow edge softness")
        soft.valueChanged.connect(lambda v: (setattr(sc.objects[oid].light, "softness", v), self._commit("Shadow Softness", f"{oid}:lsoft")))
        form.addRow("Shadow softness:", soft)
        widgets["softness"] = soft
        form.addRow(hint("Tip: rotate a Sun, Spot or Area light with the Rotate tool to aim it. "
                         "The sky's own sun is set in the Sky & Atmosphere panel."))

        def upd():
            obj = sc.objects.get(oid)
            if obj is None or obj.light is None:
                return
            L = obj.light
            typ.blockSignals(True)
            typ.setCurrentIndex(max(typ.findData(L.type), 0))
            typ.blockSignals(False)
            for k, w in widgets.items():
                v = getattr(L, k)
                if isinstance(w, ColorButton):
                    w.setColor(v)
                else:
                    w.setValue(v)
            sh.blockSignals(True)
            sh.setChecked(L.shadows and L.type != "point")
            sh.blockSignals(False)
        self._updaters.append(upd)
        lay.addWidget(box)

    def _build_camera(self, lay, o):
        doc = self.doc
        sc = doc.scene
        oid = o.id
        box, form = section("Lens")
        focal = SliderField(8, 300, o.camera.focal_length, decimals=1, suffix=" mm", soft_max=135)
        focal.setToolTip("Focal length on a 36 mm sensor. Short = wide angle, long = telephoto.")
        focal.valueChanged.connect(lambda v: (setattr(sc.objects[oid].camera, "focal_length", v), self._commit("Focal Length", f"{oid}:focal")))
        form.addRow("Focal length:", focal)
        fov = QDoubleSpinBox()
        fov.setRange(5, 160)
        fov.setDecimals(1)
        fov.setSuffix("°")
        fov.setKeyboardTracking(False)
        fov.setToolTip("Horizontal field of view (linked to the focal length)")
        fov.valueChanged.connect(lambda v: (setattr(sc.objects[oid].camera, "focal_length",
                                                    CameraData.focal_from_hfov(v)), self._commit("Field of View", f"{oid}:focal")))
        form.addRow("Field of view:", fov)
        lay.addWidget(box)
        box2, form2 = section("Depth of Field")
        dof = QCheckBox("Enable depth of field (final render)")
        dof.toggled.connect(lambda v: (setattr(sc.objects[oid].camera, "dof", v), self._commit("Depth of Field", None)))
        form2.addRow(dof)
        fstop = SliderField(0.5, 22, o.camera.fstop, decimals=1, step=0.1)
        fstop.setToolTip("Aperture (f-stop). Lower numbers = stronger background blur.")
        fstop.valueChanged.connect(lambda v: (setattr(sc.objects[oid].camera, "fstop", v), self._commit("Aperture", f"{oid}:fstop")))
        form2.addRow("Aperture f/:", fstop)
        fd = SliderField(0.1, 1000, o.camera.focus_distance, decimals=2, soft_max=100)
        fd.setToolTip("Distance from the camera that is in perfect focus")
        fd.valueChanged.connect(lambda v: (setattr(sc.objects[oid].camera, "focus_distance", v), self._commit("Focus Distance", f"{oid}:focus")))
        form2.addRow("Focus distance:", fd)
        fsel = QComboBox()
        fsel.setToolTip("Pick an object to set the focus distance to it")

        def fill_focus():
            fsel.blockSignals(True)
            fsel.clear()
            fsel.addItem("Focus on object…", None)
            for x in sc.objects.values():
                if x.is_renderable_mesh:
                    fsel.addItem(x.name, x.id)
            fsel.blockSignals(False)

        def pick_focus(i):
            target = fsel.itemData(i)
            if target:
                self._focus_on(oid, target)
            fsel.setCurrentIndex(0)
        fsel.activated.connect(pick_focus)
        self._updaters.append(fill_focus)
        form2.addRow("", fsel)
        lay.addWidget(box2)
        box3, form3 = section("Output")
        rx = QSpinBox()
        rx.setRange(16, 8192)
        ry = QSpinBox()
        ry.setRange(16, 8192)
        for s in (rx, ry):
            s.setKeyboardTracking(False)
            s.setSuffix(" px")
        rx.valueChanged.connect(lambda v: (setattr(sc.objects[oid].camera, "res_x", int(v)), self._commit("Resolution", f"{oid}:res")))
        ry.valueChanged.connect(lambda v: (setattr(sc.objects[oid].camera, "res_y", int(v)), self._commit("Resolution", f"{oid}:res")))
        rr = QHBoxLayout()
        rr.addWidget(rx)
        rr.addWidget(QLabel("×"))
        rr.addWidget(ry)
        form3.addRow("Resolution:", rr)
        preset = QComboBox()
        presets = [("Presets…", None), ("HD 1280×720", (1280, 720)), ("Full HD 1920×1080", (1920, 1080)),
                   ("4K 3840×2160", (3840, 2160)), ("Square 1024×1024", (1024, 1024)),
                   ("Classic 4:3 1024×768", (1024, 768)), ("Wide 2.39:1 1920×804", (1920, 804))]
        for t, v in presets:
            preset.addItem(t, v)

        def pick_preset(i):
            v = preset.itemData(i)
            if v:
                c = sc.objects[oid].camera
                c.res_x, c.res_y = v
                self._commit("Resolution", None)
            preset.setCurrentIndex(0)
        preset.activated.connect(pick_preset)
        form3.addRow("", preset)
        near = QDoubleSpinBox()
        near.setRange(0.001, 100)
        near.setDecimals(3)
        far = QDoubleSpinBox()
        far.setRange(1, 100000)
        far.setDecimals(0)
        for s in (near, far):
            s.setKeyboardTracking(False)
        near.valueChanged.connect(lambda v: (setattr(sc.objects[oid].camera, "near", v), self._commit("Clip", f"{oid}:clip")))
        far.valueChanged.connect(lambda v: (setattr(sc.objects[oid].camera, "far", v), self._commit("Clip", f"{oid}:clip")))
        cr = QHBoxLayout()
        cr.addWidget(near)
        cr.addWidget(QLabel("to"))
        cr.addWidget(far)
        form3.addRow("Clipping:", cr)
        lay.addWidget(box3)
        box4, form4 = section("Camera Actions")
        for cid in ("set_active_camera", "camera_view", "align_camera_to_view", "render_image"):
            form4.addRow(action_button(self.app.cmds.action(cid)))
        active_lbl = QLabel()
        form4.addRow(active_lbl)
        lay.addWidget(box4)

        def upd():
            obj = sc.objects.get(oid)
            if obj is None or obj.camera is None:
                return
            c = obj.camera
            focal.setValue(c.focal_length)
            if not fov.hasFocus():
                fov.blockSignals(True)
                fov.setValue(c.hfov())
                fov.blockSignals(False)
            dof.blockSignals(True)
            dof.setChecked(c.dof)
            dof.blockSignals(False)
            fstop.setValue(c.fstop)
            fd.setValue(c.focus_distance)
            for s, v in ((rx, c.res_x), (ry, c.res_y), (near, c.near), (far, c.far)):
                if not s.hasFocus():
                    s.blockSignals(True)
                    s.setValue(v)
                    s.blockSignals(False)
            active_lbl.setText("✔ This is the active render camera" if sc.active_camera == oid
                               else "Not the render camera - click 'Set as Active Camera'")
        self._updaters.append(upd)

    def _focus_on(self, cam_id, target_id):
        sc = self.doc.scene
        b = sc.world_bounds(target_id)
        c = (b[0] + b[1]) / 2
        cam = sc.objects[cam_id]
        w = sc.world_matrix(cam_id)
        fwd = mu.normalize(-w[:3, 2])
        cam.camera.focus_distance = max(float(np.dot(c - w[:3, 3], fwd)), 0.1)
        self.doc.commit("Camera Focus")
