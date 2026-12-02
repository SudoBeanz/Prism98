"""Interactive 3D viewport (QOpenGLWidget)."""
from __future__ import annotations

import math
import time
import traceback

import numpy as np
from PySide6.QtCore import Qt, Signal, QPoint, QPointF, QRect, QRectF, QTimer, QEvent
from PySide6.QtGui import QPainter, QColor, QPen, QFont, QBrush, QCursor
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import QToolTip

from ..core import mathutil as mu
from ..modeling import editops
from ..render.gl_utils import GL, ShaderError
from ..render.renderer import GLRenderer, ViewSetup, RenderFlags
from .gizmo import Gizmo
from .icons import pixmap
from .view_camera import ViewCamera

SEL_COLOR = (1.0, 0.62, 0.15, 1.0)
ACTIVE_COLOR = (1.0, 0.85, 0.45, 1.0)
SHADING_TITLES = {"wire": "Wireframe", "solid": "Solid", "material": "Material Preview", "rendered": "Rendered"}


def camera_view_matrix(world: np.ndarray) -> np.ndarray:
    r = world[:3, :3].copy()
    n = np.linalg.norm(r, axis=0)
    n[n < 1e-9] = 1
    r = r / n
    v = np.eye(4)
    v[:3, :3] = r.T
    v[:3, 3] = -r.T @ world[:3, 3]
    return v


