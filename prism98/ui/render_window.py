"""Final render window: settings, progressive render with progress/cancel, image saving."""
from __future__ import annotations

import datetime
import math
import os
import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, QTimer, QStandardPaths
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QVBoxLayout, QComboBox, QSpinBox, QCheckBox, QPushButton,
                               QProgressBar, QLabel, QScrollArea, QFileDialog, QMessageBox, QWidget, QSizePolicy,
                               QSplitter)

from ..core import mathutil as mu
from ..core.scene import Scene
from ..render.renderer import ViewSetup, RenderFlags
from .icons import icon
from .viewport import camera_view_matrix
from .widgets import section, hint, SliderField

QUALITY = {
    "draft": dict(label="Draft (fast preview)", shadow_res=1024, dof_min=8),
    "good": dict(label="Good", shadow_res=2048, dof_min=16),
    "high": dict(label="High", shadow_res=4096, dof_min=32),
    "ultra": dict(label="Ultra (slow)", shadow_res=4096, dof_min=64),
}
AA_CHOICES = [1, 4, 8, 16, 32, 64]


def halton(i, b):
    f, r = 1.0, 0.0
    while i > 0:
        f /= b
        r += f * (i % b)
        i //= b
    return r


def concentric_disk(u, v):
    a, b = 2 * u - 1, 2 * v - 1
    if a == 0 and b == 0:
        return 0.0, 0.0
    if abs(a) > abs(b):
        r, phi = a, (math.pi / 4) * (b / a)
    else:
        r, phi = b, math.pi / 2 - (math.pi / 4) * (a / b)
    return r * math.cos(phi), r * math.sin(phi)


def pass_setup(j, k):
    """View/projection for anti-aliasing pass k (sub-pixel jitter + depth-of-field lens offset)."""
    if True:
        W, H = j["W"], j["H"]
        n, f = j["near"], j["far"]
        t = n * math.tan(math.radians(j["vfov"]) / 2)
        r = t * W / H
        jx = (halton(k + 1, 2) - 0.5) if j["passes"] > 1 else 0.0
        jy = (halton(k + 1, 3) - 0.5) if j["passes"] > 1 else 0.0
        sx = jx * 2 * r / W
        sy = jy * 2 * t / H
        view = j["view"].copy()
        eye = j["eye"].copy()
        if j["dof"]:
            cd = j["cam"]
            aperture = (cd.focal_length / 1000.0) / (2 * max(cd.fstop, 0.1))
            u, v = halton(k + 1, 5), halton(k + 1, 7)
            dx, dy = concentric_disk(u, v)
            ox, oy = dx * aperture, dy * aperture
            fd = max(cd.focus_distance, 1e-3)
            sx -= ox * n / fd
            sy -= oy * n / fd
            view = mu.translation([-ox, -oy, 0]) @ view
            inv = np.linalg.inv(view)
            eye = inv[:3, 3]
        proj = mu.frustum(-r + sx, r + sx, -t + sy, t + sy, n, f)
        return ViewSetup(view, proj, eye, W, H)


