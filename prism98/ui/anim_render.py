"""Render an animation to a PNG sequence and/or a video (MP4 / GIF)."""
from __future__ import annotations

import os
import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QImage, QPixmap, QDesktopServices
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QComboBox, QSpinBox, QDoubleSpinBox, QCheckBox,
                               QPushButton, QProgressBar, QLabel, QLineEdit, QFileDialog, QMessageBox)

from ..anim.evaluator import apply as apply_anim
from ..core.scene import Scene
from ..render.renderer import RenderFlags
from .icons import icon
from .render_window import QUALITY, AA_CHOICES, pass_setup, RenderWindow
from .viewport import camera_view_matrix
from .widgets import section, hint


def video_available():
    try:
        import imageio_ffmpeg  # noqa: F401
        import imageio  # noqa: F401
        return True
    except Exception:
        return False


def build_frame_job(scene_src, anim, frame, cam_id, W, H, passes, quality, settings):
    """Evaluate the animation on a private copy of the scene and describe the render job for one frame."""
    sc = Scene()
    sc.restore(scene_src.snapshot())
    apply_anim(sc, anim, frame)
    cam = sc.objects[cam_id]
    world = sc.world_matrix(cam_id)
    cd = cam.camera
    dof = bool(cd.dof)
    q = QUALITY[quality]
    if dof:
        passes = max(passes, q["dof_min"])
    flags = RenderFlags(mode="rendered", shadows=settings.shadows, reflections=settings.reflections,
                        fog=settings.fog, clouds=settings.clouds, shadow_res=q["shadow_res"])
    return dict(scene=sc, W=W, H=H, view=camera_view_matrix(world), eye=world[:3, 3].copy(), vfov=cd.vfov(W / H),
                near=cd.near, far=cd.far, cam=cd, dof=dof, flags=flags, passes=passes,
                ao=settings.ambient_occlusion, ao_strength=settings.ao_strength, ao_radius=settings.ao_radius)


def render_frame(renderer, j):
    acc = np.zeros((j["H"], j["W"], 3))
    for k in range(j["passes"]):
        j["flags"].light_jitter = k if j["passes"] > 1 else -1
        arr = renderer.render_to_array(j["scene"], pass_setup(j, k), j["flags"], ao=j["ao"],
                                       ao_strength=j["ao_strength"], ao_radius=j["ao_radius"], seed=k * 1.37)
        acc += arr[..., :3]
    return np.clip(acc / j["passes"], 0, 1)