class Viewport(QOpenGLWidget):
    contextRequested = Signal(QPoint, object)
    glFailed = Signal(str)
    viewChanged = Signal()
    flySpeedChanged = Signal(float)

    NAV_BUTTONS = [("orbit", "rotate", "Orbit: drag to rotate the view (or Middle-mouse / Alt+Left drag)"),
                   ("pan", "move", "Pan: drag to slide the view (or Shift+Middle-mouse)"),
                   ("zoom", "search", "Zoom: drag up/down to zoom (or mouse wheel)"),
                   ("frame", "frame_all", "Frame All: fit every object in view (Home)"),
                   ("persp", "perspective", "Toggle Perspective / Orthographic (Numpad 5)")]

    def __init__(self, doc, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.cam = ViewCamera()
        self.shading = "solid"
        self.wire_overlay = False
        self.show_grid = True
        self.show_axes = True
        self.show_overlays = True
        self.through_camera = False
        self.gizmo = Gizmo()
        self.gizmo_space = "global"
        self.renderer: GLRenderer | None = None
        self._drag = None
        self._press = None
        self._hover_handle = None
        self._hover_nav = None
        self._loop_hover = None
        self._box = None
        self._gl_error = None
        self._last_paint_error = None
        from ..app.snapping import SnapEngine
        self.snap_engine = SnapEngine()
        self.fly_speed = 8.0
        self.look_sensitivity = 0.22
        self._fly_keys = set()
        self._fly_mods = set()
        self._fly_last = 0.0
        self._fly_timer = QTimer(self)
        self._fly_timer.setInterval(15)
        self._fly_timer.timeout.connect(self._fly_tick)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(240, 180)
        for sig in (doc.sceneChanged, doc.selectionChanged, doc.modeChanged, doc.toolChanged):
            sig.connect(self.update)

    # ------------------------------------------------------------- GL setup
    def initializeGL(self):
        try:
            self.renderer = GLRenderer()
            GL.glEnable(GL.GL_PROGRAM_POINT_SIZE)
        except ShaderError as e:
            self._gl_error = str(e)
            QTimer.singleShot(0, lambda: self.glFailed.emit(self._gl_error))
        except Exception as e:
            self._gl_error = f"OpenGL 3.3 initialisation failed: {e}"
            QTimer.singleShot(0, lambda: self.glFailed.emit(self._gl_error))

    def resizeGL(self, w, h):
        pass

    # ---------------------------------------------------------- camera math
    def view_camera_object(self):
        if not self.through_camera:
            return None
        sc = self.doc.scene
        o = sc.objects.get(sc.active_camera) if sc.active_camera else None
        return o if (o is not None and o.kind == "camera") else None

    def _camera_vfov(self, cam_obj, aspect):
        cd = cam_obj.camera
        ra = cd.res_x / max(cd.res_y, 1)
        vf = cd.vfov(ra)
        if aspect < ra:
            vf = math.degrees(2 * math.atan(math.tan(math.radians(vf) / 2) * ra / aspect))
        return vf

    def setup_for(self, w, h) -> ViewSetup:
        aspect = w / max(h, 1)
        cam_obj = self.view_camera_object()
        if cam_obj is not None:
            world = self.doc.scene.world_matrix(cam_obj.id)
            view = camera_view_matrix(world)
            proj = mu.perspective(self._camera_vfov(cam_obj, aspect), aspect, cam_obj.camera.near, cam_obj.camera.far)
            eye = world[:3, 3].copy()
        else:
            view = self.cam.view_matrix()
            proj = self.cam.proj_matrix(aspect)
            eye = self.cam.eye()
            if self.cam.ortho:
                eye = self.cam.target + self.cam.direction() * max(self.cam.distance, 1000.0)
        return ViewSetup(view, proj, eye, w, h)

    def logical_setup(self):
        return self.setup_for(max(self.width(), 1), max(self.height(), 1))

    def project(self, pts, setup=None):
        setup = setup or self.logical_setup()
        pts = np.asarray(pts, dtype=float).reshape(-1, 3)
        m = setup.proj @ setup.view
        h = np.concatenate([pts, np.ones((len(pts), 1))], axis=1) @ m.T
        ok = h[:, 3] > 1e-6
        w = np.where(ok, h[:, 3], 1.0)
        ndc = h[:, :3] / w[:, None]
        sx = (ndc[:, 0] * 0.5 + 0.5) * setup.width
        sy = (1 - (ndc[:, 1] * 0.5 + 0.5)) * setup.height
        return np.stack([sx, sy], axis=1), ok & (np.abs(ndc[:, 2]) <= 1.0001)

    def ray(self, mx, my, setup=None):
        setup = setup or self.logical_setup()
        x = 2 * mx / setup.width - 1
        y = 1 - 2 * my / setup.height
        inv = np.linalg.inv(setup.proj @ setup.view)
        p0 = inv @ np.array([x, y, -1, 1.0])
        p1 = inv @ np.array([x, y, 1, 1.0])
        p0 = p0[:3] / p0[3]
        p1 = p1[:3] / p1[3]
        return p0, mu.normalize(p1 - p0)

    def view_forward(self, setup=None):
        setup = setup or self.logical_setup()
        return -setup.view[2, :3]

    def _camera_gizmo_proxy(self):
        """Gizmo sizing needs eye/forward/fov; when looking through a camera build a proxy."""
        cam_obj = self.view_camera_object()
        if cam_obj is None:
            return self.cam
        w = self.doc.scene.world_matrix(cam_obj.id)
        proxy = ViewCamera()
        fwd = mu.normalize(-w[:3, 2])
        proxy.set_from_pose(w[:3, 3], fwd, 10.0)
        proxy.fov = self._camera_vfov(cam_obj, self.width() / max(self.height(), 1))
        return proxy

    def leave_camera_view(self):
        cam_obj = self.view_camera_object()
        if cam_obj is not None:
            w = self.doc.scene.world_matrix(cam_obj.id)
            self.cam.set_from_pose(w[:3, 3], -w[:3, 2], cam_obj.camera.focus_distance)
            self.through_camera = False
            self.viewChanged.emit()

    # ----------------------------------------------------------- render flags
    def flags(self) -> RenderFlags:
        mode = self.shading
        hidden = set()
        f = RenderFlags(mode=mode, hidden=hidden)
        env = self.doc.scene.environment
        if mode == "rendered":
            f.shadows = True
            f.reflections = True
            f.fog = True
            f.shadow_res = 2048
        elif mode == "material":
            f.reflections = True
            f.ocean_reflection = False
        f.polygon_offset = self.wire_overlay or self.doc.mode == "edit"
        cam_obj = self.view_camera_object()
        if cam_obj is not None:
            hidden.add(cam_obj.id)
        return f

    # ------------------------------------------------------------- painting
    def paintGL(self):
        if self.renderer is None:
            p = QPainter(self)
            p.fillRect(self.rect(), QColor("#202226"))
            p.setPen(QColor("#e06c5a"))
            p.drawText(self.rect().adjusted(20, 20, -20, -20), Qt.TextWordWrap,
                       "The 3D viewport could not start OpenGL 3.3.\n\n" + (self._gl_error or "")[:600])
            p.end()
            return
        try:
            self._paint_gl()
        except Exception:
            err = traceback.format_exc()
            if err != self._last_paint_error:
                self._last_paint_error = err
                print(err)
        self._reset_gl_state()
        p = QPainter(self)
        try:
            self._paint_overlay(p)
        finally:
            p.end()

    def _reset_gl_state(self):
        """Leave OpenGL the way Qt's QPainter engine expects it."""
        try:
            GL.glBindVertexArray(0)
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)
            GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, 0)
            GL.glUseProgram(0)
            for unit in range(8):
                GL.glActiveTexture(GL.GL_TEXTURE0 + unit)
                GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
            GL.glActiveTexture(GL.GL_TEXTURE0)
            GL.glDisable(GL.GL_DEPTH_TEST)
            GL.glDepthMask(GL.GL_TRUE)
            GL.glDepthFunc(GL.GL_LESS)
            GL.glDisable(GL.GL_BLEND)
            GL.glBlendFunc(GL.GL_ONE, GL.GL_ZERO)
            GL.glDisable(GL.GL_CULL_FACE)
            GL.glDisable(GL.GL_POLYGON_OFFSET_FILL)
            GL.glDisable(GL.GL_CLIP_DISTANCE0)
            GL.glDisable(GL.GL_SCISSOR_TEST)
            GL.glDisable(GL.GL_STENCIL_TEST)
            GL.glColorMask(True, True, True, True)
            GL.glClearStencil(0)
            GL.glClear(GL.GL_STENCIL_BUFFER_BIT)
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.defaultFramebufferObject())
            dpr = self.devicePixelRatioF()
            GL.glViewport(0, 0, int(self.width() * dpr), int(self.height() * dpr))
        except Exception:
            pass

    def _paint_gl(self):
        dpr = self.devicePixelRatioF()
        pw, ph = max(int(self.width() * dpr), 1), max(int(self.height() * dpr), 1)
        setup = self.setup_for(pw, ph)
        flags = self.flags()
        r = self.renderer
        sc = self.doc.scene
        doc = self.doc
        r.begin_frame()
        target = self.defaultFramebufferObject()
        r.render_scene(sc, setup, flags, target)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, target)
        GL.glViewport(0, 0, pw, ph)
        vp = setup.proj @ setup.view

        GL.glEnable(GL.GL_BLEND)
        GL.glBlendFunc(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA)
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glDepthFunc(GL.GL_LEQUAL)
        GL.glDepthMask(GL.GL_FALSE)

        # grid
        if self.show_grid and self.show_overlays:
            self._draw_grid(vp, setup)

        # wireframes
        if self.shading == "wire" or self.wire_overlay:
            col = (0.78, 0.8, 0.84, 0.9) if self.shading == "wire" else (0.02, 0.02, 0.03, 0.45)
            for o in r.visible_mesh_objects(sc, flags):
                if doc.mode == "edit" and o.id == doc.edit_id:
                    continue
                g = r.gpu_mesh(o)
                c = col
                if self.shading == "wire" and o.id in doc.selection:
                    c = ACTIVE_COLOR if o.id == doc.selection[-1] else SEL_COLOR
                r.draw_edges(vp @ sc.world_matrix(o.id), g, c)

        # edit mode overlay
        if doc.mode == "edit" and doc.edit_obj is not None:
            self._draw_edit_overlay(vp)

        # lights / cameras / groups
        if self.show_overlays:
            self._draw_icons(vp, setup)

        # loop cut preview
        if doc.mode == "edit" and doc.tool == "loopcut" and self._loop_hover is not None:
            o = doc.edit_obj
            if o is not None:
                segs = editops.loop_preview_segments(o.mesh, self._loop_hover)
                if len(segs):
                    w = mu.transform_points(sc.world_matrix(o.id), segs)
                    GL.glDisable(GL.GL_DEPTH_TEST)
                    r.draw_lines(vp, w, (1.0, 0.9, 0.2, 1.0))
                    GL.glEnable(GL.GL_DEPTH_TEST)

        GL.glDepthMask(GL.GL_TRUE)

        # selection outline (object mode)
        if doc.mode == "object" and doc.selection and self.shading != "wire":
            objs = []
            for i, oid in enumerate(doc.selection):
                o = sc.objects.get(oid)
                if o is None or not o.is_renderable_mesh or not sc.is_visible(oid) or oid in flags.hidden:
                    continue
                objs.append((o, 1.0 if oid == doc.selection[-1] else 0.5))
            if objs:
                mask = r.fbo("mask", pw, ph, (("r8",),), depth=False)
                mask.bind()
                GL.glClearColor(0, 0, 0, 0)
                GL.glClear(GL.GL_COLOR_BUFFER_BIT)
                GL.glDisable(GL.GL_DEPTH_TEST)
                GL.glDisable(GL.GL_BLEND)
                r.draw_mask(sc, setup, objs)
                GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, target)
                GL.glViewport(0, 0, pw, ph)
                r.fullscreen_outline(mask.colors[0], SEL_COLOR, ACTIVE_COLOR)

        # gizmo
        if self._gizmo_visible():
            self._update_gizmo()
            cam = self._camera_gizmo_proxy()
            active = self._drag["handle"] if self._drag and self._drag.get("kind") == "gizmo" else None
            tris, tcols, lines, lcols = self.gizmo.geometry(cam, self.height(), self._hover_handle, active)
            GL.glClear(GL.GL_DEPTH_BUFFER_BIT)
            GL.glEnable(GL.GL_DEPTH_TEST)
            GL.glEnable(GL.GL_BLEND)
            if len(tris):
                r.draw_lines(vp, tris, tcols, mode=GL.GL_TRIANGLES)
            if len(lines):
                r.draw_lines(vp, lines, lcols)
            GL.glDisable(GL.GL_BLEND)
        r.end_frame()

    def _draw_grid(self, vp, setup):
        sc = self.doc.scene
        g = max(sc.grid_size, 1e-4)
        n = int(max(4, min(sc.grid_extent, 400)))
        plane = "xz"
        cam_obj = self.view_camera_object()
        if self.cam.ortho and cam_obj is None:
            d = self.cam.direction()
            if abs(d[2]) > 0.999:
                plane = "xy"
            elif abs(d[0]) > 0.999:
                plane = "zy"
        center = self.cam.target if cam_obj is None else np.zeros(3)
        # keep grid centred near the view target in steps of 10 cells
        step = g * 10
        cx = round(center[0] / step) * step if plane != "zy" else 0.0
        cz = round(center[2] / step) * step if plane != "xy" else 0.0
        cy = round(center[1] / step) * step if plane != "xz" else 0.0
        ext = n * g
        pos, col = [], []
        minor = (0.55, 0.58, 0.63, 0.28)
        major = (0.62, 0.65, 0.7, 0.55)
        for i in range(-n, n + 1):
            for direction in (0, 1):
                t = i * g
                if plane == "xz":
                    if direction == 0:
                        a, b = (cx + t, 0, cz - ext), (cx + t, 0, cz + ext)
                        world_coord = cx + t
                        axis_col = (0.25, 0.45, 0.95, 0.9)
                    else:
                        a, b = (cx - ext, 0, cz + t), (cx + ext, 0, cz + t)
                        world_coord = cz + t
                        axis_col = (0.92, 0.3, 0.28, 0.9)
                elif plane == "xy":
                    if direction == 0:
                        a, b = (cx + t, cy - ext, 0), (cx + t, cy + ext, 0)
                        world_coord = cx + t
                        axis_col = (0.4, 0.8, 0.3, 0.9)
                    else:
                        a, b = (cx - ext, cy + t, 0), (cx + ext, cy + t, 0)
                        world_coord = cy + t
                        axis_col = (0.92, 0.3, 0.28, 0.9)
                else:
                    if direction == 0:
                        a, b = (0, cy - ext, cz + t), (0, cy + ext, cz + t)
                        world_coord = cz + t
                        axis_col = (0.4, 0.8, 0.3, 0.9)
                    else:
                        a, b = (0, cy + t, cz - ext), (0, cy + t, cz + ext)
                        world_coord = cy + t
                        axis_col = (0.25, 0.45, 0.95, 0.9)
                if abs(world_coord) < g * 1e-3:
                    c = axis_col
                elif abs(round(world_coord / g)) % 10 == 0:
                    c = major
                else:
                    c = minor
                pos += [a, b]
                col += [c, c]
        fade = ext * 0.98 if plane == "xz" else 0.0
        self.renderer.draw_lines(vp, pos, col, fade_center=(cx, 0, cz), fade_dist=fade)

    def _draw_edit_overlay(self, vp):
        doc = self.doc
        o = doc.edit_obj
        mesh = o.mesh
        r = self.renderer
        w = self.doc.scene.world_matrix(o.id)
        vw = mu.transform_points(w, mesh.vertices)
        sel = doc.elem_sel
        mode = doc.elem_mode
        if mode == "face" and sel:
            corners, tri_face = mesh.triangle_corners()
            mask = np.isin(tri_face, np.fromiter(sel, dtype=np.int64))
            tri = vw[mesh.loops[corners[mask]]].reshape(-1, 3)
            r.draw_lines(vp, tri, (1.0, 0.6, 0.15, 0.38), mode=GL.GL_TRIANGLES)
        edges, _ = mesh.edges()
        epos = vw[edges].reshape(-1, 3)
        base = (0.85, 0.87, 0.9, 0.9) if self.shading == "wire" else (0.05, 0.05, 0.06, 0.85)
        r.draw_lines(vp, epos, base)
        sel_edges = None
        if sel:
            if mode == "edge":
                sel_edges = np.array([e for e in sel if e < len(edges)], dtype=np.int64)
            else:
                verts = editops.selected_vertices(mesh, mode, sel)
                vm = np.zeros(mesh.n_verts, bool)
                vm[verts] = True
                if mode == "face":
                    es = editops.selection_from_vertices(mesh, verts, "edge")
                    # only edges that belong to selected faces
                    _, ce = mesh.edges()
                    fm = np.zeros(mesh.n_faces, bool)
                    fm[list(sel)] = True
                    fe = set(np.unique(ce[fm[mesh.corner_face]]).tolist())
                    sel_edges = np.array(sorted(es & fe), dtype=np.int64)
                else:
                    sel_edges = np.nonzero(vm[edges[:, 0]] & vm[edges[:, 1]])[0]
        if sel_edges is not None and len(sel_edges):
            GL.glDepthFunc(GL.GL_LEQUAL)
            r.draw_lines(vp, vw[edges[sel_edges]].reshape(-1, 3), SEL_COLOR)
        if mode == "vertex":
            r.draw_lines(vp, vw, (0.05, 0.05, 0.06, 1.0), mode=GL.GL_POINTS, point_size=6, round_points=True)
            if sel:
                idx = np.array([i for i in sel if i < len(vw)], dtype=np.int64)
                r.draw_lines(vp, vw[idx], SEL_COLOR, mode=GL.GL_POINTS, point_size=8, round_points=True)
        elif mode == "face":
            fc = mu.transform_points(w, mesh.face_centers())
            r.draw_lines(vp, fc, (0.1, 0.1, 0.12, 0.7), mode=GL.GL_POINTS, point_size=4, round_points=True)

    def _icon_scale(self, pos, setup):
        if self.cam.ortho and self.view_camera_object() is None:
            return self.cam.ortho_half_height() * 0.09
        d = float(np.linalg.norm(pos - setup.cam_pos))
        return max(d * 0.045, 0.05)

    def _draw_icons(self, vp, setup):
        sc = self.doc.scene
        pos, col = [], []
        hidden = self.flags().hidden
        for oid in sc.order:
            o = sc.objects[oid]
            if o.kind not in ("light", "camera", "group") or not sc.is_visible(oid) or oid in hidden:
                continue
            w = sc.world_matrix(oid)
            p0 = w[:3, 3]
            s = self._icon_scale(p0, setup)
            rot = w[:3, :3] / np.maximum(np.linalg.norm(w[:3, :3], axis=0), 1e-9)
            if oid in self.doc.selection:
                c = ACTIVE_COLOR if oid == self.doc.selection[-1] else SEL_COLOR
            elif o.kind == "light":
                c = (1.0, 0.92, 0.55, 1.0)
            elif o.kind == "camera":
                c = (0.8, 0.85, 0.92, 1.0) if oid != sc.active_camera else (0.55, 0.9, 1.0, 1.0)
            else:
                c = (0.95, 0.75, 0.4, 1.0)
            segs = []
            if o.kind == "group":
                for a in range(3):
                    e = np.zeros(3)
                    e[a] = s * 0.6
                    segs += [p0 - e, p0 + e]
            elif o.kind == "camera":
                cd = o.camera
                ar = cd.res_x / max(cd.res_y, 1)
                d = 1.6 * s
                hh = d * math.tan(math.radians(cd.vfov()) / 2)
                hw = hh * ar
                loc = [np.array([-hw, -hh, -d]), np.array([hw, -hh, -d]), np.array([hw, hh, -d]),
                       np.array([-hw, hh, -d])]
                wc = [p0 + rot @ q for q in loc]
                for q in wc:
                    segs += [p0, q]
                for i in range(4):
                    segs += [wc[i], wc[(i + 1) % 4]]
                t0 = p0 + rot @ np.array([-hw * 0.5, hh * 1.1, -d])
                t1 = p0 + rot @ np.array([hw * 0.5, hh * 1.1, -d])
                t2 = p0 + rot @ np.array([0, hh * 1.6, -d])
                segs += [t0, t1, t1, t2, t2, t0]
            else:
                L = o.light
                fwd = -rot[:, 2]
                circle = lambda ax1, ax2, rad: [
                    seg for k in range(16) for seg in (
                        p0 + (ax1 * math.cos(2 * math.pi * k / 16) + ax2 * math.sin(2 * math.pi * k / 16)) * rad,
                        p0 + (ax1 * math.cos(2 * math.pi * (k + 1) / 16) + ax2 * math.sin(2 * math.pi * (k + 1) / 16)) * rad)]
                vx = setup.view[0, :3]
                vy = setup.view[1, :3]
                if L.type == "point":
                    segs += circle(vx, vy, s * 0.35)
                    for k in range(8):
                        t = 2 * math.pi * k / 8
                        dvec = vx * math.cos(t) + vy * math.sin(t)
                        segs += [p0 + dvec * s * 0.5, p0 + dvec * s * 0.8]
                elif L.type == "sun":
                    segs += circle(vx, vy, s * 0.3)
                    for k in range(8):
                        t = 2 * math.pi * k / 8
                        dvec = vx * math.cos(t) + vy * math.sin(t)
                        segs += [p0 + dvec * s * 0.42, p0 + dvec * s * 0.62]
                    segs += [p0, p0 + fwd * s * 3.0]
                elif L.type == "spot":
                    ln = s * 2.2
                    rad = ln * math.tan(math.radians(L.spot_angle) / 2)
                    ax1, ax2 = rot[:, 0], rot[:, 1]
                    base = p0 + fwd * ln
                    for k in range(4):
                        t = math.pi / 2 * k
                        segs += [p0, base + (ax1 * math.cos(t) + ax2 * math.sin(t)) * rad]
                    for k in range(24):
                        t0 = 2 * math.pi * k / 24
                        t1 = 2 * math.pi * (k + 1) / 24
                        segs += [base + (ax1 * math.cos(t0) + ax2 * math.sin(t0)) * rad,
                                 base + (ax1 * math.cos(t1) + ax2 * math.sin(t1)) * rad]
                    segs += circle(vx, vy, s * 0.2)
                else:
                    hs = L.size / 2
                    ax1, ax2 = rot[:, 0], rot[:, 1]
                    cs = [p0 + (ax1 * x + ax2 * y) * hs for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
                    for i in range(4):
                        segs += [cs[i], cs[(i + 1) % 4]]
                    segs += [p0, p0 + fwd * s * 1.8]
            pos += segs
            col += [c] * len(segs)
        if pos:
            GL.glDisable(GL.GL_DEPTH_TEST)
            self.renderer.draw_lines(vp, np.array(pos), np.array(col))
            GL.glEnable(GL.GL_DEPTH_TEST)

    # --------------------------------------------------------------- overlay
    def _nav_rects(self):
        size = 30
        x = self.width() - size - 12
        y = 12
        out = []
        for i, (key, ic, tip) in enumerate(self.NAV_BUTTONS):
            out.append((key, ic, tip, QRect(x, y + i * (size + 6), size, size)))
        return out

    def _axis_center(self):
        return QPointF(52, self.height() - 52)

    def _axis_points(self):
        setup = self.logical_setup()
        v = setup.view
        c = self._axis_center()
        pts = []
        for i, (name, color) in enumerate((("X", "#e8574a"), ("Y", "#7bd34f"), ("Z", "#4f8ff0"))):
            for sign in (1, -1):
                d = v[:3, i] * sign
                pts.append((d[2], name if sign > 0 else "-" + name, color,
                            QPointF(c.x() + d[0] * 34, c.y() - d[1] * 34), sign))
        pts.sort(key=lambda t: t[0])
        return pts

    def _paint_overlay(self, p: QPainter):
        p.setRenderHint(QPainter.Antialiasing)
        doc = self.doc
        # camera frame
        cam_obj = self.view_camera_object()
        if cam_obj is not None:
            cd = cam_obj.camera
            ra = cd.res_x / max(cd.res_y, 1)
            W, H = self.width(), self.height()
            if W / H > ra:
                fw, fh = H * ra, H
            else:
                fw, fh = W, W / ra
            fx, fy = (W - fw) / 2, (H - fh) / 2
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 120))
            p.drawRect(QRectF(0, 0, W, fy))
            p.drawRect(QRectF(0, fy + fh, W, H - fy - fh))
            p.drawRect(QRectF(0, fy, fx, fh))
            p.drawRect(QRectF(fx + fw, fy, W - fx - fw, fh))
            p.setPen(QPen(QColor(120, 220, 255), 1.5, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(fx, fy, fw, fh))
        # header text
        f = QFont("Segoe UI", 9)
        f.setBold(True)
        p.setFont(f)
        if cam_obj is not None:
            title = f"Camera View: {cam_obj.name}  ({cam_obj.camera.res_x}×{cam_obj.camera.res_y})"
        else:
            title = f"{self.cam.view_name} {'Orthographic' if self.cam.ortho else 'Perspective'}"
        title += f"   ·   {SHADING_TITLES[self.shading]}"
        anim = getattr(self, "anim", None)
        if anim is not None and anim.enabled:
            a = anim.active()
            title += f"   ·   ANIMATION  Frame {anim.frame:g}" + (f" / {a.end:g}  ({a.name})" if a else "")
            if anim.playing:
                title += "  ▶"
            if anim.autokey:
                p.setPen(QPen(QColor(230, 60, 45, 230), 4))
                p.setBrush(Qt.NoBrush)
                p.drawRect(QRectF(2, 2, self.width() - 4, self.height() - 4))
                title += "   ·   ● AUTO-KEY"
        if doc.mode == "edit":
            o = doc.edit_obj
            title += f"   ·   EDIT MODE: {o.name if o else ''}  [{doc.elem_mode.title()} select, {len(doc.elem_sel)} selected]"
        self._shadow_text(p, 12, 20, title, QColor("#e6ebf0"))
        # hint line
        p.setFont(QFont("Segoe UI", 8))
        hint = self._hint_text()
        fm = p.fontMetrics()
        hx = max(110, (self.width() - fm.horizontalAdvance(hint)) // 2)
        self._shadow_text(p, hx, self.height() - 10, hint, QColor("#aab2bb"))
        # axis indicator
        if self.show_axes:
            c = self._axis_center()
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(20, 22, 25, 110))
            p.drawEllipse(c, 46, 46)
            f2 = QFont("Segoe UI", 8)
            f2.setBold(True)
            p.setFont(f2)
            for depth, name, color, pt, sign in self._axis_points():
                col = QColor(color)
                if sign < 0:
                    col.setAlpha(110)
                    p.setPen(Qt.NoPen)
                    p.setBrush(col)
                    p.drawEllipse(pt, 6, 6)
                else:
                    p.setPen(QPen(col, 2.5))
                    p.drawLine(c, pt)
                    p.setPen(Qt.NoPen)
                    p.setBrush(col)
                    p.drawEllipse(pt, 9, 9)
                    p.setPen(QColor("#111"))
                    p.drawText(QRectF(pt.x() - 9, pt.y() - 9, 18, 18), Qt.AlignCenter, name)
        # navigation buttons
        for key, ic, tip, rect in self._nav_rects():
            hover = key == self._hover_nav or (self._drag and self._drag.get("nav") == key)
            p.setPen(QPen(QColor("#45c4bb") if hover else QColor(10, 10, 12, 160), 1.5))
            p.setBrush(QColor(60, 64, 72, 210) if hover else QColor(35, 38, 43, 170))
            p.drawEllipse(rect)
            p.drawPixmap(rect.adjusted(6, 6, -6, -6), pixmap(ic, 18))
        # box select
        if self._box is not None:
            p.setPen(QPen(QColor(255, 255, 255, 200), 1, Qt.DashLine))
            p.setBrush(QColor(69, 196, 187, 40))
            p.drawRect(self._box.normalized())
        # snapping feedback
        if self._drag and self._drag.get("kind") == "gizmo":
            self._draw_snap_feedback(p)
        # snap state badge
        if self.doc.snap.enabled and self.show_overlays:
            f3 = QFont("Segoe UI", 8)
            f3.setBold(True)
            p.setFont(f3)
            txt = "SNAP ON"
            w = p.fontMetrics().horizontalAdvance(txt) + 16
            r = QRectF(self.width() - w - 54, 12, w, 20)
            p.setPen(QPen(QColor(10, 10, 12, 200), 1))
            p.setBrush(QColor(240, 165, 64, 220))
            p.drawRoundedRect(r, 9, 9)
            p.setPen(QColor("#1a1206"))
            p.drawText(r, Qt.AlignCenter, txt)
        # fly navigation HUD
        if self.is_flying():
            f4 = QFont("Segoe UI", 9)
            f4.setBold(True)
            p.setFont(f4)
            txt = (f"FLY  ·  speed {self.fly_speed:.1f} units/s   ·   W A S D move · Q E down/up · "
                   f"Shift faster · Ctrl slower · wheel = speed")
            w = p.fontMetrics().horizontalAdvance(txt) + 24
            r = QRectF((self.width() - w) / 2, 34, w, 24)
            p.setPen(QPen(QColor(69, 196, 187), 1.5))
            p.setBrush(QColor(20, 22, 26, 200))
            p.drawRoundedRect(r, 6, 6)
            p.setPen(QColor("#e8f6f4"))
            p.drawText(r, Qt.AlignCenter, txt)

    SNAP_COLORS = {"vertex": QColor("#ff9f1c"), "center": QColor("#ff4fd8"), "edge": QColor("#ffe14d"),
                   "face": QColor("#3ee0ff"), "surface": QColor("#7cff6b"), "grid": QColor("#c9d1db")}

    def _draw_snap_feedback(self, p: QPainter):
        res = self._drag.get("snap")
        if res is None:
            return
        setup = self.logical_setup()

        def scr(pt):
            s2, ok = self.project(np.array([pt]), setup)
            return QPointF(s2[0][0], s2[0][1]) if ok[0] else None

        def outlined_line(a, b, color, width):
            p.setPen(QPen(QColor(0, 0, 0, 200), width + 3, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(a, b)
            p.setPen(QPen(color, width, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(a, b)

        def marker(kind, pt, color, strong=True):
            p.setBrush(Qt.NoBrush)
            if kind == "center":
                p.setPen(QPen(QColor(0, 0, 0, 220), 4))
                p.drawEllipse(pt, 9, 9)
                p.setPen(QPen(color, 2))
                p.drawEllipse(pt, 9, 9)
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    outlined_line(QPointF(pt.x() + dx * 4, pt.y() + dy * 4),
                                  QPointF(pt.x() + dx * 14, pt.y() + dy * 14), color, 2)
            elif kind == "surface":
                p.setPen(QPen(QColor(0, 0, 0, 220), 4))
                p.drawEllipse(pt, 11, 11)
                p.setPen(QPen(color, 2))
                p.drawEllipse(pt, 11, 11)
                p.setPen(Qt.NoPen)
                p.setBrush(color)
                p.drawEllipse(pt, 3.5, 3.5)
            elif kind == "grid":
                poly = [QPointF(pt.x(), pt.y() - 7), QPointF(pt.x() + 7, pt.y()), QPointF(pt.x(), pt.y() + 7),
                        QPointF(pt.x() - 7, pt.y())]
                p.setPen(QPen(QColor(0, 0, 0, 220), 1.5))
                p.setBrush(color)
                from PySide6.QtGui import QPolygonF
                p.drawPolygon(QPolygonF(poly))
            else:
                p.setPen(QPen(QColor(0, 0, 0, 230), 2))
                p.setBrush(color if strong else QColor(color.red(), color.green(), color.blue(), 90))
                p.drawEllipse(pt, 6.5, 6.5)
                p.setPen(QPen(QColor(255, 255, 255, 230), 1.2))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(pt, 9.5, 9.5)

        def label(pt, text, color):
            f = QFont("Segoe UI", 8)
            f.setBold(True)
            p.setFont(f)
            w = p.fontMetrics().horizontalAdvance(text) + 14
            r = QRectF(pt.x() + 14, pt.y() - 26, w, 18)
            p.setPen(QPen(QColor(0, 0, 0, 220), 1))
            p.setBrush(QColor(20, 22, 26, 215))
            p.drawRoundedRect(r, 5, 5)
            p.setPen(color)
            p.drawText(r, Qt.AlignCenter, text)

        def feature(feat, color, alpha=255):
            c = QColor(color)
            c.setAlpha(alpha)
            if "segment" in feat:
                a, b = scr(feat["segment"][0]), scr(feat["segment"][1])
                if a and b:
                    outlined_line(a, b, c, 4)
            if "polygon" in feat:
                pts = [scr(q) for q in feat["polygon"]]
                if all(pts) and len(pts) >= 3:
                    from PySide6.QtGui import QPolygonF
                    poly = QPolygonF(pts)
                    fill = QColor(c)
                    fill.setAlpha(45 if alpha == 255 else 20)
                    p.setBrush(fill)
                    p.setPen(QPen(QColor(0, 0, 0, 200), 5))
                    p.drawPolygon(poly)
                    p.setPen(QPen(c, 2.5))
                    p.drawPolygon(poly)
            if "normal" in feat and "point" in feat:
                a = scr(feat["point"])
                b = scr(np.asarray(feat["point"]) + np.asarray(feat["normal"]) * self._world_per_pixel() * 40)
                if a and b:
                    outlined_line(a, b, c, 2)

        p.setRenderHint(QPainter.Antialiasing)
        if res.kind:
            color = self.SNAP_COLORS.get(res.kind, QColor("white"))
            feature(res.feature, color)
            tgt = scr(res.target) if res.target is not None else None
            src_before = res.feature.get("from")
            if tgt is not None:
                if src_before is not None:
                    a = scr(src_before)
                    if a is not None and (a - tgt).manhattanLength() > 2:
                        p.setPen(QPen(color, 1.5, Qt.DashLine))
                        p.drawLine(a, tgt)
                marker(res.kind, tgt, color)
                label(tgt, "✔ " + (res.label or res.kind.title()), color)
        elif res.approach:
            ap = res.approach
            color = self.SNAP_COLORS.get(ap["kind"], QColor("white"))
            feature(ap.get("feature", {}), color, alpha=120)
            a, b = scr(ap["src"]), scr(ap["tgt"])
            if a is not None and b is not None:
                faint = QColor(color)
                faint.setAlpha(170)
                p.setPen(QPen(faint, 1.5, Qt.DashLine))
                p.drawLine(a, b)
                marker(ap["kind"], b, color, strong=False)
                label(b, ap["kind"].title() + "…", faint)

    def _shadow_text(self, p, x, y, s, color):
        if not s:
            return
        p.setPen(QColor(0, 0, 0, 170))
        p.drawText(x + 1, y + 1, s)
        p.setPen(color)
        p.drawText(x, y, s)

    def _hint_text(self):
        doc = self.doc
        nav = ("Right-drag: look · Right-drag + WASD/QE: fly · Middle-drag: orbit · Shift+Middle: pan · "
               "Wheel: zoom · F: frame")
        if doc.mode == "edit":
            if doc.tool == "loopcut":
                return "Loop Cut: hover an edge to preview, click to cut · " + nav
            return "Click: select element · Shift+click: add · Drag empty space: box select · 1/2/3: vertex/edge/face · Tab: exit · " + nav
        t = {"select": "Click to select · Drag to box select",
             "move": "Drag the arrows to move (or drag an object directly) · Ctrl: snap",
             "rotate": "Drag a ring to rotate · Ctrl: 15° snap",
             "scale": "Drag a handle to scale (centre = uniform) · Ctrl: snap"}.get(doc.tool, "")
        return t + " · Right-click: options · " + nav

    # ----------------------------------------------------------------- gizmo
    def _gizmo_targets(self):
        doc = self.doc
        sc = doc.scene
        if doc.mode == "edit":
            return []
        ids = [i for i in doc.selection if i in sc.objects and not sc.is_locked(i)]
        s = set(ids)
        return [i for i in ids if not any(a.id in s for a in sc.ancestors(i))]

    def _gizmo_visible(self):
        doc = self.doc
        if doc.tool not in ("move", "rotate", "scale") or not self.show_overlays:
            return False
        if doc.mode == "edit":
            return doc.edit_obj is not None and len(doc.elem_sel) > 0
        return len(self._gizmo_targets()) > 0

    def _update_gizmo(self):
        doc = self.doc
        sc = doc.scene
        self.gizmo.mode = doc.tool
        if self._drag and self._drag.get("kind") == "gizmo":
            return
        if doc.mode == "edit":
            o = doc.edit_obj
            w = sc.world_matrix(o.id)
            verts = editops.selected_vertices(o.mesh, doc.elem_mode, doc.elem_sel)
            if len(verts) == 0:
                return
            self.gizmo.origin = mu.transform_points(w, o.mesh.vertices[verts]).mean(axis=0)
            rot_src = w
        else:
            ids = self._gizmo_targets()
            if not ids:
                return
            self.gizmo.origin = np.mean([sc.world_position(i) for i in ids], axis=0)
            rot_src = sc.world_matrix(ids[-1])
        if self.gizmo_space == "local" or doc.tool == "scale":
            r = rot_src[:3, :3]
            n = np.linalg.norm(r, axis=0)
            n[n < 1e-9] = 1
            r = r / n
            self.gizmo.axes = r.T.copy()
        else:
            self.gizmo.axes = np.eye(3)

    def _gizmo_hit(self, mx, my):
        if not self._gizmo_visible():
            return None
        self._update_gizmo()
        cam = self._camera_gizmo_proxy()
        return self.gizmo.hit(lambda pts: self.project(pts), cam, self.height(), mx, my)

    def _start_gizmo_drag(self, handle, mx, my):
        doc = self.doc
        sc = doc.scene
        self._update_gizmo()
        d = {"kind": "gizmo", "handle": handle, "mode": doc.tool, "m0": np.array([mx, my], float),
             "origin": self.gizmo.origin.copy(), "axes": self.gizmo.axes.copy()}
        if doc.mode == "edit":
            o = doc.edit_obj
            d["orig_mesh"] = o.mesh
            o.mesh = o.mesh.copy()
            d["verts"] = editops.selected_vertices(o.mesh, doc.elem_mode, doc.elem_sel)
            d["W"] = sc.world_matrix(o.id)
            d["Winv"] = np.linalg.inv(d["W"])
            d["vw0"] = mu.transform_points(d["W"], o.mesh.vertices[d["verts"]])
        else:
            ids = self._gizmo_targets()
            d["ids"] = ids
            d["W0"] = {i: sc.world_matrix(i) for i in ids}
            d["S0"] = {i: sc.objects[i].scale.copy() for i in ids}
            d["P0"] = {i: sc.objects[i].position.copy() for i in ids}
        o_r, d_r = self.ray(mx, my)
        fwd = self.view_forward()
        if doc.tool == "move":
            if handle in ("x", "y", "z"):
                a = d["axes"]["xyz".index(handle)]
                d["t0"] = mu.closest_line_params(o_r, d_r, d["origin"], a)[1]
            else:
                if handle == "c":
                    n = fwd
                else:
                    k = [c for c in "xyz" if c not in handle][0]
                    n = d["axes"]["xyz".index(k)]
                d["plane_n"] = n
                d["hit0"] = mu.ray_plane(o_r, d_r, d["origin"], n)
                if d["hit0"] is None:
                    d["plane_n"] = fwd
                    d["hit0"] = mu.ray_plane(o_r, d_r, d["origin"], fwd)
        elif doc.tool == "rotate":
            sc_o, _ = self.project(np.array([d["origin"]]))
            d["o2"] = sc_o[0]
            d["a0"] = math.atan2(my - sc_o[0][1], mx - sc_o[0][0])
            d["acc"] = 0.0
            d["prev"] = d["a0"]
        else:
            sc_o, _ = self.project(np.array([d["origin"]]))
            d["o2"] = sc_o[0]
        if doc.tool == "move":
            self._begin_snap(d)
        self._drag = d

    def _begin_snap(self, d):
        """Prepare the snap engine for this move (cached target data makes this cheap)."""
        doc = self.doc
        eng = self.snap_engine
        try:
            if doc.snap.enabled:
                if doc.mode == "edit":
                    eng.begin_edit(doc.scene, doc.edit_obj, d["verts"])
                else:
                    eng.begin(doc.scene, d["ids"])
            else:
                eng.targets = []
                eng.locked = None
                eng.mode = doc.mode
                eng.src = {"pts": np.array([d["origin"]]), "centers": np.array([d["origin"]]),
                           "center": d["origin"].copy(), "radius": 0.0, "face_normals": np.zeros((0, 3)),
                           "face_centers": np.zeros((0, 3)), "up": np.array([0.0, 1.0, 0.0])}
            eng.src["grid_origin"] = d["origin"].copy()
            d["snap_ok"] = True
        except Exception:
            traceback.print_exc()
            d["snap_ok"] = False

    def _world_per_pixel(self):
        cam = self._camera_gizmo_proxy()
        return self.gizmo.world_size(cam, self.height()) / max(self.gizmo.size_px, 1.0)

    def _apply_gizmo_drag(self, mx, my, modifiers):
        d = self._drag
        doc = self.doc
        sc = doc.scene
        s = doc.snap
        ctrl = bool(modifiers & Qt.ControlModifier)
        handle = d["handle"]
        o_r, d_r = self.ray(mx, my)
        origin = d["origin"]
        axes = d["axes"]
        M = None
        scale_vec = None
        if d["mode"] == "move":
            if handle in ("x", "y", "z"):
                i = "xyz".index(handle)
                a = axes[i]
                t1 = mu.closest_line_params(o_r, d_r, origin, a)[1]
                delta = a * (t1 - d["t0"])
            else:
                hit = mu.ray_plane(o_r, d_r, origin, d["plane_n"]) if d["hit0"] is not None else None
                delta = (hit - d["hit0"]) if hit is not None else np.zeros(3)
                if handle != "c":
                    k = "xyz".index([c for c in "xyz" if c not in handle][0])
                    delta = delta - axes[k] * np.dot(delta, axes[k])
            M = mu.translation(delta)
            d["snap"] = None
            force_grid = ctrl and not s.enabled          # Ctrl = temporary grid snap
            if d.get("snap_ok") and (s.enabled or force_grid):
                from ..app.snapping import result_matrix
                ray = (o_r, d_r) if handle == "c" else None
                res = self.snap_engine.solve_move(delta, s, self._world_per_pixel(), handle, axes, ray,
                                                  force_grid=force_grid)
                if doc.mode == "edit":
                    res.rotation = None
                delta = res.delta
                M = result_matrix(res)
                d["snap"] = res
            d["info"] = "Move  Δ  X %.3f   Y %.3f   Z %.3f" % tuple(delta)
            if d["snap"] is not None and d["snap"].kind:
                d["info"] += f"   ·   snapped: {d['snap'].label}"
        elif d["mode"] == "rotate":
            a_now = math.atan2(my - d["o2"][1], mx - d["o2"][0])
            da = a_now - d["prev"]
            da = (da + math.pi) % (2 * math.pi) - math.pi
            d["acc"] += da
            d["prev"] = a_now
            fwd = self.view_forward()
            if handle == "v":
                axis = -fwd
            else:
                axis = axes["xyz".index(handle)]
            ang = -d["acc"] if np.dot(axis, fwd) < 0 else d["acc"]
            deg = math.degrees(ang)
            if (s.enabled and s.rotation) or ctrl:
                deg = round(deg / max(s.rotation_increment, 0.01)) * max(s.rotation_increment, 0.01)
            R = np.eye(4)
            R[:3, :3] = mu.axis_angle3(axis, math.radians(deg))
            M = mu.translation(origin) @ R @ mu.translation(-origin)
            d["info"] = "Rotate  %.1f°" % deg
        else:
            m = np.array([mx, my], float)
            if handle == "c":
                f = 1 + ((m[0] - d["m0"][0]) - (m[1] - d["m0"][1])) / 150.0
                fv = np.array([f, f, f])
            else:
                i = "xyz".index(handle)
                cam = self._camera_gizmo_proxy()
                gsize = self.gizmo.world_size(cam, self.height())
                pts, _ = self.project(np.array([origin, origin + axes[i] * gsize]))
                u = pts[1] - pts[0]
                ln = max(np.linalg.norm(u), 20.0)
                u = u / max(np.linalg.norm(u), 1e-9)
                f = 1 + np.dot(m - d["m0"], u) / ln
                fv = np.ones(3)
                fv[i] = f
            if (s.enabled and s.scale) or ctrl:
                inc = max(s.scale_increment, 1e-4)
                fv = np.round(fv / inc) * inc
            fv = np.where(np.abs(fv) < 1e-3, 1e-3, fv)
            scale_vec = fv
            Rg = axes.T
            S = np.eye(4)
            S[:3, :3] = Rg @ np.diag(fv) @ Rg.T
            M = mu.translation(origin) @ S @ mu.translation(-origin)
            d["info"] = "Scale  X %.3f   Y %.3f   Z %.3f" % tuple(fv)
        # apply
        if doc.mode == "edit":
            o = doc.edit_obj
            vw = mu.transform_points(M, d["vw0"])
            o.mesh.vertices[d["verts"]] = mu.transform_points(d["Winv"], vw)
            o.mesh.touch()
        else:
            for i in d["ids"]:
                W0 = d["W0"][i]
                if d["mode"] == "scale":
                    obj = sc.objects[i]
                    new_scale = d["S0"][i] * (scale_vec if handle == "c" else self._local_scale(i, d, scale_vec))
                    obj.scale = new_scale
                    p = M @ np.append(W0[:3, 3], 1.0)
                    w = sc.world_matrix(i)
                    w[:3, 3] = p[:3]
                    sc.set_world_matrix(i, w)
                    obj.scale = new_scale     # keep exact values (avoid decomposition noise)
                else:
                    sc.set_world_matrix(i, M @ W0)
        doc.notify()

    def _local_scale(self, oid, d, fv):
        """Map a gizmo-space scale onto the object's own local axes (best effort)."""
        w = d["W0"][oid][:3, :3]
        n = np.linalg.norm(w, axis=0)
        n[n < 1e-9] = 1
        r = w / n
        out = np.ones(3)
        for k in range(3):
            # which gizmo axis is this object axis most aligned with
            al = np.abs(d["axes"] @ r[:, k])
            out[k] = fv[int(np.argmax(al))]
        return out

    def _finish_gizmo_drag(self):
        d = self._drag
        self._drag = None
        doc = self.doc
        label = {"move": "Move", "rotate": "Rotate", "scale": "Scale"}[d["mode"]]
        if doc.mode == "edit":
            label += " Elements"
        doc.commit(label)

    def _cancel_drag(self):
        d = self._drag
        if not d:
            return
        self._drag = None
        doc = self.doc
        if d.get("kind") == "gizmo":
            if doc.mode == "edit":
                doc.edit_obj.mesh = d["orig_mesh"]
            else:
                for i in d["ids"]:
                    doc.scene.set_world_matrix(i, d["W0"][i])
                    doc.scene.objects[i].scale = d["S0"][i].copy()
            doc.notify()
        self._box = None
        self.update()

    # --------------------------------------------------------------- picking
    def pick_object(self, mx, my):
        sc = self.doc.scene
        o_r, d_r = self.ray(mx, my)
        best, best_t = None, np.inf
        hidden = self.flags().hidden
        for oid in sc.order:
            o = sc.objects[oid]
            if oid in hidden or not sc.is_visible(oid) or sc.is_locked(oid):
                continue
            if o.is_renderable_mesh and o.mesh.n_faces:
                lo, hi = sc.world_bounds(oid)
                if not _ray_aabb(o_r, d_r, lo - 1e-3, hi + 1e-3):
                    continue
                w = sc.world_matrix(oid)
                try:
                    inv = np.linalg.inv(w)
                except np.linalg.LinAlgError:
                    continue
                ol = (inv @ np.append(o_r, 1.0))[:3]
                dl = inv[:3, :3] @ d_r
                tris, _ = o.mesh.triangles()
                v = o.mesh.vertices
                t = mu.ray_triangles(ol, dl, v[tris[:, 0]], v[tris[:, 1]], v[tris[:, 2]])
                tmin = float(t.min()) if len(t) else np.inf
                if tmin < best_t:
                    best_t, best = tmin, oid
        # icons (lights, cameras, groups) win when the click is right on them
        m = np.array([mx, my])
        icon_best, icon_d = None, 16.0
        for oid in sc.order:
            o = sc.objects[oid]
            if o.kind not in ("light", "camera", "group") or oid in hidden or not sc.is_visible(oid) or sc.is_locked(oid):
                continue
            s2, ok = self.project(np.array([sc.world_position(oid)]))
            dist = float(np.linalg.norm(s2[0] - m))
            if ok[0] and dist < icon_d:
                icon_best, icon_d = oid, dist
        return icon_best if icon_best is not None else best

    def _mesh_hit_t(self, o, o_r, d_r):
        w = self.doc.scene.world_matrix(o.id)
        inv = np.linalg.inv(w)
        ol = (inv @ np.append(o_r, 1.0))[:3]
        dl = inv[:3, :3] @ d_r
        tris, tri_face = o.mesh.triangles()
        v = o.mesh.vertices
        t = mu.ray_triangles(ol, dl, v[tris[:, 0]], v[tris[:, 1]], v[tris[:, 2]])
        if not len(t):
            return np.inf, -1
        k = int(np.argmin(t))
        return float(t[k]), int(tri_face[k]) if np.isfinite(t[k]) else -1

    def pick_element(self, mx, my):
        doc = self.doc
        o = doc.edit_obj
        if o is None:
            return None
        mesh = o.mesh
        o_r, d_r = self.ray(mx, my)
        if doc.elem_mode == "face":
            t, f = self._mesh_hit_t(o, o_r, d_r)
            return f if f >= 0 else None
        w = doc.scene.world_matrix(o.id)
        vw = mu.transform_points(w, mesh.vertices)
        setup = self.logical_setup()
        m = np.array([mx, my])
        if doc.elem_mode == "vertex":
            s2, ok = self.project(vw, setup)
            dist = np.linalg.norm(s2 - m, axis=1)
            dist[~ok] = np.inf
            cand = np.argsort(dist)[:12]
            for k in cand:
                if dist[k] > 12:
                    break
                if self._visible_point(o, vw[k], setup):
                    return int(k)
            return None
        edges, _ = mesh.edges()
        s2, ok = self.project(vw, setup)
        a = s2[edges[:, 0]]
        b = s2[edges[:, 1]]
        ab = b - a
        t = np.clip(np.einsum("ij,ij->i", m - a, ab) / np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-9), 0, 1)
        dist = np.linalg.norm(m - (a + ab * t[:, None]), axis=1)
        dist[~(ok[edges[:, 0]] & ok[edges[:, 1]])] = np.inf
        cand = np.argsort(dist)[:12]
        for k in cand:
            if dist[k] > 9:
                break
            mid = vw[edges[k, 0]] * (1 - t[k]) + vw[edges[k, 1]] * t[k]
            if self._visible_point(o, mid, setup):
                return int(k)
        return None

    def _visible_point(self, o, p, setup):
        eye = setup.cam_pos
        if self.cam.ortho and self.view_camera_object() is None:
            d = self.view_forward(setup)
            origin = p - d * 1e4
        else:
            d = mu.normalize(p - eye)
            origin = eye
        dist = float(np.dot(p - origin, d))
        t, _ = self._mesh_hit_t(o, origin, d)
        return t >= dist - max(dist * 1e-3, 1e-4)

    def box_select(self, rect: QRect, add: bool):
        doc = self.doc
        sc = doc.scene
        x0, y0, x1, y1 = rect.left(), rect.top(), rect.right(), rect.bottom()

        def inside(s2, ok):
            return ok & (s2[:, 0] >= x0) & (s2[:, 0] <= x1) & (s2[:, 1] >= y0) & (s2[:, 1] <= y1)

        if doc.mode == "edit" and doc.edit_obj is not None:
            o = doc.edit_obj
            w = sc.world_matrix(o.id)
            mesh = o.mesh
            vw = mu.transform_points(w, mesh.vertices)
            s2, ok = self.project(vw)
            vin = inside(s2, ok)
            if doc.elem_mode == "vertex":
                sel = set(np.nonzero(vin)[0].tolist())
            elif doc.elem_mode == "edge":
                e, _ = mesh.edges()
                sel = set(np.nonzero(vin[e[:, 0]] & vin[e[:, 1]])[0].tolist())
            else:
                fc = mu.transform_points(w, mesh.face_centers())
                s3, ok3 = self.project(fc)
                sel = set(np.nonzero(inside(s3, ok3))[0].tolist())
            doc.set_elem_selection(sel, add=add)
            return
        ids = []
        hidden = self.flags().hidden
        for oid in sc.order:
            if oid in hidden or not sc.is_visible(oid) or sc.is_locked(oid):
                continue
            b = sc.world_bounds(oid)
            c = (b[0] + b[1]) / 2
            s2, ok = self.project(np.array([c]))
            if inside(s2, ok)[0]:
                ids.append(oid)
        doc.select(ids, add=add)

    # ----------------------------------------------------------------- mouse
    def _nav_at(self, pos):
        for key, ic, tip, rect in self._nav_rects():
            if rect.contains(pos):
                return key, tip
        return None, None

    def _axis_at(self, pos):
        if not self.show_axes:
            return None
        for depth, name, color, pt, sign in reversed(self._axis_points()):
            if (QPointF(pos) - pt).manhattanLength() < 14:
                return name
        return None

    def mousePressEvent(self, e):
        self.setFocus()
        pos = e.position().toPoint()
        mx, my = pos.x(), pos.y()
        btn = e.button()
        mods = e.modifiers()
        if self._drag and self._drag.get("kind") == "gizmo" and btn == Qt.RightButton:
            self._cancel_drag()
            return
        nav, _ = self._nav_at(pos)
        if nav and btn == Qt.LeftButton:
            if nav == "frame":
                self.frame_all()
                return
            if nav == "persp":
                self.toggle_ortho()
                return
            self._drag = {"kind": "nav", "nav": nav, "last": pos}
            return
        if btn == Qt.LeftButton:
            ax = self._axis_at(pos)
            if ax:
                self.view_from_axis(ax)
                return
        if btn == Qt.MiddleButton or (btn == Qt.LeftButton and mods & Qt.AltModifier):
            if mods & Qt.ShiftModifier:
                nav = "pan"
            elif mods & Qt.ControlModifier:
                nav = "zoom"
            else:
                nav = "orbit"
            self._drag = {"kind": "nav", "nav": nav, "last": pos}
            return
        if btn == Qt.LeftButton:
            handle = self._gizmo_hit(mx, my)
            if handle:
                self._start_gizmo_drag(handle, mx, my)
                self.update()
                return
            self._press = {"pos": pos, "mods": mods, "button": btn}
            if self.doc.mode == "edit" and self.doc.tool == "loopcut":
                return
            return
        if btn == Qt.RightButton and self._drag is None:
            # Right button: a click opens the context menu, a drag (or WASD) starts fly navigation.
            self._press = {"pos": pos, "mods": mods, "button": btn, "gpos": e.globalPosition().toPoint()}

    def mouseMoveEvent(self, e):
        pos = e.position().toPoint()
        mx, my = pos.x(), pos.y()
        d = self._drag
        if d and d["kind"] == "fly":
            self._fly_look(e.globalPosition().toPoint())
            return
        if self._press is not None and self._press["button"] == Qt.RightButton:
            if (pos - self._press["pos"]).manhattanLength() > 3:
                self._start_fly()
            return
        if d and d["kind"] == "nav":
            dx = pos.x() - d["last"].x()
            dy = pos.y() - d["last"].y()
            d["last"] = pos
            if self.through_camera:
                self.leave_camera_view()
            if d["nav"] == "orbit":
                self.cam.orbit(dx, dy)
            elif d["nav"] == "pan":
                self.cam.pan(dx, dy, self.height())
            else:
                self.cam.zoom(-dy / 12.0)
            self.viewChanged.emit()
            self.update()
            return
        if d and d["kind"] == "gizmo":
            self._apply_gizmo_drag(mx, my, e.modifiers())
            self.window().statusBar().showMessage(d.get("info", ""), 2000) if hasattr(self.window(), "statusBar") else None
            return
        if self._press is not None and self._press["button"] == Qt.LeftButton:
            p0 = self._press["pos"]
            if (pos - p0).manhattanLength() > 5:
                doc = self.doc
                # drag directly on an object with the move tool: tweak-move it
                if doc.mode == "object" and doc.tool == "move" and self._box is None:
                    hit = self.pick_object(p0.x(), p0.y())
                    if hit is not None and not doc.scene.is_locked(hit):
                        if hit not in doc.selection:
                            doc.select([hit])
                        self._press = None
                        self._update_gizmo()
                        self._start_gizmo_drag("c", p0.x(), p0.y())
                        self._apply_gizmo_drag(mx, my, e.modifiers())
                        return
                if not (doc.mode == "edit" and doc.tool == "loopcut"):
                    self._box = QRect(p0, pos)
                    self.update()
            return
        # hover feedback
        nav, tip = self._nav_at(pos)
        if nav != self._hover_nav:
            self._hover_nav = nav
            if tip:
                QToolTip.showText(e.globalPosition().toPoint(), tip, self)
            self.update()
        h = self._gizmo_hit(mx, my) if not nav else None
        if h != self._hover_handle:
            self._hover_handle = h
            self.setCursor(Qt.SizeAllCursor if h else Qt.ArrowCursor)
            self.update()
        if self.doc.mode == "edit" and self.doc.tool == "loopcut":
            prev_mode = self.doc.elem_mode
            edge = self._pick_edge_any(mx, my)
            if edge != self._loop_hover:
                self._loop_hover = edge
                self.update()

    def _pick_edge_any(self, mx, my):
        doc = self.doc
        saved = doc.elem_mode
        doc.elem_mode = "edge"
        try:
            return self.pick_element(mx, my)
        finally:
            doc.elem_mode = saved

    def mouseReleaseEvent(self, e):
        pos = e.position().toPoint()
        d = self._drag
        if d and d["kind"] == "fly":
            if e.button() == Qt.RightButton:
                self._end_fly()
            return
        if d:
            if d["kind"] == "gizmo":
                self._finish_gizmo_drag()
            else:
                self._drag = None
            self.update()
            return
        press = self._press
        self._press = None
        if press is None:
            return
        doc = self.doc
        mods = press["mods"]
        add = bool(mods & (Qt.ShiftModifier | Qt.ControlModifier))
        if press["button"] == Qt.RightButton:
            if (pos - press["pos"]).manhattanLength() <= 5:
                picked = None
                if doc.mode == "object":
                    picked = self.pick_object(pos.x(), pos.y())
                    if picked is not None and picked not in doc.selection:
                        doc.select([picked])
                self.contextRequested.emit(e.globalPosition().toPoint(), picked)
            return
        if self._box is not None:
            rect = self._box.normalized()
            self._box = None
            self.box_select(rect, add)
            self.update()
            return
        if doc.mode == "edit":
            if doc.tool == "loopcut":
                edge = self._pick_edge_any(pos.x(), pos.y())
                if edge is not None:
                    from ..app import operations as ops
                    try:
                        ops.loop_cut(doc, edge_index=edge)
                    except ops.OpError as err:
                        doc.message.emit(str(err), 5000)
                    self._loop_hover = None
                return
            el = self.pick_element(pos.x(), pos.y())
            if el is None:
                if not add:
                    doc.set_elem_selection(set())
            else:
                doc.set_elem_selection({el}, toggle=add)
            return
        hit = self.pick_object(pos.x(), pos.y())
        if hit is None:
            if not add:
                doc.clear_selection()
        else:
            doc.select([hit], toggle=add)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton and self.doc.mode == "object":
            pos = e.position().toPoint()
            hit = self.pick_object(pos.x(), pos.y())
            if hit is not None:
                self.doc.select([hit])

    def wheelEvent(self, e):
        steps = e.angleDelta().y() / 120.0
        if self.is_flying():
            self.set_fly_speed(self.fly_speed * (1.2 ** steps))
            self.update()
            return
        if self.through_camera:
            self.leave_camera_view()
        self.cam.zoom(steps)
        self.viewChanged.emit()
        self.update()

    # ------------------------------------------------------ fly navigation
    FLY_KEYS = {Qt.Key_W: "w", Qt.Key_A: "a", Qt.Key_S: "s", Qt.Key_D: "d", Qt.Key_Q: "q", Qt.Key_E: "e"}

    def is_flying(self):
        return bool(self._drag and self._drag.get("kind") == "fly")

    def _rmb_pending(self):
        return self._press is not None and self._press["button"] == Qt.RightButton

    def event(self, e):
        # While navigating, WASD/QE drive the camera instead of triggering tool shortcuts.
        if e.type() == QEvent.ShortcutOverride and e.key() in self.FLY_KEYS and \
                (self.is_flying() or self._rmb_pending()):
            e.accept()
            return True
        return super().event(e)

    def _start_fly(self):
        if self.is_flying():
            return
        press = self._press
        self._press = None
        if self.through_camera:
            self.leave_camera_view()
        if self.cam.ortho:
            self.cam.ortho = False
            self.cam.auto_ortho = False
        from PySide6.QtGui import QCursor
        anchor = press["gpos"] if press else QCursor.pos()
        self._drag = {"kind": "fly", "anchor": anchor}
        self._fly_keys = set()
        self._fly_last = time.perf_counter()
        self.setCursor(Qt.BlankCursor)
        self._fly_timer.start()
        self.update()

    def _fly_look(self, gpos):
        from PySide6.QtGui import QCursor
        anchor = self._drag["anchor"]
        dx = gpos.x() - anchor.x()
        dy = gpos.y() - anchor.y()
        if dx == 0 and dy == 0:
            return
        self.cam.look(dx * self.look_sensitivity, dy * self.look_sensitivity)
        QCursor.setPos(anchor)          # keep the hidden cursor in place: unlimited turning
        self.viewChanged.emit()
        self.update()

    def _fly_tick(self):
        if not self.is_flying():
            self._fly_timer.stop()
            return
        now = time.perf_counter()
        dt = min(now - self._fly_last, 0.1)     # frame-time based, clamped after stalls
        self._fly_last = now
        if not self._fly_keys:
            return
        from PySide6.QtWidgets import QApplication
        mods = QApplication.queryKeyboardModifiers()
        speed = self.fly_speed
        if mods & Qt.ShiftModifier or "shift" in self._fly_mods:
            speed *= 3.0
        if mods & Qt.ControlModifier or "ctrl" in self._fly_mods:
            speed *= 0.25
        fwd, right, up = self.cam.fly_axes()
        v = np.zeros(3)
        k = self._fly_keys
        if "w" in k:
            v += fwd
        if "s" in k:
            v -= fwd
        if "d" in k:
            v += right
        if "a" in k:
            v -= right
        if "e" in k:
            v += up
        if "q" in k:
            v -= up
        n = np.linalg.norm(v)
        if n > 0:
            self.cam.fly_move(v / n * speed * dt)
            self.viewChanged.emit()
            self.update()

    def _end_fly(self):
        from PySide6.QtGui import QCursor
        d = self._drag
        self._fly_timer.stop()
        self._fly_keys = set()
        self._fly_mods = set()
        self._drag = None
        self.unsetCursor()
        self.setCursor(Qt.ArrowCursor)
        if d and d.get("anchor") is not None:
            QCursor.setPos(d["anchor"])
        self.viewChanged.emit()
        self.update()

    def set_fly_speed(self, v):
        self.fly_speed = float(np.clip(v, 0.05, 2000.0))
        self.flySpeedChanged.emit(self.fly_speed)

    MOD_KEYS = {Qt.Key_Shift: "shift", Qt.Key_Control: "ctrl"}

    def keyReleaseEvent(self, e):
        if e.key() in self.MOD_KEYS:
            self._fly_mods.discard(self.MOD_KEYS[e.key()])
        if e.key() in self.FLY_KEYS and not e.isAutoRepeat():
            self._fly_keys.discard(self.FLY_KEYS[e.key()])
            if self.is_flying():
                return
        super().keyReleaseEvent(e)

    def focusOutEvent(self, e):
        if self.is_flying():
            self._end_fly()
        self._fly_keys = set()
        super().focusOutEvent(e)

    def keyPressEvent(self, e):
        if e.key() in self.MOD_KEYS:
            self._fly_mods.add(self.MOD_KEYS[e.key()])
            if self.is_flying():
                return
        if e.key() in self.FLY_KEYS and (self.is_flying() or self._rmb_pending()):
            if not self.is_flying():
                self._start_fly()
            if not e.isAutoRepeat():
                self._fly_keys.add(self.FLY_KEYS[e.key()])
            return
        if e.key() == Qt.Key_Escape:
            if self._drag:
                self._cancel_drag()
                return
            if self.doc.tool == "loopcut":
                self.doc.set_tool("select")
                return
        super().keyPressEvent(e)

    def leaveEvent(self, e):
        self._hover_nav = None
        self.update()

    # ------------------------------------------------------------- commands
    def set_shading(self, mode):
        self.shading = mode
        self.update()

    def toggle_ortho(self):
        if self.through_camera:
            self.leave_camera_view()
        self.cam.ortho = not self.cam.ortho
        self.cam.auto_ortho = False
        self.viewChanged.emit()
        self.update()

    def set_view(self, name):
        if self.through_camera:
            self.leave_camera_view()
        self.cam.set_view(name)
        self.viewChanged.emit()
        self.update()

    def view_from_axis(self, name):
        mapping = {"X": "right", "-X": "left", "Y": "top", "-Y": "bottom", "Z": "front", "-Z": "back"}
        self.set_view(mapping[name])

    def _bounds_of(self, ids):
        sc = self.doc.scene
        lo = np.full(3, np.inf)
        hi = np.full(3, -np.inf)
        for i in ids:
            b = sc.world_bounds(i)
            if b is None:
                continue
            if np.max(b[1] - b[0]) > 1500:
                continue
            lo = np.minimum(lo, b[0])
            hi = np.maximum(hi, b[1])
        if not np.isfinite(lo).all():
            return None
        return lo, hi

    def frame_selected(self):
        doc = self.doc
        if self.through_camera:
            self.leave_camera_view()
        if doc.mode == "edit" and doc.edit_obj is not None and doc.elem_sel:
            o = doc.edit_obj
            verts = editops.selected_vertices(o.mesh, doc.elem_mode, doc.elem_sel)
            vw = mu.transform_points(doc.scene.world_matrix(o.id), o.mesh.vertices[verts])
            lo, hi = vw.min(axis=0), vw.max(axis=0)
        else:
            ids = doc.selection or ([doc.edit_id] if doc.edit_id else [])
            if not ids:
                self.frame_all()
                return
            b = self._bounds_of(ids)
            if b is None:
                return
            lo, hi = b
        self.cam.frame((lo + hi) / 2, max(np.linalg.norm(hi - lo) / 2, 0.3))
        self.viewChanged.emit()
        self.update()

    def frame_all(self):
        sc = self.doc.scene
        if self.through_camera:
            self.leave_camera_view()
        ids = [i for i in sc.order if sc.is_visible(i)]
        b = self._bounds_of(ids) if ids else None
        if b is None:
            self.cam.frame(np.array([0, 1, 0]), 6)
        else:
            lo, hi = b
            self.cam.frame((lo + hi) / 2, max(np.linalg.norm(hi - lo) / 2, 1.0))
        self.viewChanged.emit()
        self.update()

    def placement_point(self):
        """Where new objects are created: the view target projected onto the ground, snapped to grid."""
        s = self.doc.snap
        if s.enabled and (s.surface or s.face):
            # with surface/face snapping, new objects land on whatever is at the centre of the view
            try:
                eng = self.snap_engine
                eng.begin(self.doc.scene, [])
                setup = self.logical_setup()
                o, d = self.ray(setup.width / 2, setup.height / 2, setup)
                hit = eng.raycast(o, d)
                if hit is not None and hit[1][1] > 0.3:
                    p = hit[0]
                    if s.grid:
                        g = max(s.grid_increment, 1e-6)
                        p = p.copy()
                        if s.grid_x:
                            p[0] = round(p[0] / g) * g
                        if s.grid_z:
                            p[2] = round(p[2] / g) * g
                        hit2 = eng.raycast(np.array([p[0], p[1] + 1e4, p[2]]), np.array([0.0, -1.0, 0.0]))
                        if hit2 is not None:
                            p[1] = hit2[0][1]
                    return p
            except Exception:
                traceback.print_exc()
        t = self.cam.target.copy()
        g = s.grid_increment if (s.enabled and s.grid) else self.doc.scene.grid_size
        t = np.round(t / g) * g
        t[1] = 0.0
        return t

    def grab_image(self):
        return self.grabFramebuffer()


def _ray_aabb(o, d, lo, hi):
    inv = 1.0 / np.where(np.abs(d) < 1e-12, 1e-12, d)
    t1 = (lo - o) * inv
    t2 = (hi - o) * inv
    tmin = np.max(np.minimum(t1, t2))
    tmax = np.min(np.maximum(t1, t2))
    return tmax >= max(tmin, 0)