class RenderWindow(QDialog):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.doc = app.doc
        self.setWindowTitle("Render")
        self.setWindowIcon(icon("render"))
        self.resize(1180, 720)
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        self.image: np.ndarray | None = None
        self.job = None
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._step)

        root = QHBoxLayout(self)
        split = QSplitter(Qt.Horizontal)
        root.addWidget(split)

        left = QWidget()
        left.setMinimumWidth(300)
        left.setMaximumWidth(380)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(4, 4, 4, 4)
        box, form = section("Camera and Size")
        self.cam_combo = QComboBox()
        self.cam_combo.setToolTip("Which camera to render from")
        form.addRow("Camera:", self.cam_combo)
        self.use_cam_res = QCheckBox("Use the camera's resolution")
        form.addRow(self.use_cam_res)
        self.w_spin = QSpinBox()
        self.h_spin = QSpinBox()
        for s in (self.w_spin, self.h_spin):
            s.setRange(16, 8192)
            s.setSuffix(" px")
        row = QHBoxLayout()
        row.addWidget(self.w_spin)
        row.addWidget(QLabel("×"))
        row.addWidget(self.h_spin)
        form.addRow("Resolution:", row)
        self.res_preset = QComboBox()
        for t, v in [("Presets…", None), ("640×360", (640, 360)), ("1280×720 (HD)", (1280, 720)),
                     ("1920×1080 (Full HD)", (1920, 1080)), ("2560×1440", (2560, 1440)),
                     ("3840×2160 (4K)", (3840, 2160)), ("1024×768", (1024, 768)), ("1080×1080", (1080, 1080))]:
            self.res_preset.addItem(t, v)
        self.res_preset.activated.connect(self._res_preset)
        form.addRow("", self.res_preset)
        self.use_cam_res.toggled.connect(self._res_toggle)
        self.cam_combo.activated.connect(lambda _: (self._res_toggle(self.use_cam_res.isChecked()), self._dof_text()))
        ll.addWidget(box)

        box, form = section("Quality")
        self.quality = QComboBox()
        for k, v in QUALITY.items():
            self.quality.addItem(v["label"], k)
        self.quality.setToolTip("Shadow detail and the number of samples used for depth of field")
        form.addRow("Render quality:", self.quality)
        self.aa = QComboBox()
        for n in AA_CHOICES:
            self.aa.addItem("Off" if n == 1 else f"{n} samples", n)
        self.aa.setToolTip("Anti-aliasing smooths jagged edges by averaging several slightly shifted passes. "
                           "More samples also soften shadows.")
        form.addRow("Anti-aliasing:", self.aa)
        ll.addWidget(box)

        box, form = section("Effects")
        self.shadows = QCheckBox("Shadows")
        self.ao = QCheckBox("Ambient occlusion (contact shadows)")
        self.ao_strength = SliderField(0, 1.5, 0.8, decimals=2)
        self.ao_radius = SliderField(0.05, 5, 0.6, decimals=2, soft_max=2)
        self.refl = QCheckBox("Reflections (sky, metals, water)")
        self.fog = QCheckBox("Fog and haze")
        self.clouds = QCheckBox("Clouds")
        self.dof_lbl = QLabel()
        self.dof_lbl.setProperty("hint", True)
        self.dof_lbl.setWordWrap(True)
        for w in (self.shadows, self.ao):
            form.addRow(w)
        form.addRow("AO strength:", self.ao_strength)
        form.addRow("AO radius:", self.ao_radius)
        for w in (self.refl, self.fog, self.clouds):
            form.addRow(w)
        form.addRow(self.dof_lbl)
        ll.addWidget(box)

        self.render_btn = QPushButton(icon("render"), "  Render Image")
        self.render_btn.setProperty("accent", True)
        self.render_btn.setToolTip("Render the scene through the chosen camera (F12)")
        self.render_btn.clicked.connect(self.start)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setToolTip("Stop rendering (keeps the passes finished so far)")
        self.cancel_btn.clicked.connect(self.cancel)
        self.cancel_btn.setEnabled(False)
        row = QHBoxLayout()
        row.addWidget(self.render_btn, 2)
        row.addWidget(self.cancel_btn, 1)
        ll.addLayout(row)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        ll.addWidget(self.progress)
        self.status = QLabel("Ready.")
        self.status.setWordWrap(True)
        ll.addWidget(self.status)
        self.save_btn = QPushButton(icon("save"), "  Save Image…")
        self.save_btn.setToolTip("Save the rendered image as PNG or JPEG (separate from your project file)")
        self.save_btn.clicked.connect(self.save_image)
        self.save_btn.setEnabled(False)
        ll.addWidget(self.save_btn)
        ll.addWidget(hint("Rendered images are saved as separate picture files; they are not stored in the project."))
        ll.addStretch(1)
        split.addWidget(left)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        self.fit = QCheckBox("Fit to window")
        self.fit.setChecked(True)
        self.fit.toggled.connect(self._show_image)
        top.addWidget(self.fit)
        top.addStretch(1)
        self.size_lbl = QLabel()
        top.addWidget(self.size_lbl)
        rl.addLayout(top)
        self.scroll = QScrollArea()
        self.scroll.setAlignment(Qt.AlignCenter)
        self.scroll.setStyleSheet("background: #161719;")
        self.view = QLabel("Press Render Image (F12) to render the scene.")
        self.view.setAlignment(Qt.AlignCenter)
        self.view.setStyleSheet("color:#8b929b; font-size: 11pt;")
        self.scroll.setWidget(self.view)
        self.scroll.setWidgetResizable(True)
        rl.addWidget(self.scroll, 1)
        split.addWidget(right)
        split.setStretchFactor(1, 1)
        self.load_settings()

    # ------------------------------------------------------------ settings
    def load_settings(self):
        sc = self.doc.scene
        rs = sc.render
        self.cam_combo.clear()
        for o in sc.objects.values():
            if o.kind == "camera":
                self.cam_combo.addItem(icon("camera"), o.name + ("  (active)" if o.id == sc.active_camera else ""), o.id)
        self.cam_combo.addItem(icon("perspective"), "Current viewport view", "__view__")
        idx = self.cam_combo.findData(sc.active_camera) if sc.active_camera else -1
        self.cam_combo.setCurrentIndex(idx if idx >= 0 else self.cam_combo.count() - 1)
        self.use_cam_res.setChecked(rs.use_camera_resolution)
        self.w_spin.setValue(rs.width)
        self.h_spin.setValue(rs.height)
        self.quality.setCurrentIndex(max(self.quality.findData(rs.quality), 0))
        self.aa.setCurrentIndex(max(self.aa.findData(rs.antialiasing), 0))
        self.shadows.setChecked(rs.shadows)
        self.ao.setChecked(rs.ambient_occlusion)
        self.ao_strength.setValue(rs.ao_strength)
        self.ao_radius.setValue(rs.ao_radius)
        self.refl.setChecked(rs.reflections)
        self.fog.setChecked(rs.fog)
        self.clouds.setChecked(rs.clouds)
        self._res_toggle(rs.use_camera_resolution)
        self._dof_text()

    def save_settings(self):
        rs = self.doc.scene.render
        rs.use_camera_resolution = self.use_cam_res.isChecked()
        rs.width = self.w_spin.value()
        rs.height = self.h_spin.value()
        rs.quality = self.quality.currentData()
        rs.antialiasing = int(self.aa.currentData())
        rs.shadows = self.shadows.isChecked()
        rs.ambient_occlusion = self.ao.isChecked()
        rs.ao_strength = self.ao_strength.value()
        rs.ao_radius = self.ao_radius.value()
        rs.reflections = self.refl.isChecked()
        rs.fog = self.fog.isChecked()
        rs.clouds = self.clouds.isChecked()

    def _camera(self):
        cid = self.cam_combo.currentData()
        return self.doc.scene.objects.get(cid) if cid and cid != "__view__" else None

    def _res_toggle(self, on):
        cam = self._camera()
        on = on and cam is not None
        self.w_spin.setEnabled(not on)
        self.h_spin.setEnabled(not on)
        self.res_preset.setEnabled(not on)
        if on:
            self.w_spin.setValue(cam.camera.res_x)
            self.h_spin.setValue(cam.camera.res_y)

    def _res_preset(self, i):
        v = self.res_preset.itemData(i)
        if v:
            self.use_cam_res.setChecked(False)
            self.w_spin.setValue(v[0])
            self.h_spin.setValue(v[1])
        self.res_preset.setCurrentIndex(0)

    def _dof_text(self):
        cam = self._camera()
        if cam is not None and cam.camera.dof:
            self.dof_lbl.setText(f"Depth of field is ON for this camera (f/{cam.camera.fstop:g}, focus "
                                 f"{cam.camera.focus_distance:.2f}). Set it in the camera's properties.")
        else:
            self.dof_lbl.setText("Depth of field: off (enable it in the camera's properties).")

    # ------------------------------------------------------------ rendering
    def start(self):
        if self.job is not None:
            return
        vp = self.app.viewport
        if vp.renderer is None:
            QMessageBox.warning(self, "Render", "OpenGL is not available, so the scene can't be rendered.")
            return
        self.save_settings()
        cam = self._camera()
        if cam is None and self.cam_combo.currentData() != "__view__":
            self.status.setText("Choose a camera.")
            return
        W, H = self.w_spin.value(), self.h_spin.value()
        if self.use_cam_res.isChecked() and cam is not None:
            W, H = cam.camera.res_x, cam.camera.res_y
        rs = self.doc.scene.render
        scene = Scene()
        scene.restore(self.doc.scene.snapshot())
        q = QUALITY[rs.quality]
        passes = max(1, int(rs.antialiasing))
        dof = cam is not None and cam.camera.dof
        if dof:
            passes = max(passes, q["dof_min"])
        aspect = W / H
        if cam is not None:
            world = scene.world_matrix(cam.id)
            view = camera_view_matrix(world)
            eye = world[:3, 3].copy()
            cd = cam.camera
            vfov = cd.vfov(aspect)
            near, far = cd.near, cd.far
        else:
            vc = vp.cam
            view = vc.view_matrix()
            eye = vc.eye()
            vfov = vc.fov
            near, far = 0.05, 20000.0
            if vc.ortho:
                self.status.setText("Note: orthographic views render in perspective. Switch the viewport to "
                                    "Perspective (Numpad 5) for an exact match.")
            cd = None
        flags = RenderFlags(mode="rendered", shadows=rs.shadows, reflections=rs.reflections, fog=rs.fog,
                            clouds=rs.clouds, shadow_res=q["shadow_res"])
        self.job = dict(scene=scene, W=W, H=H, view=view, eye=eye, vfov=vfov, near=near, far=far, cam=cd,
                        dof=dof, flags=flags, passes=passes, done=0, accum=np.zeros((H, W, 3), np.float64),
                        t0=time.time(), ao=rs.ambient_occlusion, ao_strength=rs.ao_strength,
                        ao_radius=rs.ao_radius, soft=passes > 1)
        self.render_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.save_btn.setEnabled(False)
        self.progress.setValue(0)
        self.status.setText(f"Rendering {W}×{H}, {passes} pass(es)…")
        self.view.setText("")
        self._timer.start(0)

    def _setup_for_pass(self, k):
        return pass_setup(self.job, k)

    def _step(self):
        j = self.job
        if j is None:
            self._timer.stop()
            return
        vp = self.app.viewport
        k = j["done"]
        try:
            vp.makeCurrent()
            flags = j["flags"]
            flags.light_jitter = k if j["soft"] else -1
            arr = vp.renderer.render_to_array(j["scene"], self._setup_for_pass(k), flags, ao=j["ao"],
                                              ao_strength=j["ao_strength"], ao_radius=j["ao_radius"],
                                              seed=float(k) * 1.37)
            vp.doneCurrent()
        except Exception as e:
            self._timer.stop()
            self.job = None
            self.render_btn.setEnabled(True)
            self.cancel_btn.setEnabled(False)
            self.status.setText(f"Render failed: {e}")
            return
        j["accum"] += arr[..., :3]
        j["done"] += 1
        done, total = j["done"], j["passes"]
        self.progress.setValue(int(100 * done / total))
        el = time.time() - j["t0"]
        eta = el / done * (total - done)
        self.status.setText(f"Pass {done} of {total} · {el:.1f}s elapsed · about {eta:.0f}s left")
        if done == 1 or done == total or done % max(1, total // 16) == 0:
            self.image = np.clip(j["accum"] / done, 0, 1)
            self._show_image()
        if done >= total:
            self._finish(cancelled=False)

    def cancel(self):
        if self.job is not None:
            self._finish(cancelled=True)

    def _finish(self, cancelled):
        j = self.job
        self._timer.stop()
        self.job = None
        if j["done"]:
            self.image = np.clip(j["accum"] / j["done"], 0, 1)
            self._show_image()
        el = time.time() - j["t0"]
        self.render_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        self.save_btn.setEnabled(self.image is not None)
        if cancelled:
            self.status.setText(f"Cancelled after {j['done']} of {j['passes']} passes ({el:.1f}s). "
                                "You can still save the partial result.")
        else:
            self.status.setText(f"Finished in {el:.1f}s. Click 'Save Image…' to keep it.")
            self.progress.setValue(100)
        self.app.last_render = self.image

    def _qimage(self):
        a = np.ascontiguousarray((self.image * 255 + 0.5).astype(np.uint8))
        h, w = a.shape[:2]
        return QImage(a.data, w, h, 3 * w, QImage.Format_RGB888).copy()

    def _show_image(self):
        if self.image is None:
            return
        pm = QPixmap.fromImage(self._qimage())
        h, w = self.image.shape[:2]
        self.size_lbl.setText(f"{w} × {h}")
        if self.fit.isChecked():
            self.scroll.setWidgetResizable(True)
            avail = self.scroll.viewport().size()
            pm = pm.scaled(avail.width() - 4, avail.height() - 4, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        else:
            self.scroll.setWidgetResizable(False)
            self.view.resize(pm.size())
        self.view.setPixmap(pm)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.image is not None and self.fit.isChecked():
            self._show_image()

    def set_image(self, img):
        self.image = img
        self.save_btn.setEnabled(img is not None)
        self._show_image()

    def default_dir(self):
        pics = QStandardPaths.writableLocation(QStandardPaths.PicturesLocation) or str(Path.home())
        d = Path(pics) / "Prism98 Renders"
        try:
            d.mkdir(parents=True, exist_ok=True)
        except OSError:
            d = Path.home()
        return d

    def save_image(self):
        if self.image is None:
            return
        name = "render_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S") + ".png"
        path, filt = QFileDialog.getSaveFileName(self, "Save Rendered Image", str(self.default_dir() / name),
                                                 "PNG Image (*.png);;JPEG Image (*.jpg *.jpeg)")
        if not path:
            return
        if not os.path.splitext(path)[1]:
            path += ".jpg" if "JPEG" in filt else ".png"
        self.write_image(path)

    def write_image(self, path):
        from PIL import Image
        img = Image.fromarray((self.image * 255 + 0.5).astype(np.uint8))
        ext = os.path.splitext(path)[1].lower()
        if ext in (".jpg", ".jpeg"):
            img.save(path, quality=95)
        else:
            img.save(path)
        self.status.setText(f"Saved {path}")
        self.doc.message.emit(f"Render saved to {path}", 6000)

    def showEvent(self, e):
        super().showEvent(e)
        if self.job is None:
            self.load_settings()

    def closeEvent(self, e):
        if self.job is not None:
            self.cancel()
        self.save_settings()
        super().closeEvent(e)