class AnimationRenderDialog(QDialog):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.setWindowTitle("Render Animation")
        self.setWindowIcon(icon("render"))
        self.resize(820, 560)
        self.job = None
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._step)
        root = QHBoxLayout(self)
        left = QVBoxLayout()
        root.addLayout(left, 0)
        box, form = section("What to render")
        self.anim = QComboBox()
        form.addRow("Animation:", self.anim)
        self.cam = QComboBox()
        form.addRow("Camera:", self.cam)
        self.start = QSpinBox()
        self.end = QSpinBox()
        for s in (self.start, self.end):
            s.setRange(-100000, 100000)
        r = QHBoxLayout()
        r.addWidget(self.start)
        r.addWidget(QLabel("to"))
        r.addWidget(self.end)
        form.addRow("Frames:", r)
        self.fps = QDoubleSpinBox()
        self.fps.setRange(1, 240)
        self.fps.setDecimals(2)
        self.fps.setToolTip("Video frame rate (defaults to the animation's FPS so timing is preserved)")
        form.addRow("Video FPS:", self.fps)
        self.anim.activated.connect(lambda _: self._anim_defaults())
        left.addWidget(box)
        box, form = section("Size and Quality")
        self.w = QSpinBox()
        self.h = QSpinBox()
        for s in (self.w, self.h):
            s.setRange(16, 8192)
            s.setSuffix(" px")
        r = QHBoxLayout()
        r.addWidget(self.w)
        r.addWidget(QLabel("×"))
        r.addWidget(self.h)
        form.addRow("Resolution:", r)
        self.quality = QComboBox()
        for k, v in QUALITY.items():
            self.quality.addItem(v["label"], k)
        form.addRow("Quality:", self.quality)
        self.aa = QComboBox()
        for n in AA_CHOICES:
            self.aa.addItem("Off" if n == 1 else f"{n} samples", n)
        form.addRow("Anti-aliasing:", self.aa)
        form.addRow(hint("Shadows, ambient occlusion, reflections and fog follow the Render Settings."))
        left.addWidget(box)
        box, form = section("Output")
        self.folder = QLineEdit()
        b = QPushButton("Browse…")
        b.clicked.connect(self._browse)
        r = QHBoxLayout()
        r.addWidget(self.folder, 1)
        r.addWidget(b)
        form.addRow("Folder:", r)
        self.prefix = QLineEdit("frame")
        form.addRow("File name:", self.prefix)
        self.png = QCheckBox("PNG image sequence (name_0001.png …)")
        self.png.setChecked(True)
        form.addRow(self.png)
        self.video = QComboBox()
        self.video.addItem("No video", "none")
        if video_available():
            self.video.addItem("MP4 video (H.264)", "mp4")
        self.video.addItem("Animated GIF", "gif")
        self.video.setToolTip("MP4 keeps exact frame timing. GIF timing is rounded to 10 ms steps.")
        form.addRow("Video:", self.video)
        left.addWidget(box)
        row = QHBoxLayout()
        self.go = QPushButton(icon("render"), "  Render Animation")
        self.go.setProperty("accent", True)
        self.go.clicked.connect(self.start_render)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self.cancel)
        row.addWidget(self.go, 2)
        row.addWidget(self.cancel_btn, 1)
        left.addLayout(row)
        self.progress = QProgressBar()
        left.addWidget(self.progress)
        self.status = QLabel("Ready.")
        self.status.setWordWrap(True)
        left.addWidget(self.status)
        self.open_btn = QPushButton("Open Output Folder")
        self.open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.folder.text())))
        left.addWidget(self.open_btn)
        left.addStretch(1)
        self.preview = QLabel("Frames appear here while rendering.")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(360, 240)
        self.preview.setStyleSheet("background:#161719; color:#8b929b;")
        root.addWidget(self.preview, 1)
        self.output_files = []
        self.load()

    def load(self):
        sc = self.app.doc.scene
        ac = self.app.anim
        self.anim.clear()
        for a in sc.animations:
            self.anim.addItem(a.name, a.id)
        cur = ac.active()
        if cur is not None:
            self.anim.setCurrentIndex(max(self.anim.findData(cur.id), 0))
        self.cam.clear()
        for o in sc.objects.values():
            if o.kind == "camera":
                self.cam.addItem(icon("camera"), o.name, o.id)
        if sc.active_camera:
            self.cam.setCurrentIndex(max(self.cam.findData(sc.active_camera), 0))
        cam = sc.objects.get(self.cam.currentData()) if self.cam.count() else None
        self.w.setValue(cam.camera.res_x if cam else 1280)
        self.h.setValue(cam.camera.res_y if cam else 720)
        rs = sc.render
        self.quality.setCurrentIndex(max(self.quality.findData("draft" if rs.quality == "draft" else rs.quality), 0))
        self.aa.setCurrentIndex(max(self.aa.findData(min(rs.antialiasing, 8)), 0))
        if not self.folder.text():
            base = RenderWindow.default_dir(self)
            name = (os.path.splitext(os.path.basename(self.app.doc.path))[0] if self.app.doc.path else "animation")
            self.folder.setText(str(Path(base) / name))
        self._anim_defaults()

    def _anim_defaults(self):
        sc = self.app.doc.scene
        a = next((x for x in sc.animations if x.id == self.anim.currentData()), None)
        if a is not None:
            self.start.setValue(int(a.start))
            self.end.setValue(int(a.end))
            self.fps.setValue(a.fps)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Output Folder", self.folder.text())
        if d:
            self.folder.setText(d)

    # -------------------------------------------------------------- render
    def start_render(self):
        sc = self.app.doc.scene
        vp = self.app.viewport
        if self.job is not None:
            return
        if vp.renderer is None:
            QMessageBox.warning(self, "Render", "OpenGL is not available.")
            return
        a = next((x for x in sc.animations if x.id == self.anim.currentData()), None)
        if a is None:
            QMessageBox.information(self, "Render Animation", "There's no animation to render yet.")
            return
        if self.cam.count() == 0:
            QMessageBox.information(self, "Render Animation", "Add a camera first (Create > Camera).")
            return
        if not self.png.isChecked() and self.video.currentData() == "none":
            QMessageBox.information(self, "Render Animation", "Choose PNG frames and/or a video format.")
            return
        f0, f1 = self.start.value(), self.end.value()
        if f1 < f0:
            f0, f1 = f1, f0
        folder = Path(self.folder.text())
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            QMessageBox.warning(self, "Render Animation", f"Can't create the output folder:\n{e}")
            return
        W, H = self.w.value(), self.h.value()
        vmode = self.video.currentData()
        writer = None
        prefix = self.prefix.text().strip() or "frame"
        if vmode == "mp4":
            import imageio
            path = str(folder / f"{prefix}.mp4")
            writer = imageio.get_writer(path, fps=self.fps.value(), codec="libx264", quality=8,
                                        macro_block_size=1)
            self.output_files = [path]
        else:
            self.output_files = []
        self.job = dict(anim=a.copy(), scene=self.app.doc.scene, frames=list(range(f0, f1 + 1)), i=0,
                        cam=self.cam.currentData(), W=W, H=H, passes=int(self.aa.currentData()),
                        quality=self.quality.currentData(), settings=sc.render, folder=folder, prefix=prefix,
                        png=self.png.isChecked(), vmode=vmode, writer=writer, gif=[], t0=time.time(),
                        fps=self.fps.value())
        self.go.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.progress.setValue(0)
        self.status.setText(f"Rendering {len(self.job['frames'])} frames at {W}×{H}…")
        self._timer.start(0)

    def _step(self):
        j = self.job
        if j is None:
            self._timer.stop()
            return
        f = j["frames"][j["i"]]
        vp = self.app.viewport
        try:
            fj = build_frame_job(j["scene"], j["anim"], f, j["cam"], j["W"], j["H"], j["passes"], j["quality"],
                                 j["settings"])
            vp.makeCurrent()
            img = render_frame(vp.renderer, fj)
            vp.doneCurrent()
        except Exception as e:
            self._finish(f"Render failed at frame {f}: {e}")
            return
        u8 = (img * 255 + 0.5).astype(np.uint8)
        from PIL import Image
        if j["png"]:
            p = j["folder"] / f"{j['prefix']}_{f:04d}.png"
            Image.fromarray(u8).save(p)
            self.output_files.append(str(p))
        if j["writer"] is not None:
            frame = u8
            if frame.shape[0] % 2 or frame.shape[1] % 2:      # H.264 needs even dimensions
                frame = frame[:frame.shape[0] // 2 * 2, :frame.shape[1] // 2 * 2]
            j["writer"].append_data(frame)
        if j["vmode"] == "gif":
            j["gif"].append(Image.fromarray(u8))
        j["i"] += 1
        n = len(j["frames"])
        self.progress.setValue(int(100 * j["i"] / n))
        el = time.time() - j["t0"]
        self.status.setText(f"Frame {f} ({j['i']} of {n}) · {el:.1f}s elapsed · "
                            f"about {el / j['i'] * (n - j['i']):.0f}s left")
        qi = QImage(u8.data, u8.shape[1], u8.shape[0], 3 * u8.shape[1], QImage.Format_RGB888).copy()
        self.preview.setPixmap(QPixmap.fromImage(qi).scaled(self.preview.size(), Qt.KeepAspectRatio,
                                                             Qt.SmoothTransformation))
        if j["i"] >= n:
            self._finish(None)

    def cancel(self):
        if self.job is not None:
            self._finish("Cancelled", cancelled=True)

    def _finish(self, error, cancelled=False):
        j = self.job
        self._timer.stop()
        self.job = None
        if j is not None and j["writer"] is not None:
            try:
                j["writer"].close()
            except Exception:
                pass
        if j is not None and j["vmode"] == "gif" and j["gif"]:
            path = j["folder"] / f"{j['prefix']}.gif"
            dur = max(int(round(1000.0 / j["fps"])), 10)
            j["gif"][0].save(path, save_all=True, append_images=j["gif"][1:], duration=dur, loop=0)
            self.output_files.append(str(path))
        self.go.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        if error and not cancelled:
            self.status.setText(error)
        elif cancelled:
            self.status.setText(f"Cancelled after {j['i']} frame(s). Files written so far are kept in {j['folder']}.")
        else:
            self.status.setText(f"Done: {len(j['frames'])} frames in {time.time() - j['t0']:.1f}s → {j['folder']}")
            self.app.doc.message.emit(f"Animation rendered to {j['folder']}", 6000)

    def closeEvent(self, e):
        self.cancel()
        super().closeEvent(e)
