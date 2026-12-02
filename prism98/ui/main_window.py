"""Main application window: menus, toolbars, docks, commands, files, autosave."""
from __future__ import annotations

import json
import os
import sys
import traceback
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, QSize, QTimer, QSettings, QByteArray
from PySide6.QtGui import QCursor, QKeySequence
from PySide6.QtWidgets import (QMainWindow, QDockWidget, QToolBar, QLabel, QMenu, QFileDialog, QMessageBox,
                               QInputDialog, QWidget, QVBoxLayout, QHBoxLayout, QApplication, QDialog, QTableWidget,
                               QTableWidgetItem, QHeaderView, QDialogButtonBox, QLineEdit, QToolButton)

from .. import __version__, APP_NAME
from ..app import operations as ops
from ..app.document import Document
from ..core import project_io, mesh_io
from ..core import mathutil as mu
from ..core.environment import SKY_PRESETS, apply_sky_preset
from ..core.material import preset_library
from ..core.scene import Scene, LIGHT_TYPES
from ..modeling.primitives import PRIMITIVES
from ..terrain.generator import PRESETS as TERRAIN_PRESETS
from .bottom_panel import BottomPanel
from .command_palette import CommandPalette
from .commands import CommandRegistry
from .environment_panel import EnvironmentPanel
from .hierarchy_panel import HierarchyPanel
from .icons import icon
from .material_editor import MaterialEditor
from .properties_panel import PropertiesPanel
from .render_window import RenderWindow
from .terrain_editor import TerrainEditor
from .tool_palette import ToolPalette
from .viewport import Viewport
from .welcome import WelcomeDialog

PROJECT_FILTER = "Prism98 Project (*.prism98)"
PRIM_ICONS = {"cube": "cube", "sphere": "sphere", "uvsphere": "uvsphere", "icosphere": "icosphere",
              "cylinder": "cylinder", "cone": "cone", "torus": "torus", "plane": "plane", "circle": "circle",
              "pyramid": "pyramid", "capsule": "capsule"}
PRIM_TIPS = {
    "cube": "A box with six square faces: the most versatile starting shape.",
    "sphere": "A smooth ball made of evenly sized quads (great for subdividing and editing).",
    "uvsphere": "A classic globe-style sphere with rings and segments (latitude/longitude).",
    "icosphere": "A sphere made of equal triangles: very even, good for rocks and planets.",
    "cylinder": "A tube with flat round caps.",
    "cone": "A round base tapering to a point.",
    "torus": "A doughnut / ring shape.",
    "plane": "A flat square: floors, walls, water surfaces.",
    "circle": "A flat round disc.",
    "pyramid": "A square base with four triangular sides.",
    "capsule": "A cylinder with rounded ends, like a pill.",
}


def data_dir() -> Path:
    d = Path(os.environ.get("APPDATA", Path.home())) / "Prism98"
    d.mkdir(parents=True, exist_ok=True)
    return d


class MainWindow(QMainWindow):
    def __init__(self, show_welcome=True):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(icon("terrain"))
        self.settings = QSettings("Prism98", "Prism98")
        self.doc = Document()
        self.doc.active_collection = "Collection"
        self.last_render = None
        self.render_window = None
        self.anim_render_dialog = None
        from ..app.animation_controller import AnimationController
        self.anim = AnimationController(self.doc)
        self.workspace = "modeling"
        self._ws_states = {}
        self.cmds = CommandRegistry(self)
        self.viewport = Viewport(self.doc)
        self.viewport.anim = self.anim
        from ..app.snapping import SnapSettings
        self.doc.snap = SnapSettings.from_json(self.settings.value("snap", "", type=str))
        try:
            self.viewport.fly_speed = float(self.settings.value("fly_speed", 8.0))
        except (TypeError, ValueError):
            self.viewport.fly_speed = 8.0
        self.viewport.flySpeedChanged.connect(self._fly_speed_changed)
        self.viewport.contextRequested.connect(self.viewport_context_menu)
        self.viewport.glFailed.connect(self._gl_failed)
        self.setCentralWidget(self.viewport)
        self.setDockNestingEnabled(True)
        self.setCorner(Qt.BottomLeftCorner, Qt.LeftDockWidgetArea)
        self.setCorner(Qt.BottomRightCorner, Qt.RightDockWidgetArea)

        self._register_commands()
        self._register_anim_commands()
        self.menus = {}
        self._build_menus()
        self._build_toolbar()
        self._build_anim_toolbar()
        self._build_workspace_switcher()
        self._build_docks()
        self._build_statusbar()
        self.palette_dialog = CommandPalette(self)

        self.cmds.hovered.connect(lambda c: self.bottom.show_command_help(c))
        self.cmds.failed.connect(self.show_problem)
        self.doc.message.connect(self.flash)
        for sig in (self.doc.sceneChanged, self.doc.selectionChanged, self.doc.modeChanged, self.doc.historyChanged,
                    self.doc.toolChanged, self.doc.fileChanged):
            sig.connect(self._doc_changed)
        self.viewport.viewChanged.connect(self.cmds.refresh)

        self.resize(1500, 930)
        self._default_state = self.saveState(1)
        self._restore_layout()
        self._autosave_timer = QTimer(self)
        self._autosave_timer.timeout.connect(self.autosave)
        self._autosave_timer.start(90_000)
        self._lock = data_dir() / "session.lock"
        self._had_crash = self._lock.exists() and self.autosave_path().exists()
        try:
            self._lock.write_text(str(os.getpid()))
        except OSError:
            pass
        self._doc_changed()
        if show_welcome:
            QTimer.singleShot(150, self.show_welcome_startup)

    # ===================================================== commands
    def _register_commands(self):
        c = self.cmds.add
        d = self.doc
        vp = self.viewport
        has_sel = lambda: bool(d.selection)
        in_edit = lambda: d.mode == "edit"
        # ---- File
        c("new", "New Scene", self.file_new, icon="new", shortcut="Ctrl+N", category="File",
          tip="Start a new, empty scene.")
        c("new_landscape", "New Landscape Scene", self.file_new_landscape, icon="terrain", category="File",
          tip="Start a new scene with mountains, water, sky and a camera: ready to render.")
        c("open", "Open Project…", self.file_open, icon="open", shortcut="Ctrl+O", category="File",
          tip="Open a saved Prism98 project (.prism98).")
        c("save", "Save Project", self.file_save, icon="save", shortcut="Ctrl+S", category="File",
          tip="Save the project. Everything is stored: objects, materials, lights, cameras, sky and render settings.")
        c("save_as", "Save Project As…", self.file_save_as, icon="save", shortcut="Ctrl+Shift+S", category="File",
          tip="Save the project under a new file name.")
        c("import", "Import Model…", self.file_import, icon="import", shortcut="Ctrl+Shift+I", category="File",
          tip="Bring in 3D models from OBJ, STL, PLY, glTF or GLB files.")
        c("export_selected", "Export Selected…", lambda: self.file_export(True), icon="export", category="File",
          tip="Export the selected objects as OBJ, STL, PLY, glTF or GLB.", enabled=has_sel)
        c("export_all", "Export All…", lambda: self.file_export(False), icon="export", category="File",
          tip="Export every visible mesh in the scene as OBJ, STL, PLY, glTF or GLB.")
        c("recover", "Recover Autosave…", self.recover_autosave, icon="history", category="File",
          tip="Load the most recent automatic backup (made every 90 seconds while you work).")
        c("welcome", "Welcome Screen…", self.show_welcome, icon="help", category="File",
          tip="Show the welcome screen with recent projects and starter scenes.")
        c("exit", "Exit", self.close, shortcut="Ctrl+Q", category="File", tip="Quit Prism98.")
        # ---- Edit
        c("undo", "Undo", d.undo, icon="undo", shortcut="Ctrl+Z", category="Edit",
          tip="Undo the last change.", enabled=d.can_undo)
        c("redo", "Redo", d.redo, icon="redo", shortcut=["Ctrl+Y", "Ctrl+Shift+Z"], category="Edit",
          tip="Redo the change you just undid.", enabled=d.can_redo)
        c("select_all", "Select All / None", lambda: ops.select_all(d), shortcut="A", category="Edit",
          tip="Select everything (or nothing, if everything is already selected). Works for elements in Edit Mode.")
        c("deselect", "Deselect All", lambda: ops.deselect_all(d), shortcut="Alt+A", category="Edit",
          tip="Clear the selection.")
        c("invert_selection", "Invert Selection", lambda: ops.invert_selection(d), shortcut="Ctrl+I",
          category="Edit", tip="Select everything that isn't selected, and vice versa.")
        c("duplicate", "Duplicate", lambda: self._dup(), icon="duplicate", shortcut=["Shift+D", "Ctrl+D"],
          category="Edit", tip="Make a copy of the selected objects (placed one grid step to the side).",
          enabled=lambda: d.mode == "object" and has_sel())
        c("delete", "Delete", self._delete, icon="delete", shortcut=["Delete", "X"], category="Edit",
          tip="Delete the selected objects (or the selected vertices/edges/faces in Edit Mode).",
          enabled=lambda: has_sel() or (in_edit() and bool(d.elem_sel)))
        c("rename", "Rename…", self.rename_active, icon="rename", shortcut="F2", category="Edit",
          tip="Rename the active object.", enabled=lambda: d.active is not None)
        c("command_palette", "Search Commands…", lambda: self.palette_dialog.open(), icon="search",
          shortcut=["F3", "Ctrl+Shift+P"], category="Edit",
          tip="Find any tool or command by typing part of its name.")
        c("show_history", "Undo History", lambda: self._show_dock(self.bottom_dock), icon="history", category="Edit",
          tip="Show the list of every change, and jump back to any step.")
        # ---- Tools
        for tid, label, key, ic, tip in (
                ("select", "Select Tool", "Q", "select", "Click objects to select them; drag empty space to box-select."),
                ("move", "Move Tool", ["G", "W"], "move", "Move the selection with arrows (axis), squares (plane) or the centre box (free)."),
                ("rotate", "Rotate Tool", "R", "rotate", "Rotate the selection by dragging the coloured rings."),
                ("scale", "Scale Tool", "S", "scale", "Resize the selection along an axis or uniformly.")):
            c(f"tool_{tid}", label, lambda t=tid: d.set_tool(t), icon=ic, shortcut=key, category="Tools",
              tip=tip, checkable=True, checked=lambda t=tid: d.tool == t)
        # ---- Create
        for kind, (label, _) in PRIMITIVES.items():
            c(f"create_{kind}", label, lambda k=kind: ops.add_primitive(d, k, vp.placement_point()),
              icon=PRIM_ICONS[kind], category="Create", tip=f"Add a {label.lower()}. {PRIM_TIPS[kind]}")
        c("create_group", "Empty Group", lambda: ops.add_group(d, vp.placement_point()), icon="group_obj",
          category="Create", tip="Add an empty group: a pivot you can parent objects to (drag them onto it in the Scene list).")
        c("create_terrain", "Terrain", lambda: self.add_terrain("mountains"), icon="terrain", category="Create",
          tip="Add a procedural mountain landscape. Use the arrow for other types (hills, valleys, craters, islands…).")
        for key, label in TERRAIN_PRESETS.items():
            c(f"create_terrain_{key}", f"Terrain: {label}", lambda k=key: self.add_terrain(k), icon="terrain",
              category="Create", tip=f"Add a procedural {label.lower()} terrain.")
        c("create_water", "Water Plane", lambda: self._add_water(), icon="water", category="Create",
          tip="Add a large reflective ocean surface at sea level.")
        for lt, label in LIGHT_TYPES.items():
            tips = {"point": "Shines equally in all directions, like a light bulb.",
                    "sun": "Parallel rays from far away, like daylight. Rotate it to aim.",
                    "spot": "A cone of light, like a stage spotlight. Rotate it to aim.",
                    "area": "A soft rectangular light panel. Bigger panels give softer light."}
            c(f"create_light_{lt}", label, lambda t=lt: ops.add_light(d, t, vp.placement_point()),
              icon={"point": "point_light", "sun": "sun_light", "spot": "spot_light", "area": "area_light"}[lt],
              category="Create", tip=tips[lt])
        c("create_camera", "Camera (from current view)", self.add_camera_from_view, icon="camera",
          category="Create", tip="Add a camera exactly where you are looking from. Renders are taken through the active camera.")
        c("add_menu", "Add Object Menu…", self.popup_add_menu, shortcut="Shift+A", category="Create",
          tip="Pop up the Create menu at the mouse cursor.")
        # ---- Objects
        c("group", "Group", lambda: ops.group_selected(d), icon="group", shortcut="Ctrl+G", category="Objects",
          tip="Put the selected objects into a new group so they move together.", enabled=has_sel)
        c("ungroup", "Ungroup", lambda: ops.ungroup_selected(d), icon="ungroup", shortcut="Ctrl+Shift+G",
          category="Objects", tip="Dissolve the selected group, keeping its contents.",
          enabled=lambda: any(o.kind == "group" for o in d.selected_objects()))
        c("hide", "Hide Selected", lambda: ops.set_visibility(d, list(d.selection), False), icon="eye_off",
          shortcut="H", category="Objects", tip="Hide the selected objects.", enabled=has_sel)
        c("unhide_all", "Show All", lambda: ops.unhide_all(d), icon="eye", shortcut="Alt+H", category="Objects",
          tip="Make every hidden object and collection visible again.")
        c("lock", "Lock Selected", lambda: ops.set_locked(d, list(d.selection), True), icon="lock",
          category="Objects", tip="Lock the selected objects so they can't be clicked or moved by accident.",
          enabled=has_sel)
        c("unlock_all", "Unlock All", lambda: ops.unlock_all(d), icon="unlock", category="Objects",
          tip="Unlock every object.")
        c("land", "Land on Surface", lambda: ops.drop_to_ground(d), icon="land", shortcut="End",
          category="Objects", tip="Drop the selected objects straight down until they rest on the terrain, "
                                   "another object or the ground grid.", enabled=has_sel)
        c("snap_to_grid_now", "Snap Position to Grid", lambda: ops.snap_selected_to_grid(d), icon="snap_grid",
          category="Objects", tip="Round the selected objects' positions to the nearest grid point.", enabled=has_sel)
        c("reset_position", "Reset Position", lambda: ops.reset_transform(d, "position"), icon="reset",
          shortcut="Alt+G", category="Objects", tip="Move the selected objects back to the origin.", enabled=has_sel)
        c("reset_rotation", "Reset Rotation", lambda: ops.reset_transform(d, "rotation"), icon="rotate",
          shortcut="Alt+R", category="Objects", tip="Clear the rotation of the selected objects.", enabled=has_sel)
        c("reset_scale", "Reset Scale", lambda: ops.reset_transform(d, "scale"), icon="scale",
          shortcut="Alt+S", category="Objects", tip="Set the scale of the selected objects back to 1.", enabled=has_sel)
        c("reset_all", "Reset Transform", lambda: ops.reset_transform(d, "all"), icon="reset", category="Objects",
          tip="Reset position, rotation and scale of the selected objects.", enabled=has_sel)
        c("apply_transform", "Apply Rotation && Scale", lambda: ops.apply_transform(d), shortcut="Ctrl+A",
          icon="reset", category="Objects",
          tip="Bake the rotation and scale into the mesh so they read 0 and 1, keeping the look.", enabled=has_sel)
        for i, ax in enumerate("XYZ"):
            c(f"mirror_{ax.lower()}", f"Mirror {ax}", lambda a=i: ops.mirror_selected(d, a), icon="mirror",
              category="Objects", tip=f"Flip the selected objects along the {ax} axis.", enabled=has_sel)
        c("mirror", "Mirror", lambda: ops.mirror_selected(d, 0), icon="mirror", category="Objects",
          tip="Flip the selected objects along X. Use the arrow for Y or Z.", enabled=has_sel)
        for i, ax in enumerate("XYZ"):
            for mode in ("min", "center", "max"):
                nm = {"min": "Minimum", "center": "Centre", "max": "Maximum"}[mode]
                c(f"align_{ax.lower()}_{mode}", f"Align {ax} {nm}", lambda a=i, m=mode: ops.align_selected(d, a, m),
                  icon="align", category="Objects",
                  tip=f"Line up the selected objects' {nm.lower()} {ax} edge with the active (last-selected) object.",
                  enabled=lambda: len(d.selection) >= 2)
        c("align", "Align", lambda: ops.align_selected(d, 1, "min"), icon="align", category="Objects",
          tip="Line up selected objects with the last-selected one. Use the arrow to choose the axis and side.",
          enabled=lambda: len(d.selection) >= 2)
        c("snap", "Snap", lambda: self._toggle_snap("enabled"), icon="snap", shortcut=["Shift+Tab", "Shift+Backtab"],
          category="Objects", tip="Turn snapping on or off. While moving, objects lock onto vertices, edges, faces, "
                                   "centres, surfaces or the grid. Click the arrow next to SNAP for settings.",
          checkable=True, checked=lambda: d.snap.enabled)
        from ..app.snapping import SNAP_LABELS, SNAP_HELP
        for t, ic in (("grid", "snap_grid"), ("vertex", "vertex_mode"), ("edge", "edge_mode"),
                      ("face", "face_mode"), ("center", "frame"), ("surface", "land")):
            c(f"snap_{t}", f"Snap to {SNAP_LABELS[t]}", lambda k=t: self._toggle_snap(k), icon=ic,
              category="Objects", tip=SNAP_HELP[t] + " (Takes effect while Snap is on.)",
              checkable=True, checked=lambda k=t: d.snap.type_on(k))
        c("snap_rotation", "Snap Rotation Steps", lambda: self._toggle_snap("rotation"), icon="rotate",
          category="Objects", tip="Rotate in fixed angle steps (set the step in the SNAP settings).",
          checkable=True, checked=lambda: d.snap.rotation)
        c("snap_scale", "Snap Scale Steps", lambda: self._toggle_snap("scale"), icon="scale", category="Objects",
          tip="Scale in fixed increments (set the step in the SNAP settings).",
          checkable=True, checked=lambda: d.snap.scale)
        for key, label, val in (("slow", "Slow", 2.0), ("normal", "Normal", 8.0), ("fast", "Fast", 24.0),
                                ("veryfast", "Very Fast", 80.0)):
            c(f"fly_speed_{key}", f"Fly Speed: {label} ({val:g} units/s)",
              lambda v=val: self.viewport.set_fly_speed(v), category="View",
              tip="Camera speed for right-drag + WASD navigation. The mouse wheel adjusts it while flying.",
              checkable=True, checked=lambda v=val: abs(self.viewport.fly_speed - v) < 1e-6)
        c("new_collection", "New Collection", lambda: ops.new_collection(d), icon="collection", category="Objects",
          tip="Create a new collection (folder) in the Scene list. New objects are added to it.")
        c("convert_terrain", "Convert Terrain to Mesh", lambda: ops.convert_terrain_to_mesh(d), icon="convert",
          category="Objects", tip="Turn a terrain into a normal mesh you can edit freely (the terrain settings are dropped).",
          enabled=lambda: any(o.kind == "terrain" for o in d.selected_objects()))
        c("set_active_camera", "Set as Active Camera", lambda: ops.set_active_camera(d), icon="camera",
          category="Objects", tip="Use the selected camera for renders and camera view.",
          enabled=lambda: d.active is not None and d.active.kind == "camera")
        for mode, label, ic in (("auto", "Shade Auto Smooth", "smooth"), ("smooth", "Shade Smooth", "smooth"),
                                ("flat", "Shade Flat", "flat")):
            c(f"shade_{mode}", label, lambda m=mode: ops.set_shading(d, m), icon=ic, category="Objects",
              tip={"auto": "Smooth surfaces while keeping sharp edges crisp.",
                   "smooth": "Make the whole surface look smooth and rounded.",
                   "flat": "Show every polygon as a flat facet."}[mode], enabled=has_sel)
        # ---- Modify
        c("toggle_edit", "Edit Mode", self.toggle_edit, icon="edit_mode", shortcut="Tab", category="Modify",
          tip="Switch between Object Mode (move whole objects) and Edit Mode (change vertices, edges and faces).",
          checkable=True, checked=in_edit)
        for m, label, key, ic in (("vertex", "Vertex Select", "1", "vertex_mode"), ("edge", "Edge Select", "2", "edge_mode"),
                                  ("face", "Face Select", "3", "face_mode")):
            c(f"elem_{m}", label, lambda mm=m: self.set_elem_mode(mm), icon=ic, shortcut=key, category="Modify",
              tip=f"In Edit Mode, click to select {m}s.", checkable=True,
              checked=lambda mm=m: d.mode == "edit" and d.elem_mode == mm)
        c("extrude", "Extrude", lambda: ops.extrude(d), icon="extrude", shortcut="E", category="Modify",
          tip="Pull the selected faces outwards, creating new sides. Adjust the distance afterwards in "
              "'Adjust Last Operation' or drag the gizmo.")
        c("inset", "Inset", lambda: ops.inset(d), icon="inset", shortcut="I", category="Modify",
          tip="Create a smaller face inside each selected face, with a border of new faces.")
        c("bevel", "Bevel", lambda: ops.bevel(d), icon="bevel", shortcut="Ctrl+B", category="Modify",
          tip="Object Mode: chamfer every edge of the selected meshes. Edit Mode: bevel the selected faces.")
        c("loopcut", "Loop Cut", self.loop_cut, icon="loopcut", shortcut="Ctrl+R", category="Modify",
          tip="Add a ring of edges around the mesh. Hover an edge to preview, click to cut.",
          checkable=True, checked=lambda: d.tool == "loopcut")
        c("subdivide", "Subdivision Surface", lambda: ops.subdivide(d), icon="subdivide", shortcut="Shift+S",
          category="Modify", tip="Smooth the mesh by splitting every face into four (Catmull-Clark). "
                                 "Raise 'Levels' afterwards for an even smoother result.")
        c("union", "Boolean Union", lambda: ops.boolean_op(d, "union"), icon="union", category="Modify",
          tip="Merge two selected solids into one. Select the main object, then Shift-click the second.",
          enabled=lambda: len(d.selection) == 2)
        c("difference", "Boolean Subtract", lambda: ops.boolean_op(d, "difference"), icon="difference",
          category="Modify", tip="Cut the second-selected object out of the first-selected one.",
          enabled=lambda: len(d.selection) == 2)
        c("intersection", "Boolean Intersect", lambda: ops.boolean_op(d, "intersection"), icon="intersection",
          category="Modify", tip="Keep only the volume shared by the two selected objects.",
          enabled=lambda: len(d.selection) == 2)
        c("delete_elements", "Delete Elements", lambda: ops.delete_elements(d), icon="delete", category="Modify",
          tip="Delete the selected vertices, edges or faces (Edit Mode).", enabled=lambda: in_edit() and bool(d.elem_sel))
        c("merge", "Merge Vertices", lambda: ops.merge_vertices(d), icon="merge", shortcut="M", category="Modify",
          tip="Collapse the selected vertices into one at their centre (Edit Mode).", enabled=in_edit)
        c("make_face", "Make Face", lambda: ops.make_face(d), icon="make_face", shortcut="Shift+F",
          category="Modify", tip="Fill a new face between the selected vertices (Edit Mode).", enabled=in_edit)
        c("flip_normals", "Flip Normals", lambda: ops.flip_normals(d), icon="flip", category="Modify",
          tip="Turn the selected faces (or whole meshes) inside out.")
        c("recalc_normals", "Recalculate Normals", lambda: ops.recalc_normals(d), icon="flip", shortcut="Shift+N",
          category="Modify", tip="Make all faces point consistently outward.")
        # ---- View
        for key, label, sc_ in (("front", "Front View", "Num+1"), ("back", "Back View", "Ctrl+Num+1"),
                                ("right", "Right View", "Num+3"), ("left", "Left View", "Ctrl+Num+3"),
                                ("top", "Top View", "Num+7"), ("bottom", "Bottom View", "Ctrl+Num+7")):
            c(f"view_{key}", label, lambda k=key: vp.set_view(k), icon="perspective", shortcut=sc_, category="View",
              tip=f"Look at the scene from the {key} (orthographic).")
        c("toggle_ortho", "Perspective / Orthographic", vp.toggle_ortho, icon="perspective", shortcut="Num+5",
          category="View", tip="Switch between perspective (natural depth) and orthographic (no depth distortion).")
        c("camera_view", "Look Through Camera", self.toggle_camera_view, icon="camera_view", shortcut="Num+0",
          category="View", tip="See exactly what the active camera will render. Orbit or zoom to leave camera view.",
          checkable=True, checked=lambda: vp.through_camera)
        c("align_camera_to_view", "Align Active Camera to View", self.align_camera_to_view, icon="camera",
          shortcut="Ctrl+Alt+Num+0", category="View",
          tip="Move the active camera to your current viewpoint: the easiest way to frame a shot.")
        c("frame_selected", "Frame Selected", vp.frame_selected, icon="frame", shortcut=["F", "Num+."],
          category="View", tip="Zoom the view to fit the selected objects.")
        c("frame_all", "Frame All", vp.frame_all, icon="frame_all", shortcut="Home", category="View",
          tip="Zoom the view to fit everything.")
        for mode, label, key, ic in (("wire", "Wireframe", "F5", "wire"), ("solid", "Solid", "F6", "solid"),
                                     ("material", "Material Preview", "F7", "matpreview"),
                                     ("rendered", "Rendered Preview", "F8", "rendered")):
            c(f"shading_{mode}", label, lambda m=mode: self.set_shading(m), icon=ic, shortcut=key, category="View",
              tip={"wire": "Show only the edges of objects.",
                   "solid": "Simple fast shading with object colours.",
                   "material": "Show materials and textures lit by the sky.",
                   "rendered": "Full lighting: shadows, sky, fog and water reflections."}[mode],
              checkable=True, checked=lambda m=mode: vp.shading == m)
        c("wire_overlay", "Wireframe Overlay", self.toggle_wire_overlay, icon="wire_overlay", shortcut="Alt+W",
          category="View", tip="Draw edges on top of the shaded surfaces.", checkable=True,
          checked=lambda: vp.wire_overlay)
        c("show_grid", "Show Grid", lambda: self._toggle_vp("show_grid"), icon="grid", category="View",
          tip="Show the ground grid.", checkable=True, checked=lambda: vp.show_grid)
        c("show_axes", "Show Axis Indicator", lambda: self._toggle_vp("show_axes"), icon="move", category="View",
          tip="Show the XYZ orientation indicator (click its axes to change view).", checkable=True,
          checked=lambda: vp.show_axes)
        c("show_overlays", "Show Overlays", lambda: self._toggle_vp("show_overlays"), icon="eye", category="View",
          tip="Show the grid, gizmos and light/camera icons.", checkable=True, checked=lambda: vp.show_overlays)
        c("grid_settings", "Grid Size…", self.grid_settings, icon="grid", category="View",
          tip="Set the grid spacing used for display and snapping.")
        # ---- Materials
        c("material_editor", "Material Editor", lambda: self.show_material_editor(), icon="material",
          shortcut="Ctrl+M", category="Materials", tip="Open the Materials panel to create and edit materials.")
        c("new_material", "New Material", lambda: self._new_material(), icon="material", category="Materials",
          tip="Create a new material and apply it to the selected objects.")
        c("purge_materials", "Remove Unused Materials", lambda: ops.purge_unused_materials(d), icon="delete",
          category="Materials", tip="Delete every material that no object uses.")
        # ---- Lighting
        c("sky_panel", "Sky && Atmosphere", lambda: self._show_dock(self.sky_dock), icon="sky", category="Lighting",
          tip="Open the sky panel: sun position, sky colours, clouds, fog and ambient light.")
        c("terrain_editor", "Terrain Editor", self.show_terrain_editor, icon="terrain", shortcut="Ctrl+T",
          category="Create", tip="Open the Terrain Editor to shape the selected terrain (or create a new one).")
        # ---- Render
        c("render_image", "Render Image", self.render_image, icon="render", shortcut="F12", category="Render",
          tip="Render a high-quality picture through the active camera.")
        c("render_settings", "Render Settings…", self.render_settings, icon="render_settings", category="Render",
          tip="Choose resolution, quality, anti-aliasing, shadows, ambient occlusion and reflections.")
        c("show_render", "Show Last Render", self.show_last_render, icon="render", shortcut="F11", category="Render",
          tip="Re-open the window with the most recent render.")
        # ---- Window
        c("reset_layout", "Reset Window Layout", self.reset_layout, category="Window",
          tip="Put every panel back in its original place.")
        # ---- Help
        c("quick_start", "Quick Start Guide", self.quick_start, icon="help", shortcut="F1", category="Help",
          tip="Step-by-step introduction to building and rendering a scene.")
        c("shortcuts", "Keyboard Shortcuts", self.show_shortcuts, icon="search", category="Help",
          tip="List every command with its keyboard shortcut.")
        c("about", "About Prism98", self.about, icon="help", category="Help", tip="Version and credits.")

    # ===================================================== menus / toolbars
    def _menu(self, title, ids, parent=None):
        m = (parent or self.menuBar()).addMenu(title)
        m.setToolTipsVisible(True)
        for cid in ids:
            if cid is None:
                m.addSeparator()
            elif isinstance(cid, tuple):
                sub_title, sub_ids, sub_icon = cid
                sub = self._menu(sub_title, sub_ids, m)
                if sub_icon:
                    sub.setIcon(icon(sub_icon))
            else:
                m.addAction(self.cmds.action(cid))
        return m

    def _build_menus(self):
        mb = self.menuBar()
        prim_ids = [f"create_{k}" for k in PRIMITIVES]
        terrain_ids = [f"create_terrain_{k}" for k in TERRAIN_PRESETS]
        light_ids = [f"create_light_{k}" for k in LIGHT_TYPES]
        file_menu = self._menu("File", ["new", "new_landscape", "open"])
        self.recent_menu = file_menu.addMenu(icon("open"), "Open Recent")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        for cid in ["save", "save_as", None, "import", "export_selected", "export_all", None, "recover", "welcome",
                    None, "exit"]:
            file_menu.addSeparator() if cid is None else file_menu.addAction(self.cmds.action(cid))
        self._menu("Edit", ["undo", "redo", "show_history", None, "select_all", "deselect", "invert_selection", None,
                            "duplicate", "delete", "rename", None, "command_palette"])
        self.create_menu = self._menu("Create", prim_ids + ["create_group", None,
                                                            ("Terrain", terrain_ids, "terrain"), "create_water",
                                                            "terrain_editor", None, ("Lights", light_ids, "point_light"),
                                                            "create_camera"])
        align_ids = [f"align_{a}_{m}" for a in "xyz" for m in ("min", "center", "max")]
        self._menu("Objects", ["tool_select", "tool_move", "tool_rotate", "tool_scale", None, "group", "ungroup",
                               "new_collection", None,
                               ("Mirror", ["mirror_x", "mirror_y", "mirror_z"], "mirror"),
                               ("Align", align_ids, "align"), "land", "snap_to_grid_now",
                               ("Snapping", ["snap", None, "snap_grid", "snap_vertex", "snap_edge", "snap_face",
                                             "snap_center", "snap_surface", None, "snap_rotation", "snap_scale"],
                                "snap"), None,
                               ("Reset Transform", ["reset_position", "reset_rotation", "reset_scale", "reset_all"], "reset"),
                               "apply_transform", None, ("Shading", ["shade_auto", "shade_smooth", "shade_flat"], "smooth"),
                               "hide", "unhide_all", "lock", "unlock_all", None, "convert_terrain", "set_active_camera"])
        self._menu("Modify", ["toggle_edit", "elem_vertex", "elem_edge", "elem_face", None, "extrude", "inset",
                              "bevel", "loopcut", "subdivide", None, "merge", "make_face", "delete_elements",
                              "flip_normals", "recalc_normals", None,
                              ("Boolean", ["union", "difference", "intersection"], "union")])
        self._menu("View", ["shading_wire", "shading_solid", "shading_material", "shading_rendered", "wire_overlay",
                            None, "view_front", "view_back", "view_left", "view_right", "view_top", "view_bottom",
                            "toggle_ortho", None, "camera_view", "align_camera_to_view", None, "frame_selected",
                            "frame_all", None, ("Fly Speed (right-drag + WASD)",
                                                ["fly_speed_slow", "fly_speed_normal", "fly_speed_fast",
                                                 "fly_speed_veryfast"], "camera_view"),
                            None, "show_grid", "grid_settings", "show_axes", "show_overlays"])
        mat_menu = self._menu("Materials", ["material_editor", "new_material", "purge_materials"])
        pm = mat_menu.addMenu(icon("material"), "Add Preset Material")
        pm.setToolTipsVisible(True)
        for name in preset_library():
            a = pm.addAction(name)
            a.setToolTip(f"Create the '{name}' material and apply it to the selected objects")
            a.triggered.connect(lambda _=False, n=name: self._new_material(n))
        light_menu = self._menu("Lighting", light_ids + [None, "sky_panel"])
        sp = light_menu.addMenu(icon("sky"), "Sky Presets")
        for name in SKY_PRESETS:
            sp.addAction(name).triggered.connect(lambda _=False, n=name: self.apply_sky(n))
        self._menu("Render", ["render_image", "render_settings", "show_render", None, "camera_view",
                              "align_camera_to_view", "create_camera"])
        self._build_anim_menu()
        self.window_menu = mb.addMenu("Window")
        self._menu("Help", ["quick_start", "shortcuts", "command_palette", None, "welcome", "about"])
        # tool-button dropdown menus
        self.btn_menus = {}
        tm = QMenu(self)
        for cid in terrain_ids:
            tm.addAction(self.cmds.action(cid))
        self.btn_menus["create_terrain"] = tm
        mm = QMenu(self)
        for cid in ("mirror_x", "mirror_y", "mirror_z"):
            mm.addAction(self.cmds.action(cid))
        self.btn_menus["mirror"] = mm
        am = QMenu(self)
        for cid in align_ids:
            am.addAction(self.cmds.action(cid))
        self.btn_menus["align"] = am
        rm = QMenu(self)
        for cid in ("reset_position", "reset_rotation", "reset_scale", "apply_transform"):
            rm.addAction(self.cmds.action(cid))
        self.btn_menus["reset_all"] = rm

    def _build_toolbar(self):
        tb = QToolBar("Quick Access")
        tb.setObjectName("quick_access")
        tb.setIconSize(QSize(22, 22))
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonIconOnly)
        self.addToolBar(Qt.TopToolBarArea, tb)
        groups = [["new", "open", "save"], ["undo", "redo"], ["command_palette"],
                  ["toggle_edit", "elem_vertex", "elem_edge", "elem_face"],
                  ["shading_wire", "shading_solid", "shading_material", "shading_rendered", "wire_overlay"],
                  ["__snap__"], ["frame_selected", "frame_all", "camera_view", "toggle_ortho"]]
        from .snap_panel import snap_menu
        for g in groups:
            for cid in g:
                if cid == "__snap__":
                    sb = QToolButton()
                    sb.setDefaultAction(self.cmds.action("snap"))
                    sb.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
                    sb.setProperty("textual", True)
                    sb.setText("SNAP")
                    self.snap_menu, self.snap_panel = snap_menu(self, sb)
                    sb.setMenu(self.snap_menu)
                    sb.setPopupMode(QToolButton.MenuButtonPopup)
                    sb.setStyleSheet("QToolButton { font-weight: bold; padding-right: 16px; }"
                                     "QToolButton:checked { color: #fff3dc; background: qlineargradient(x1:0,y1:0,"
                                     "x2:0,y2:1, stop:0 #c9862b, stop:1 #9a5f12); border: 1px solid #5a3608; }")
                    self.snap_button = sb
                    tb.addWidget(sb)
                    continue
                tb.addAction(self.cmds.action(cid))
            tb.addSeparator()
        spacer = QWidget()
        spacer.setSizePolicy(spacer.sizePolicy().horizontalPolicy().Expanding,
                             spacer.sizePolicy().verticalPolicy().Preferred)
        tb.addWidget(spacer)
        search = QLineEdit()
        search.setPlaceholderText("🔍  Search commands (F3)")
        search.setFixedWidth(220)
        search.setToolTip("Type to find any command")
        search.textEdited.connect(lambda t: (self.palette_dialog.open(), self.palette_dialog.edit.setText(t),
                                             search.clear()))
        tb.addWidget(search)
        rb = QToolButton()
        rb.setDefaultAction(self.cmds.action("render_image"))
        rb.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        rb.setProperty("textual", True)
        tb.addWidget(rb)
        self.quick_bar = tb

    def _dock(self, title, widget, area, name, min_w=None):
        dk = QDockWidget(title, self)
        dk.setObjectName(name)
        dk.setWidget(widget)
        dk.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable | QDockWidget.DockWidgetClosable)
        if min_w:
            dk.setMinimumWidth(min_w)
        self.addDockWidget(area, dk)
        self.window_menu.addAction(dk.toggleViewAction())
        return dk

    def _build_docks(self):
        self.palette = ToolPalette(self, self.btn_menus)
        self.palette_dock = self._dock("Create && Tools", self.palette, Qt.LeftDockWidgetArea, "palette_dock", 172)
        self.hierarchy = HierarchyPanel(self)
        self.scene_dock = self._dock("Scene", self.hierarchy, Qt.RightDockWidgetArea, "scene_dock", 300)
        self.properties = PropertiesPanel(self)
        self.props_dock = self._dock("Properties", self.properties, Qt.RightDockWidgetArea, "props_dock", 300)
        self.materials = MaterialEditor(self)
        self.mat_dock = self._dock("Materials", self.materials, Qt.RightDockWidgetArea, "mat_dock", 300)
        self.environment = EnvironmentPanel(self)
        self.sky_dock = self._dock("Sky && Atmosphere", self.environment, Qt.RightDockWidgetArea, "sky_dock", 300)
        self.terrain = TerrainEditor(self)
        self.terrain_dock = self._dock("Terrain Editor", self.terrain, Qt.RightDockWidgetArea, "terrain_dock", 300)
        self.splitDockWidget(self.scene_dock, self.props_dock, Qt.Vertical)
        self.tabifyDockWidget(self.props_dock, self.mat_dock)
        self.tabifyDockWidget(self.mat_dock, self.sky_dock)
        self.tabifyDockWidget(self.sky_dock, self.terrain_dock)
        self.props_dock.raise_()
        self.bottom = BottomPanel(self)
        self.bottom_dock = self._dock("Tool Options  ·  Help  ·  History", self.bottom, Qt.BottomDockWidgetArea,
                                      "bottom_dock")
        self.bottom.setMinimumHeight(120)
        self.resizeDocks([self.scene_dock, self.props_dock], [260, 520], Qt.Vertical)
        self.resizeDocks([self.bottom_dock], [215], Qt.Vertical)
        self.resizeDocks([self.props_dock], [340], Qt.Horizontal)
        # Animation workspace docks (hidden in the Modeling workspace)
        from .timeline import TimelinePanel
        from .animation_panel import AnimationPanel
        self.timeline = TimelinePanel(self)
        self.timeline_dock = self._dock("Timeline", self.timeline, Qt.BottomDockWidgetArea, "timeline_dock")
        self.anim_panel = AnimationPanel(self)
        self.anim_dock = self._dock("Animation", self.anim_panel, Qt.RightDockWidgetArea, "anim_dock", 300)
        self.timeline_dock.hide()
        self.anim_dock.hide()
        self.window_menu.addSeparator()
        self.window_menu.addAction(self.cmds.action("reset_layout"))
        self.window_menu.addAction(self.cmds.action("welcome"))

    # ===================================================== animation workspace
    def _register_anim_commands(self):
        c = self.cmds.add
        ac = self.anim
        in_anim = lambda: self.workspace == "animation"
        c("workspace_modeling", "Modeling Workspace", lambda: self.set_workspace("modeling"), icon="cube",
          shortcut="Ctrl+1", category="Window", tip="Switch to the Modeling workspace (create and shape objects).",
          checkable=True, checked=lambda: self.workspace == "modeling")
        c("workspace_animation", "Animation Workspace", lambda: self.set_workspace("animation"), icon="timeline",
          shortcut="Ctrl+2", category="Window",
          tip="Switch to the Animation workspace: timeline, keyframes, playback and curves. Same scene, same objects.",
          checkable=True, checked=lambda: self.workspace == "animation")
        c("insert_key", "Insert Keyframe", lambda: ac.insert_keys(), icon="key", shortcut="K", category="Animation",
          tip="Record the selected objects' position, rotation and scale at the current frame.")
        for p, label in (("position", "Position"), ("rotation", "Rotation"), ("scale", "Scale"),
                         ("visible", "Visibility")):
            c(f"insert_key_{p}", f"Insert Keyframe: {label}", lambda pp=p: ac.insert_keys(props=[pp], label=f"Key {pp}"),
              icon="key", category="Animation", tip=f"Key only the {label.lower()} of the selected objects.")
        c("delete_key", "Delete Keyframe at Frame", lambda: ac.remove_keys_here(), shortcut="Alt+K", icon="delete",
          category="Animation", tip="Remove the selected objects' keys on the current frame.")
        c("autokey", "Auto-Key", self._toggle_autokey, icon="record", category="Animation",
          tip="When on, any change you make to an object (in the Animation workspace) automatically records a "
              "keyframe at the current frame.", checkable=True, checked=lambda: ac.autokey)
        c("play_pause", "Play / Pause", ac.toggle_play, icon="play", shortcut="Space", category="Animation",
          tip="Play the animation (Space).", enabled=in_anim)
        c("stop", "Stop", lambda: ac.stop(True), icon="stop", category="Animation",
          tip="Stop playback and return to the start frame.", enabled=in_anim)
        c("prev_frame", "Previous Frame", lambda: ac.step(-1), icon="prev_frame", shortcut="Left",
          category="Animation", tip="Step back one frame (Left arrow).", enabled=in_anim)
        c("next_frame", "Next Frame", lambda: ac.step(1), icon="next_frame", shortcut="Right", category="Animation",
          tip="Step forward one frame (Right arrow).", enabled=in_anim)
        c("prev_key", "Previous Keyframe", lambda: ac.jump_key(-1), icon="prev_key", shortcut="Down",
          category="Animation", tip="Jump to the previous keyframe (Down arrow).", enabled=in_anim)
        c("next_key", "Next Keyframe", lambda: ac.jump_key(1), icon="next_key", shortcut="Up", category="Animation",
          tip="Jump to the next keyframe (Up arrow).", enabled=in_anim)
        c("first_frame", "Jump to Start", ac.jump_start, icon="first", shortcut="Shift+Left", category="Animation",
          tip="Go to the first frame (Shift+Left).", enabled=in_anim)
        c("last_frame", "Jump to End", ac.jump_end, icon="last", shortcut="Shift+Right", category="Animation",
          tip="Go to the last frame (Shift+Right).", enabled=in_anim)
        c("loop_playback", "Loop Playback", lambda: ac.set_setting("loop", not (ac.active().loop if ac.active() else True),
                                                                   "Loop"),
          icon="loop", category="Animation", tip="Repeat the animation when playback reaches the end frame.",
          checkable=True, checked=lambda: bool(ac.active() and ac.active().loop))
        c("graph_editor", "Graph Editor", self._toggle_graph, icon="graph", category="Animation",
          tip="Show animation curves instead of the dope sheet: shape tweening with Bezier handles.",
          checkable=True, checked=lambda: self.timeline.stack.currentIndex() == 1)
        c("new_animation", "New Animation…", lambda: self.anim_panel._new(), icon="new", category="Animation",
          tip="Create another named animation (Idle, Walk, Door Open…) in this project.")
        c("render_animation", "Render Animation…", self.render_animation, icon="render", shortcut="Ctrl+F12",
          category="Render", tip="Render every frame of an animation to PNG images and/or an MP4/GIF video.")
        ac.playingChanged.connect(self._playing_changed)
        ac.frameChanged.connect(lambda f: self._sync_frame_spin())
        ac.animChanged.connect(self._sync_frame_spin)

    def _toggle_autokey(self):
        self.anim.autokey = not self.anim.autokey
        self.cmds.refresh()
        self.viewport.update()
        self.flash("Auto-Key ON: changes are recorded as keyframes at the current frame." if self.anim.autokey
                   else "Auto-Key off.", 3500)

    def _toggle_graph(self):
        self.timeline.set_mode("dope" if self.timeline.stack.currentIndex() == 1 else "graph")
        self.cmds.refresh()

    def _playing_changed(self, playing):
        a = self.cmds.action("play_pause")
        a.setIcon(icon("pause" if playing else "play"))
        a.setText("Pause" if playing else "Play")

    def _build_anim_menu(self):
        from ..anim.presets import PRESETS
        m = self._menu("Animation", ["workspace_animation", None, "insert_key",
                                     ("Insert Keyframe For", ["insert_key_position", "insert_key_rotation",
                                                              "insert_key_scale", "insert_key_visible"], "key"),
                                     "delete_key", "autokey", None, "play_pause", "stop", "first_frame",
                                     "prev_key", "prev_frame", "next_frame", "next_key", "last_frame",
                                     "loop_playback", None, "graph_editor", "new_animation", "render_animation"])
        pm = m.addMenu(icon("timeline"), "Apply Preset")
        for k, (label, tip, _, _) in PRESETS.items():
            a = pm.addAction(label)
            a.setToolTip(tip)
            a.triggered.connect(lambda _=False, kk=k: self.anim.apply_preset(kk))
        pm.setToolTipsVisible(True)

    def _build_anim_toolbar(self):
        from PySide6.QtWidgets import QSpinBox
        self.addToolBarBreak(Qt.TopToolBarArea)
        tb = QToolBar("Animation")
        tb.setObjectName("anim_toolbar")
        tb.setIconSize(QSize(22, 22))
        tb.setMovable(False)
        self.addToolBar(Qt.TopToolBarArea, tb)
        for cid in ("tool_select", "tool_move", "tool_rotate", "tool_scale"):
            tb.addAction(self.cmds.action(cid))
        tb.addSeparator()
        for cid in ("insert_key", "delete_key"):
            b = QToolButton()
            b.setDefaultAction(self.cmds.action(cid))
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            b.setProperty("textual", True)
            tb.addWidget(b)
        ak = QToolButton()
        ak.setDefaultAction(self.cmds.action("autokey"))
        ak.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        ak.setProperty("textual", True)
        ak.setStyleSheet("QToolButton:checked { background: #8f1d14; border: 1px solid #ff6a5a; color: white; "
                         "font-weight: bold; }")
        tb.addWidget(ak)
        tb.addSeparator()
        for cid in ("first_frame", "prev_key", "prev_frame", "play_pause", "stop", "next_frame", "next_key",
                    "last_frame"):
            tb.addAction(self.cmds.action(cid))
        tb.addSeparator()
        tb.addWidget(QLabel(" Frame "))
        self.frame_spin = QSpinBox()
        self.frame_spin.setRange(-100000, 100000)
        self.frame_spin.setKeyboardTracking(False)
        self.frame_spin.setToolTip("Current frame (type a number to jump)")
        self.frame_spin.setMinimumWidth(80)
        self.frame_spin.valueChanged.connect(lambda v: self.anim.set_frame(v))
        tb.addWidget(self.frame_spin)
        self.frame_end_label = QLabel()
        tb.addWidget(self.frame_end_label)
        tb.addSeparator()
        tb.addAction(self.cmds.action("loop_playback"))
        tb.addAction(self.cmds.action("graph_editor"))
        tb.addSeparator()
        rb = QToolButton()
        rb.setDefaultAction(self.cmds.action("render_animation"))
        rb.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        rb.setProperty("textual", True)
        tb.addWidget(rb)
        tb.hide()
        self.anim_toolbar = tb

    def _sync_frame_spin(self, *_):
        if not hasattr(self, "frame_spin"):
            return
        self.frame_spin.blockSignals(True)
        self.frame_spin.setValue(int(round(self.anim.frame)))
        self.frame_spin.blockSignals(False)
        a = self.anim.active()
        self.frame_end_label.setText(f" / {a.start:g}–{a.end:g} @ {a.fps:g} fps " if a else "  (no animation yet) ")

    def _build_workspace_switcher(self):
        w = QWidget(self.menuBar())
        self.ws_switcher = w          # keep a Python reference (setCornerWidget doesn't own it in PySide)
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 6, 0)
        lay.setSpacing(2)
        self.ws_buttons = {}
        for key, label, ic in (("modeling", "Modeling", "cube"), ("animation", "Animation", "timeline")):
            b = QToolButton()
            b.setText(label)
            b.setIcon(icon(ic))
            b.setIconSize(QSize(18, 18))
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            b.setCheckable(True)
            b.setToolTip(self.cmds[f"workspace_{key}"].tip + f"  ({self.cmds[f'workspace_{key}'].shortcut_text()})")
            b.setStyleSheet("QToolButton { padding: 3px 12px; font-weight: bold; }"
                            "QToolButton:checked { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #3fa7a1,"
                            " stop:1 #2a7975); color: white; border: 1px solid #144744; }")
            b.clicked.connect(lambda _=False, k=key: self.set_workspace(k))
            lay.addWidget(b)
            self.ws_buttons[key] = b
        self.ws_buttons["modeling"].setChecked(True)
        self.menuBar().setCornerWidget(w, Qt.TopRightCorner)

    def _default_anim_layout(self):
        for dk in (self.palette_dock, self.bottom_dock, self.mat_dock, self.sky_dock, self.terrain_dock):
            dk.hide()
        for dk in (self.scene_dock, self.props_dock):
            dk.show()
            dk.setFloating(False)
        self.addDockWidget(Qt.BottomDockWidgetArea, self.timeline_dock)
        self.timeline_dock.show()
        self.anim_dock.show()
        self.tabifyDockWidget(self.props_dock, self.anim_dock)
        self.anim_dock.raise_()
        self.resizeDocks([self.timeline_dock], [300], Qt.Vertical)

    def set_workspace(self, ws):
        if ws not in ("modeling", "animation"):
            return
        if ws != self.workspace:
            self._ws_states[self.workspace] = self.saveState(1)
            self.workspace = ws
            st = self._ws_states.get(ws)
            if ws == "animation":
                self.anim.enabled = True
                if not (isinstance(st, QByteArray) and self.restoreState(st, 1)):
                    self._default_anim_layout()
                # the animation toolbar always gets its own row under the main toolbar
                if self.toolBarArea(self.anim_toolbar) != Qt.TopToolBarArea:
                    self.addToolBar(Qt.TopToolBarArea, self.anim_toolbar)
                if not self.toolBarBreak(self.anim_toolbar):
                    self.insertToolBarBreak(self.anim_toolbar)
                self.anim_toolbar.show()
                self.timeline_dock.show()
                self.anim_dock.show()
                self.timeline.fit()
                if self.doc.mode == "edit":
                    self.doc.exit_edit()
            else:
                self.anim.enabled = False
                self.anim.pause()
                if isinstance(st, QByteArray):
                    self.restoreState(st, 1)
                self.timeline_dock.hide()
                self.anim_dock.hide()
                self.anim_toolbar.hide()
                for dk in (self.scene_dock, self.props_dock):
                    if not dk.isVisible() and st is None:
                        dk.show()
        for k, b in self.ws_buttons.items():
            b.setChecked(k == self.workspace)
        self._sync_frame_spin()
        self.cmds.refresh()
        self.viewport.update()
        self.flash("Animation workspace: select an object, press K to key it, move the playhead, change it, key "
                   "again, then press Space to play." if ws == "animation" else "Modeling workspace.", 6000)

    def show_key_menu(self, gpos):
        from ..anim import editing as ed
        from ..anim.model import INTERPOLATIONS
        ac = self.anim
        a = ac.active()
        m = QMenu(self)
        m.setToolTipsVisible(True)
        has = bool(ac.sel) and a is not None
        im = m.addMenu(icon("graph"), "Interpolation")
        cur = {k.interp for _, k in ed.selected_keys(a, ac.sel)} if a else set()
        for k, v in INTERPOLATIONS.items():
            act = im.addAction(("✔ " if cur == {k} else "    ") + v)
            act.triggered.connect(lambda _=False, kk=k: ac.set_interpolation(kk))
        im.setEnabled(has)
        m.addSeparator()
        for text, fn, need in (("Copy\tCtrl+C", ac.copy, True), ("Paste at Playhead\tCtrl+V", ac.paste, False),
                               ("Duplicate at Playhead\tShift+D", ac.duplicate, True),
                               ("Delete\tDelete", ac.delete_selected, True)):
            act = m.addAction(text)
            act.triggered.connect(fn)
            act.setEnabled(has or not need)
        m.addSeparator()
        m.addAction("Select All Keys").triggered.connect(lambda: a and ac.select(ed.all_keys(a)))
        m.addAction("Deselect").triggered.connect(lambda: ac.select(set()))
        m.addSeparator()

        def ask_float(title, label, value, lo, hi, dec=2):
            v, ok = QInputDialog.getDouble(self, title, label, value, lo, hi, dec)
            return v if ok else None

        def scale():
            v = ask_float("Scale Timing", "Factor (2 = twice as slow, 0.5 = twice as fast):", 2.0, 0.01, 100)
            if v:
                sel = set(ac.sel)
                ac.edit("Scale Timing", lambda an: ed.scale_keys(an, sel, v, None, ac.snap_frames))

        def shift():
            v = ask_float("Shift Timing", "Move keys by frames (negative = earlier):", 10, -100000, 100000, 1)
            if v is not None:
                sel = set(ac.sel)
                ac.edit("Shift Keys", lambda an: ed.move_keys(an, sel, v, ac.snap_frames))

        def repeat():
            v, ok = QInputDialog.getInt(self, "Repeat Section", "Number of extra repetitions:", 2, 1, 1000)
            if ok:
                sel = set(ac.sel)
                ac.edit("Repeat Keys", lambda an: ed.repeat_keys(an, sel, v, ac.snap_frames))

        def range_sel():
            keys = ed.selected_keys(a, ac.sel)
            fr = [k.frame for _, k in keys]

            def run(an):
                an.start, an.end = float(min(fr)), float(max(fr))
            ac.edit("Range from Selection", run)
            self.timeline.fit()

        for text, fn, tip in (
                ("Reverse", lambda: ac.edit("Reverse Keys", lambda an: ed.reverse_keys(an, set(ac.sel), ac.snap_frames)),
                 "Play the selected section backwards"),
                ("Scale Timing…", scale, "Stretch or squash the timing of the selected keys"),
                ("Shift Timing…", shift, "Move the selected keys earlier or later"),
                ("Repeat Section…", repeat, "Repeat the selected keys after themselves"),
                ("Make Loopable", lambda: ac.edit("Make Loop", lambda an: ed.make_loop(an, list({c for c, _ in ac.sel}))),
                 "Copy the first key of each selected track to the end frame"),
                ("Set Start/End to Selection", range_sel, "Make the playback range match the selected keys")):
            act = m.addAction(text)
            act.setToolTip(tip)
            act.triggered.connect(fn)
            act.setEnabled(has)
        m.addSeparator()
        m.addAction("Add Marker at Playhead").triggered.connect(lambda: self.timeline.dope.add_marker(ac.frame))
        m.exec(gpos)

    def render_animation(self):
        from .anim_render import AnimationRenderDialog
        if not self.doc.scene.animations:
            self.show_problem("There's no animation yet. Switch to the Animation workspace and insert keyframes (K).")
            return
        if self.anim_render_dialog is None:
            self.anim_render_dialog = AnimationRenderDialog(self)
        self.anim_render_dialog.load()
        self.anim_render_dialog.show()
        self.anim_render_dialog.raise_()

    def _build_statusbar(self):
        sb = self.statusBar()
        self.msg_label = QLabel("Welcome to Prism98. Hover over any tool to learn what it does.")
        self.msg_label.setStyleSheet("padding: 0 6px;")
        sb.addWidget(self.msg_label, 1)
        self.stats_label = QLabel()
        self.stats_label.setStyleSheet("padding: 0 8px; color: #9aa1aa;")
        sb.addPermanentWidget(self.stats_label)
        self._msg_timer = QTimer(self)
        self._msg_timer.setSingleShot(True)
        self._msg_timer.timeout.connect(lambda: (self.msg_label.setStyleSheet("padding: 0 6px;"),
                                                 self.msg_label.setText("Ready.")))

    # ===================================================== state updates
    def _doc_changed(self):
        self.cmds.refresh()
        name = os.path.basename(self.doc.path) if self.doc.path else "Untitled"
        self.setWindowTitle(f"{name}{' *' if self.doc.dirty else ''} - {APP_NAME}")
        sc = self.doc.scene
        nsel = len(self.doc.selection)
        self.stats_label.setText(f"Objects: {len(sc.objects)}   ·   Selected: {nsel}   ·   "
                                 f"Mode: {'Edit' if self.doc.mode == 'edit' else 'Object'}   ·   "
                                 f"Grid: {sc.grid_size:g}")

    def flash(self, text, ms=4000):
        self.msg_label.setStyleSheet("padding: 0 6px; color: #f4d35e; font-weight: bold;")
        self.msg_label.setText(text)
        self._msg_timer.start(max(ms, 2500))

    def show_problem(self, text):
        self.flash("⚠ " + text, 7000)
        self.bottom.help.setHtml(f"<h3 style='color:#f0a540'>Can't do that yet</h3><p>{text}</p>")

    def _gl_failed(self, err):
        QMessageBox.critical(self, "OpenGL problem",
                             "Prism98 needs OpenGL 3.3 for its 3D viewport and renderer, but it could not be "
                             "started on this computer. Updating the graphics driver usually fixes this.\n\n" + err[:1500])

    # ===================================================== small helpers
    def _show_dock(self, dock):
        dock.show()
        dock.raise_()

    def _toggle_vp(self, attr):
        setattr(self.viewport, attr, not getattr(self.viewport, attr))
        self.viewport.update()
        self.cmds.refresh()

    def _toggle_snap(self, field):
        s = self.doc.snap
        setattr(s, field, not getattr(s, field))
        if field != "enabled" and getattr(s, field) and not s.enabled:
            s.enabled = True          # choosing a snap type implies you want snapping
        self.snap_settings_changed()
        if field == "enabled":
            self.flash(s.summary(), 2500)

    def snap_settings_changed(self):
        self.settings.setValue("snap", self.doc.snap.to_json())
        self.cmds.refresh()
        if getattr(self, "snap_button", None) is not None:
            self.snap_button.setText("SNAP")
        if getattr(self, "bottom", None) is not None:
            self.bottom.update_snap()
        if getattr(self, "snap_panel", None) is not None and not self.snap_menu.isVisible():
            self.snap_panel.load()
        self.viewport.update()

    def _fly_speed_changed(self, v):
        self.settings.setValue("fly_speed", float(v))
        self.cmds.refresh()
        if getattr(self, "bottom", None) is not None:
            self.bottom.update_fly_speed()

    def set_shading(self, mode):
        self.viewport.set_shading(mode)
        self.cmds.refresh()

    def toggle_wire_overlay(self):
        self.viewport.wire_overlay = not self.viewport.wire_overlay
        self.viewport.update()
        self.cmds.refresh()

    def _dup(self):
        s = self.doc.snap
        step = s.grid_increment if (s.enabled and s.grid) else self.doc.scene.grid_size
        ops.duplicate_selected(self.doc, offset=(step, 0.0, 0.0))
        self.doc.set_tool("move")
        self.flash("Duplicated: drag the gizmo (or the object) to place the copy.", 4000)

    def _delete(self):
        if self.doc.mode == "edit":
            ops.delete_elements(self.doc)
        else:
            ops.delete_selected(self.doc)

    def rename_active(self):
        a = self.doc.active
        if a is None:
            return
        name, ok = QInputDialog.getText(self, "Rename", "New name:", text=a.name)
        if ok:
            ops.rename(self.doc, a.id, name)

    def toggle_edit(self):
        if self.doc.mode == "edit":
            self.doc.exit_edit()
            if self.doc.tool == "loopcut":
                self.doc.set_tool("select")
        else:
            if self.doc.enter_edit():
                self.flash("Edit Mode: choose Vertex (1), Edge (2) or Face (3) and click to select. Tab to exit.", 6000)
        self.cmds.refresh()

    def set_elem_mode(self, m):
        if self.doc.mode != "edit":
            if not self.doc.enter_edit():
                return
        self.doc.set_elem_mode(m)
        self.cmds.refresh()

    def loop_cut(self):
        d = self.doc
        if d.mode != "edit":
            if not d.enter_edit():
                return
        if d.elem_mode == "edge" and len(d.elem_sel) == 1:
            ops.loop_cut(d)
            return
        d.set_tool("select" if d.tool == "loopcut" else "loopcut")
        if d.tool == "loopcut":
            self.flash("Loop Cut: hover an edge to preview the cut, then click. Esc to cancel.", 6000)
        self.cmds.refresh()

    def add_terrain(self, preset):
        ops.add_terrain(self.doc, preset)
        self.viewport.frame_selected()
        if self.viewport.shading == "solid":
            self.set_shading("material")
        self.flash("Terrain added. Shape it in the Terrain Editor tab on the right.", 5000)
        self._show_dock(self.terrain_dock)

    def _add_water(self):
        ops.add_water(self.doc)
        if self.viewport.shading == "solid":
            self.set_shading("material")

    def add_camera_from_view(self):
        vp = self.viewport
        eye = vp.cam.eye()
        ops.add_camera(self.doc, eye, vp.cam.target, fov=None)
        cam = self.doc.active
        cam.camera.focal_length = 36.0 / (2 * np.tan(np.radians(vp.cam.fov) / 2) * (16 / 9)) * 1.0
        cam.camera.focal_length = float(np.clip(cam.camera.focal_length, 12, 200))
        self.doc.commit("Camera Lens")
        self.flash("Camera added at your current view. Press Numpad 0 (or View > Look Through Camera) to see its shot.", 6000)

    def align_camera_to_view(self):
        sc = self.doc.scene
        cam = sc.objects.get(sc.active_camera) if sc.active_camera else None
        if cam is None:
            self.add_camera_from_view()
            return
        vp = self.viewport
        if vp.through_camera:
            self.flash("You're already looking through the camera. Orbit first to pick a new viewpoint.", 4000)
            return
        eye = vp.cam.eye()
        w = np.eye(4)
        w[:3, :3] = mu.rotation_looking(vp.cam.target - eye)
        w[:3, 3] = eye
        sc.set_world_matrix(cam.id, w)
        cam.scale = np.ones(3)
        cam.camera.focus_distance = float(vp.cam.distance)
        self.doc.commit("Align Camera to View")
        vp.through_camera = True
        self.cmds.refresh()
        vp.update()

    def toggle_camera_view(self):
        vp = self.viewport
        if vp.through_camera:
            vp.leave_camera_view()
        else:
            sc = self.doc.scene
            if sc.active_camera not in sc.objects:
                self.show_problem("There's no camera yet. Use Create > Camera (or Render > Add Camera) first.")
                return
            vp.through_camera = True
        vp.update()
        self.cmds.refresh()

    def popup_add_menu(self):
        self.create_menu.exec(QCursor.pos())

    def grid_settings(self):
        v, ok = QInputDialog.getDouble(self, "Grid Size", "Grid spacing (world units):", self.doc.scene.grid_size,
                                       0.01, 100, 2)
        if ok:
            self.doc.scene.grid_size = v
            self.doc.commit("Grid Size")

    def _new_material(self, preset=None):
        mid = ops.new_material(self.doc, preset)
        self.show_material_editor(mid)
        if self.viewport.shading == "solid":
            self.set_shading("material")

    def show_material_editor(self, mid=None):
        self._show_dock(self.mat_dock)
        if mid:
            self.materials.show_material(mid)

    def show_terrain_editor(self):
        self._show_dock(self.terrain_dock)

    def apply_sky(self, name):
        apply_sky_preset(self.doc.scene.environment, name)
        self.doc.commit(f"Sky Preset: {name}")
        if self.viewport.shading in ("solid", "wire"):
            self.set_shading("rendered")

    # ===================================================== context menu
    def viewport_context_menu(self, gpos, picked):
        d = self.doc
        m = QMenu(self)
        m.setToolTipsVisible(True)
        A = self.cmds.action
        if d.mode == "edit":
            for cid in ("elem_vertex", "elem_edge", "elem_face", None, "extrude", "inset", "bevel", "loopcut",
                        "subdivide", None, "merge", "make_face", "delete_elements", "flip_normals", None,
                        "select_all", "invert_selection", "frame_selected", None, "toggle_edit"):
                m.addSeparator() if cid is None else m.addAction(A(cid))
        elif picked is not None:
            o = d.scene.objects.get(picked)
            title = m.addAction(icon("cube"), o.name if o else "")
            title.setEnabled(False)
            m.addSeparator()
            km = m.addMenu(icon("key"), "Insert Keyframe")
            for cid in ("insert_key", "insert_key_position", "insert_key_rotation", "insert_key_scale",
                        "insert_key_visible", None, "delete_key"):
                km.addSeparator() if cid is None else km.addAction(A(cid))
            if o is not None and o.kind == "mesh":
                m.addAction(A("toggle_edit"))
            if o is not None and o.kind == "terrain":
                m.addAction(A("terrain_editor"))
                m.addAction(A("convert_terrain"))
            if o is not None and o.kind == "camera":
                m.addAction(A("set_active_camera"))
                m.addAction(A("camera_view"))
            if o is not None and o.is_renderable_mesh:
                mm = m.addMenu(icon("material"), "Material")
                for mat in sorted(d.scene.materials.values(), key=lambda x: x.name.lower()):
                    a = mm.addAction(("✔ " if o.material == mat.id else "    ") + mat.name)
                    a.triggered.connect(lambda _=False, mid=mat.id: self._safe(lambda: ops.assign_material(d, mid)))
                mm.addSeparator()
                mm.addAction(A("new_material"))
                pm = mm.addMenu("Preset")
                for name in preset_library():
                    pm.addAction(name).triggered.connect(lambda _=False, n=name: self._new_material(n))
                sm = m.addMenu(icon("smooth"), "Shading")
                for cid in ("shade_auto", "shade_smooth", "shade_flat"):
                    sm.addAction(A(cid))
            for cid in (None, "rename", "duplicate", "delete", None, "group", "ungroup", None, "land",
                        "frame_selected", None, "hide", "lock"):
                m.addSeparator() if cid is None else m.addAction(A(cid))
            rm = m.addMenu(icon("reset"), "Reset Transform")
            for cid in ("reset_position", "reset_rotation", "reset_scale", "reset_all", "apply_transform"):
                rm.addAction(A(cid))
            mi = m.addMenu(icon("mirror"), "Mirror")
            for cid in ("mirror_x", "mirror_y", "mirror_z"):
                mi.addAction(A(cid))
            if len(d.selection) == 2:
                bm = m.addMenu(icon("union"), "Boolean")
                for cid in ("union", "difference", "intersection"):
                    bm.addAction(A(cid))
        else:
            m.addMenu(self.create_menu)
            m.addSeparator()
            for cid in ("frame_all", "unhide_all", None, "shading_solid", "shading_material", "shading_rendered",
                        None, "sky_panel", "render_image"):
                m.addSeparator() if cid is None else m.addAction(A(cid))
        m.exec(gpos)

    def _safe(self, fn):
        try:
            fn()
        except ops.OpError as e:
            self.show_problem(str(e))

    # ===================================================== files
    def confirm_discard(self) -> bool:
        if not self.doc.dirty:
            return True
        r = QMessageBox.question(self, "Unsaved changes", "Save changes to the current project first?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save)
        if r == QMessageBox.Save:
            return self.file_save()
        return r == QMessageBox.Discard

    def _reset_view(self):
        vp = self.viewport
        vp.through_camera = False
        vp.cam.__init__()
        vp.update()

    def file_new(self, ask=True):
        if ask and not self.confirm_discard():
            return
        self.doc.replace_scene(Scene(), None, "New Scene")
        self.doc.active_collection = "Collection"
        self._reset_view()
        self._reset_anim()
        self.set_shading("solid")
        self.flash("New scene. Add objects with the Create palette on the left.")

    def file_new_landscape(self, ask=True):
        if ask and not self.confirm_discard():
            return
        self.doc.replace_scene(Scene(), None, "New Landscape")
        self.doc.active_collection = "Collection"
        self._reset_anim()
        self.build_starter_landscape()
        self.set_shading("rendered")

    def build_starter_landscape(self):
        d = self.doc
        apply_sky_preset(d.scene.environment, "Fair Weather")
        ops.add_terrain(d, "mountains", seed=1987)
        t = d.active
        t.terrain.size = 60.0
        t.terrain.height = 12.0
        from ..terrain.generator import generate_mesh
        t.mesh = generate_mesh(t.terrain)
        ops.add_water(d, height=1.6)
        ops.add_primitive(d, "sphere", at=(0, 0, 0))
        s = d.active
        s.name = "Chrome Sphere"
        s.scale = np.array([1.6, 1.6, 1.6])
        s.position = np.array([2.0, 16.0, 18.0])
        ops.new_material(d, "Chrome")
        ops.drop_to_ground(d)
        ops.add_camera(d, eye=(-4.0, 9.0, 52.0), target=(1.0, 6.0, 8.0))
        d.active.camera.focal_length = 30.0
        d.select([])
        d.reset_history("New Landscape")
        d.dirty = False
        d.fileChanged.emit()
        vp = self.viewport
        vp.through_camera = False
        vp.cam.target = np.array([0.0, 5.0, 4.0])
        vp.cam.distance = 62.0
        vp.cam.yaw = 8.0
        vp.cam.pitch = 18.0
        vp.update()

    def file_open(self, path=None):
        if not self.confirm_discard():
            return
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Open Project", self._last_dir(), PROJECT_FILTER)
            if not path:
                return
        self.load_path(path)

    def load_path(self, path, label="Open"):
        try:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            scene, extra = project_io.load_project(path)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Open failed", f"Couldn't open {os.path.basename(path)}:\n{e}")
            return False
        QApplication.restoreOverrideCursor()
        self.doc.replace_scene(scene, path if label == "Open" else None, label)
        self.doc.active_collection = scene.collections[0].name if scene.collections else "Collection"
        self._reset_view()
        if extra.get("view"):
            self.viewport.cam.from_dict(extra["view"])
        if extra.get("shading") in ("wire", "solid", "material", "rendered"):
            self.set_shading(extra["shading"])
        self._reset_anim(extra.get("anim_frame"))
        if label == "Open":
            self._add_recent(path)
            self.flash(f"Opened {os.path.basename(path)}")
        return True

    def _reset_anim(self, frame=None):
        ac = self.anim
        ac.stop(rewind=False)
        ac.sel = set()
        a = ac.active()
        try:
            ac.frame = float(frame) if frame is not None else (a.start if a else 1.0)
        except (TypeError, ValueError):
            ac.frame = a.start if a else 1.0
        ac.evaluate()
        ac.animChanged.emit()
        ac.frameChanged.emit(ac.frame)
        if hasattr(self, "timeline"):
            self.timeline.fit()

    def _extra(self):
        return {"view": self.viewport.cam.to_dict(), "shading": self.viewport.shading, "app": __version__,
                "anim_frame": self.anim.frame}

    def file_save(self) -> bool:
        if not self.doc.path:
            return self.file_save_as()
        try:
            project_io.save_project(self.doc.scene, self.doc.path, self._extra())
        except Exception as e:
            QMessageBox.warning(self, "Save failed", f"Couldn't save the project:\n{e}")
            return False
        self.doc.mark_saved(self.doc.path)
        self._add_recent(self.doc.path)
        self.flash(f"Saved {os.path.basename(self.doc.path)}")
        return True

    def file_save_as(self) -> bool:
        start = self.doc.path or os.path.join(self._last_dir(), "Untitled.prism98")
        path, _ = QFileDialog.getSaveFileName(self, "Save Project As", start, PROJECT_FILTER)
        if not path:
            return False
        if not path.lower().endswith(".prism98"):
            path += ".prism98"
        self.doc.path = path
        return self.file_save()

    def file_import(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import Model", self._last_dir(), mesh_io.IMPORT_FILTER)
        if not path:
            return
        try:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            items = mesh_io.import_file(path)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Import failed", f"Couldn't import {os.path.basename(path)}:\n{e}")
            return
        QApplication.restoreOverrideCursor()
        ops.add_imported(self.doc, items, os.path.basename(path))
        self.viewport.frame_selected()
        self.flash(f"Imported {len(items)} object(s) from {os.path.basename(path)}")

    def file_export(self, selected_only):
        sc = self.doc.scene
        if selected_only:
            ids = set()
            for i in self.doc.selection:
                ids.add(i)
                ids.update(x.id for x in sc.descendants(i))
        else:
            ids = {i for i in sc.order if sc.is_visible(i)}
        items = []
        for i in sc.order:
            o = sc.objects[i]
            if i in ids and o.is_renderable_mesh and o.mesh.n_faces:
                m = sc.material_of(o)
                items.append((o.name, o.mesh, sc.world_matrix(i), m.base_color if m else None))
        if not items:
            self.show_problem("There are no mesh objects to export." + (" Select some first." if selected_only else ""))
            return
        path, filt = QFileDialog.getSaveFileName(self, "Export Model", os.path.join(self._last_dir(), "export.obj"),
                                                 mesh_io.EXPORT_FILTER)
        if not path:
            return
        if not os.path.splitext(path)[1]:
            for k, ext in mesh_io.EXPORT_FORMATS.items():
                if k in filt:
                    path += ext
        try:
            mesh_io.export_file(path, items)
        except Exception as e:
            QMessageBox.warning(self, "Export failed", str(e))
            return
        self.flash(f"Exported {len(items)} object(s) to {os.path.basename(path)}")

    def _last_dir(self):
        rec = self.recent_files()
        if rec:
            return os.path.dirname(rec[0])
        docs = Path.home() / "Documents"
        return str(docs if docs.exists() else Path.home())

    def recent_files(self):
        v = self.settings.value("recent", [])
        if isinstance(v, str):
            v = [v]
        return [p for p in (v or []) if p]

    def _add_recent(self, path):
        rec = [p for p in self.recent_files() if os.path.normcase(p) != os.path.normcase(path)]
        rec.insert(0, path)
        self.settings.setValue("recent", rec[:10])

    def _fill_recent(self):
        self.recent_menu.clear()
        rec = [p for p in self.recent_files() if os.path.isfile(p)]
        if not rec:
            a = self.recent_menu.addAction("(no recent projects)")
            a.setEnabled(False)
        for p in rec:
            self.recent_menu.addAction(os.path.basename(p)).triggered.connect(
                lambda _=False, path=p: self.file_open(path))

    # ===================================================== autosave
    def autosave_path(self) -> Path:
        d = data_dir() / "autosave"
        d.mkdir(parents=True, exist_ok=True)
        return d / "autosave.prism98"

    def autosave(self):
        if not self.doc.dirty:
            return
        try:
            extra = self._extra()
            extra["original_path"] = self.doc.path
            project_io.save_project(self.doc.scene, str(self.autosave_path()), extra)
            self.msg_label.setText("Autosaved.")
        except Exception:
            traceback.print_exc()

    def recover_autosave(self):
        p = self.autosave_path()
        if not p.exists():
            QMessageBox.information(self, "Recover", "There is no autosave backup available.")
            return
        if not self.confirm_discard():
            return
        if self.load_path(str(p), label="Recovered Autosave"):
            self.doc.dirty = True
            self.doc.fileChanged.emit()
            self.flash("Recovered your unsaved work. Use File > Save As to keep it.", 8000)

    # ===================================================== welcome
    def show_welcome_startup(self):
        if self._had_crash:
            self.show_welcome(force=True)
        elif self.settings.value("show_welcome", True, type=bool):
            self.show_welcome()
        else:
            self.file_new_landscape(ask=False)

    def show_welcome(self, force=False):
        dlg = WelcomeDialog(self, self.recent_files(), self.autosave_path().exists() and (self._had_crash or force),
                            self.settings.value("show_welcome", True, type=bool))
        dlg.exec()
        self.settings.setValue("show_welcome", dlg.show_chk.isChecked())
        kind, arg = dlg.choice
        if kind == "landscape":
            self.file_new_landscape()
        elif kind == "new":
            self.file_new()
        elif kind == "open":
            self.file_open(arg)
        elif kind == "recover":
            self.recover_autosave()
        self._had_crash = False

    # ===================================================== render
    def _ensure_render_window(self):
        if self.render_window is None:
            self.render_window = RenderWindow(self)
        return self.render_window

    def render_image(self):
        sc = self.doc.scene
        if sc.active_camera not in sc.objects:
            r = QMessageBox.question(self, "No camera",
                                     "Renders are taken through a camera, and this scene doesn't have one yet.\n\n"
                                     "Add a camera at your current view and render?",
                                     QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Yes)
            if r != QMessageBox.Yes:
                return
            self.add_camera_from_view()
        w = self._ensure_render_window()
        w.show()
        w.raise_()
        w.load_settings()
        w.start()

    def render_settings(self):
        w = self._ensure_render_window()
        w.show()
        w.raise_()

    def show_last_render(self):
        w = self._ensure_render_window()
        w.show()
        w.raise_()
        if self.last_render is not None and w.image is None:
            w.set_image(self.last_render)

    # ===================================================== help
    def quick_start(self):
        self._show_dock(self.bottom_dock)
        self.bottom.show_default_help()
        QMessageBox.information(self, "Quick Start", (
            "Welcome to Prism98!\n\n"
            "1. CREATE: click Cube, Sphere or Terrain in the palette on the left.\n"
            "2. NAVIGATE: middle-drag (or Alt+left-drag) to orbit, Shift+middle-drag to pan, wheel to zoom. "
            "The round buttons at the top-right of the viewport do the same.\n"
            "3. SELECT: click objects. The Properties tab on the right shows their settings.\n"
            "4. TRANSFORM: choose Move (G), Rotate (R) or Scale (S) and drag the coloured handles.\n"
            "5. MODEL: press Tab for Edit Mode, pick Face (3), click a face and press E to extrude.\n"
            "6. MATERIALS: open the Materials tab, choose a preset and click 'Apply to Selected'.\n"
            "7. SKY: try a preset in the Sky & Atmosphere tab (Golden Sunset looks great).\n"
            "8. CAMERA: orbit to a nice view and use Render > Add Camera (or Ctrl+Alt+Numpad 0).\n"
            "9. RENDER: press F12, then 'Save Image…'.\n\n"
            "Every action can be undone with Ctrl+Z. Press F3 to search for any command."))

    def show_shortcuts(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Keyboard Shortcuts")
        dlg.resize(640, 640)
        lay = QVBoxLayout(dlg)
        flt = QLineEdit()
        flt.setPlaceholderText("Filter…")
        lay.addWidget(flt)
        rows = sorted([c for c in self.cmds.commands.values()], key=lambda c: (c.category, c.label))
        table = QTableWidget(len(rows), 3)
        table.setHorizontalHeaderLabels(["Command", "Shortcut", "Menu"])
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        table.verticalHeader().hide()
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        for i, c in enumerate(rows):
            it = QTableWidgetItem(c.action.icon(), c.label)
            it.setToolTip(c.tip)
            table.setItem(i, 0, it)
            table.setItem(i, 1, QTableWidgetItem(c.shortcut_text() or "-"))
            table.setItem(i, 2, QTableWidgetItem(c.category))
        table.resizeColumnsToContents()
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)

        def filt(t):
            t = t.lower()
            for i, c in enumerate(rows):
                table.setRowHidden(i, bool(t) and t not in (c.label + c.category + c.shortcut_text()).lower())
        flt.textChanged.connect(filt)
        lay.addWidget(table)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        dlg.exec()

    def about(self):
        QMessageBox.about(self, "About Prism98",
                          f"<h2>Prism98 {__version__}</h2><p>A 3D modelling and landscape studio inspired by the "
                          "classic look and creative spirit of 90s landscape software.</p>"
                          "<p>Built with Python, PySide6 (Qt), OpenGL, NumPy and trimesh/manifold3d.</p>")

    # ===================================================== layout
    def _restore_layout(self):
        geo = self.settings.value("geometry")
        st = self.settings.value("state")
        if isinstance(geo, QByteArray):
            self.restoreGeometry(geo)
        if isinstance(st, QByteArray):
            self.restoreState(st, 1)
        ast = self.settings.value("state_animation")
        if isinstance(ast, QByteArray):
            self._ws_states["animation"] = ast
        # the app always starts in the Modeling workspace
        self.timeline_dock.hide()
        self.anim_dock.hide()
        self.anim_toolbar.hide()

    def reset_layout(self):
        if self.workspace == "animation":
            self._default_anim_layout()
            self.anim_toolbar.show()
            return
        self.restoreState(self._default_state, 1)
        for dk in (self.palette_dock, self.scene_dock, self.props_dock, self.mat_dock, self.sky_dock,
                   self.terrain_dock, self.bottom_dock):
            dk.show()
            dk.setFloating(False)
        self.props_dock.raise_()

    def closeEvent(self, e):
        if self.render_window is not None and self.render_window.job is not None:
            self.render_window.cancel()
        if not self.confirm_discard():
            e.ignore()
            return
        self.anim.pause()
        self._ws_states[self.workspace] = self.saveState(1)
        self.settings.setValue("geometry", self.saveGeometry())
        if isinstance(self._ws_states.get("modeling"), QByteArray):
            self.settings.setValue("state", self._ws_states["modeling"])
        if isinstance(self._ws_states.get("animation"), QByteArray):
            self.settings.setValue("state_animation", self._ws_states["animation"])
        try:
            if self._lock.exists():
                self._lock.unlink()
            if self.autosave_path().exists():
                self.autosave_path().unlink()
        except OSError:
            pass
        e.accept()
