"""Animation workspace end-to-end test through the real UI (spec test list 1-12)."""
import os
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import Qt, QPoint, QPointF, QEvent
from PySide6.QtGui import QSurfaceFormat, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

fmt = QSurfaceFormat()
fmt.setVersion(3, 3)
fmt.setProfile(QSurfaceFormat.CoreProfile)
fmt.setDepthBufferSize(24)
fmt.setSamples(4)
QSurfaceFormat.setDefaultFormat(fmt)
QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
app = QApplication(sys.argv)
from prism98.ui.theme import apply_theme
from prism98.ui.main_window import MainWindow
from prism98.app import operations as ops
from prism98.anim.model import channel_id
from prism98.anim.evaluator import eval_channel
from prism98.app.snapping import SnapSettings
import numpy as np

apply_theme(app)
OUT = sys.argv[1] if len(sys.argv) > 1 else "."
os.makedirs(OUT, exist_ok=True)
errors = []
sys.excepthook = lambda *a: (errors.append("".join(traceback.format_exception(*a))), print(errors[-1]))
win = MainWindow(show_welcome=False)
saved = {k: win.settings.value(k) for k in ("snap", "state_animation")}
win.resize(1600, 960)
win.show()
vp, d, ac = win.viewport, win.doc, win.anim


def pump(sec=0.1):
    t = time.time()
    while time.time() - t < sec:
        app.processEvents()
        time.sleep(0.003)


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        errors.append("CHECK FAILED: " + msg)


def C(oid):
    return d.scene.objects[oid]


def screen_of(p):
    s2, _ = vp.project(np.array([p]))
    return QPoint(int(round(s2[0][0])), int(round(s2[0][1])))


def gizmo_drag_x(oid, world_dx):
    d.select([oid])
    d.set_tool("move")
    pump(0.05)
    vp._update_gizmo()
    s = vp.gizmo.world_size(vp._camera_gizmo_proxy(), vp.height())
    o = vp.gizmo.origin.copy()
    grab = o + np.array([0.6 * s, 0, 0])
    p0 = screen_of(grab)
    QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, p0)
    for k in range(1, 7):
        QTest.mouseMove(vp, screen_of(grab + np.array([world_dx * k / 6, 0, 0])))
        pump(0.01)
    QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, screen_of(grab + np.array([world_dx, 0, 0])))
    pump(0.05)


def key(k, mods=Qt.NoModifier, widget=None):
    w = widget or vp
    w.setFocus()
    QTest.keyClick(w, k, mods)
    pump(0.05)


try:
    pump(0.5)
    win.file_new(ask=False)
    d.snap = SnapSettings()
    ops.add_primitive(d, "cube", (0, 0, 0))
    cube = d.active.id
    ops.add_primitive(d, "sphere", (0, 0, 0))
    sph = d.active.id
    C(sph).position = np.array([0.0, 1.0, -4.0])
    d.commit("place")
    vp.cam.target = np.array([3.0, 1.0, 0.0])
    vp.cam.distance = 16
    vp.cam.yaw, vp.cam.pitch = 10, 20
    # Space must NOT play in the Modeling workspace
    key(Qt.Key_Space)
    check(not ac.playing, "Space does nothing in the Modeling workspace")

    win.set_workspace("animation")
    pump(0.4)
    check(win.timeline_dock.isVisible() and win.anim_dock.isVisible() and win.anim_toolbar.isVisible(),
          "Animation workspace shows timeline, animation panel and playback toolbar")
    check(not win.palette_dock.isVisible(), "Modeling-only panels are tucked away")
    check(d.scene.objects.keys() >= {cube, sph}, "same scene objects in the Animation workspace")

    # 1. animate position: frame 1 key -> frame 60 move with gizmo -> key
    d.select([cube])
    ac.set_frame(1)
    key(Qt.Key_K)
    check(channel_id("object", cube, "position", 0) in ac.active().channels, "K inserts keys")
    win.frame_spin.setValue(60)
    pump(0.05)
    check(ac.frame == 60, "frame box moves the playhead")
    gizmo_drag_x(cube, 6.0)
    moved_x = C(cube).position[0]
    key(Qt.Key_K)
    check(abs(moved_x) > 3, f"cube moved with the gizmo ({moved_x:.2f})")
    ac.set_frame(30)
    a = ac.active()
    expect = eval_channel(a.channels[channel_id("object", cube, "position", 0)], 30)
    check(0 < C(cube).position[0] < moved_x and abs(C(cube).position[0] - expect) < 1e-9,
          f"tweened position at frame 30 ({C(cube).position[0]:.3f})")
    # play with Space: elapsed-time based
    ac.set_frame(1)
    key(Qt.Key_Space)
    t0 = time.perf_counter()
    pump(0.5)
    el = time.perf_counter() - t0
    f_now = ac.frame
    key(Qt.Key_Space)
    check(not ac.playing and abs(f_now - (1 + el * a.fps)) <= 3,
          f"Space plays/pauses at {a.fps:g} fps (frame {f_now:g} after {el:.2f}s)")
    vp.repaint()

    # 2./3. rotation and scale independently (property key buttons)
    pos_before = {k.frame: k.value for k in a.channels[channel_id("object", cube, "position", 0)].keys}
    ac.set_frame(1)
    ac.insert_keys(props=["rotation"])
    ac.set_frame(40)
    C(cube).rotation = np.array([0.0, 120.0, 0.0])
    d.commit("rot")
    ac.insert_keys(props=["rotation"])
    ac.set_frame(1)
    ac.insert_keys(props=["scale"])
    ac.set_frame(50)
    C(cube).scale = np.array([2.0, 2.0, 2.0])
    d.commit("scl")
    ac.insert_keys(props=["scale"])
    ac.set_frame(20)
    pos_after = {k.frame: k.value for k in a.channels[channel_id("object", cube, "position", 0)].keys}
    check(pos_before == pos_after, "keying rotation/scale leaves position keys untouched")
    check(0 < C(cube).rotation[1] < 120 and 1 < C(cube).scale[0] < 2, "rotation and scale tween independently")

    # 4. multiple objects
    d.select([sph])
    ac.set_frame(1)
    ac.insert_keys(props=["position"])
    ac.set_frame(60)
    C(sph).position = np.array([0.0, 5.0, -4.0])
    d.commit("sph")
    ac.insert_keys(props=["position"])
    ac.set_frame(30)
    check(1 < C(sph).position[1] < 5 and 0 < C(cube).position[0] < moved_x, "two objects animate simultaneously")

    # 5. interpolation linear vs ease-in-out via the timeline combo
    cid = channel_id("object", cube, "position", 0)
    ac.select({(cid, 1.0)})
    combo = win.timeline.interp
    combo.setCurrentIndex(combo.findData("linear"))
    combo.activated.emit(combo.currentIndex())
    pump(0.05)
    ac.set_frame(15)
    lin = C(cube).position[0]
    combo.setCurrentIndex(combo.findData("ease_in_out"))
    combo.activated.emit(combo.currentIndex())
    ac.set_frame(16)
    ac.set_frame(15)
    eio = C(cube).position[0]
    x0 = a.channels[cid].keys[0].value
    check(abs((lin - x0) - (moved_x - x0) * 14 / 59) < 1e-6 and eio < lin,
          f"linear vs ease-in-out differ as expected ({lin:.3f} vs {eio:.3f})")

    # 6. constant / stepped
    ac.select({(cid, 1.0)})
    ac.set_interpolation("constant")
    ac.set_frame(59)
    check(abs(C(cube).position[0] - x0) < 1e-9, "constant interpolation holds until the next key")
    ac.set_frame(60)
    check(abs(C(cube).position[0] - moved_x) < 1e-9, "…then jumps on the key")
    ac.set_interpolation("ease_in_out")

    # 7. scrub the ruler with the mouse
    ds = win.timeline.dope
    win.timeline.set_mode("dope")
    win.timeline.fit()
    pump(0.1)
    x45 = int(ds.tv.x(45, ds.left))
    for kind, x in ((QEvent.MouseButtonPress, int(ds.tv.x(10, ds.left))), (QEvent.MouseMove, x45),
                    (QEvent.MouseButtonRelease, x45)):
        QApplication.sendEvent(ds, QMouseEvent(kind, QPointF(x, 10), QPointF(ds.mapToGlobal(QPoint(x, 10))),
                                               Qt.LeftButton, Qt.LeftButton if kind != QEvent.MouseButtonRelease
                                               else Qt.NoButton, Qt.NoModifier))
        pump(0.02)
    want = eval_channel(a.channels[cid], ac.frame)
    check(ac.frame == 45 and abs(C(cube).position[0] - want) < 1e-9, f"scrubbing the ruler updates the pose (frame {ac.frame:g})")
    vp.repaint()

    # 8. move and duplicate keys with the mouse/keyboard
    ds.build_rows()
    row_i = next(i for i, r in enumerate(ds._rows) if r.kind == "target" and r.key == f"object:{sph}")
    y = ds.row_y(row_i) + ds.ROW_H // 2
    x60 = int(ds.tv.x(60, ds.left))
    x70 = int(ds.tv.x(70, ds.left))
    for kind, x, b in ((QEvent.MouseButtonPress, x60, Qt.LeftButton), (QEvent.MouseMove, x70, Qt.LeftButton),
                       (QEvent.MouseButtonRelease, x70, Qt.NoButton)):
        QApplication.sendEvent(ds, QMouseEvent(kind, QPointF(x, y), QPointF(ds.mapToGlobal(QPoint(x, y))),
                                               Qt.LeftButton, b, Qt.NoModifier))
        pump(0.02)
    sch = a.channels[channel_id("object", sph, "position", 1)]
    check(sch.key_at(70) is not None and sch.key_at(60) is None, "dragging a summary key moves all its channels")
    ac.set_frame(90)
    key(Qt.Key_D, Qt.ShiftModifier, ds)
    check(sch.key_at(90) is not None and sch.key_at(70) is not None, "Shift+D duplicates keys at the playhead")
    key(Qt.Key_Delete, Qt.NoModifier, ds)
    check(sch.key_at(90) is None and sph in d.scene.objects, "Delete in the timeline deletes keys, not objects")
    key(Qt.Key_C, Qt.ControlModifier, ds)
    ac.select({(channel_id("object", sph, "position", 1), 70.0)})
    ac.copy()
    ac.set_frame(100)
    ac.paste()
    check(sch.key_at(100) is not None, "copy/paste keys at the playhead")

    # 9. Auto-Key
    win.cmds.action("autokey").trigger()
    check(ac.autokey, "Auto-Key toggled on")
    ac.set_frame(110)
    gizmo_drag_x(cube, -2.0)
    k = a.channels[cid].key_at(110)
    check(k is not None and abs(k.value - C(cube).position[0]) < 1e-9, "Auto-Key records a key when moving")
    check(a.channels.get(channel_id("object", cube, "rotation", 1)).key_at(110) is None,
          "Auto-Key only keys the property that changed")
    win.cmds.action("autokey").trigger()
    ac.set_frame(112)
    nkeys = sum(len(c.keys) for c in a.channels.values())
    gizmo_drag_x(cube, 1.0)
    check(sum(len(c.keys) for c in a.channels.values()) == nkeys, "Auto-Key off: no silent keys")
    app.primaryScreen().grabWindow(0, win.x(), win.y(), win.width(), win.height()).save(os.path.join(OUT, "anim_ui.png"))

    # undo of a key operation
    n0 = len(sch.keys)
    win.cmds.action("undo").trigger()
    win.cmds.action("undo").trigger()
    a = ac.active()
    check(len(a.channels[channel_id("object", sph, "position", 1)].keys) == n0, "undo restores key edits")

    # 10. multiple animations
    first = ac.active()
    jump = ac.new_animation("Jump")
    ac.set_frame(1)
    d.select([cube])
    ac.apply_preset("bounce", 20, 3.0)
    ac.set_frame(11)
    y_jump = C(cube).position[1]
    ac.set_active(first.id)
    ac.set_frame(11)
    check(abs(C(cube).position[1] - y_jump) > 1.0 and len(d.scene.animations) == 2,
          "two named animations keep separate keys")
    pump(0.05)
    check(win.anim_panel.anim_combo.count() == 2, "both animations listed in the Animation panel")
    ac.set_active(jump.id)

    # 11. save + reopen
    path = os.path.join(OUT, "anim_test.prism98")
    d.path = path
    ac.set_frame(7)
    check(win.file_save(), "project saved")
    before = {a2.name: {c: [(k.frame, k.value, k.interp, k.bezier) for k in ch.keys] for c, ch in a2.channels.items()}
              for a2 in d.scene.animations}
    pose = C(cube).position.copy()
    win.file_new(ask=False)
    check(win.load_path(path), "project reopened")
    after = {a2.name: {c: [(k.frame, k.value, k.interp, k.bezier) for k in ch.keys] for c, ch in a2.channels.items()}
             for a2 in d.scene.animations}
    check(before == after and ac.frame == 7 and np.allclose(C(cube).position, pose),
          "animations, keys, interpolation, frame and pose restored exactly")

    # 12. render animation frames and compare with the timeline
    from prism98.ui.anim_render import AnimationRenderDialog, build_frame_job, render_frame
    d.scene.render.ambient_occlusion = False
    ops.add_camera(d, eye=(4, 6, 18), target=(3, 1, 0))
    dlg = AnimationRenderDialog(win)
    dlg.load()
    dlg.start.setValue(1)
    dlg.end.setValue(6)
    dlg.w.setValue(160)
    dlg.h.setValue(90)
    dlg.aa.setCurrentIndex(dlg.aa.findData(1))
    dlg.quality.setCurrentIndex(dlg.quality.findData("draft"))
    outdir = os.path.join(OUT, "frames")
    dlg.folder.setText(outdir)
    dlg.prefix.setText("shot")
    vi = dlg.video.findData("mp4")
    dlg.video.setCurrentIndex(vi if vi >= 0 else dlg.video.findData("gif"))
    dlg.show()
    dlg.start_render()
    t0 = time.time()
    while dlg.job is not None and time.time() - t0 < 120:
        pump(0.05)
    files = sorted(f for f in os.listdir(outdir) if f.endswith(".png"))
    check(len(files) == 6, f"6 PNG frames written ({files[:2]}…)")
    from PIL import Image
    same = True
    anim_now = ac.active()
    for f in (1, 4, 6):
        img = np.asarray(Image.open(os.path.join(outdir, f"shot_{f:04d}.png")), dtype=np.float64) / 255
        vp.makeCurrent()
        ref = render_frame(vp.renderer, build_frame_job(d.scene, anim_now, f, d.scene.active_camera, 160, 90, 1,
                                                        "draft", d.scene.render))
        vp.doneCurrent()
        if np.abs(img - ref).max() > 1.5 / 255:
            same = False
    check(same, "rendered frames match the timeline pose at those frames")
    f1 = np.asarray(Image.open(os.path.join(outdir, "shot_0001.png")), dtype=float)
    f6 = np.asarray(Image.open(os.path.join(outdir, "shot_0006.png")), dtype=float)
    check(np.abs(f1 - f6).mean() > 0.2, "frames differ as the object moves")
    if vi >= 0:
        import imageio
        r = imageio.get_reader(os.path.join(outdir, "shot.mp4"))
        n = r.count_frames()
        fps = r.get_meta_data().get("fps")
        r.close()
        check(n == 6 and abs(fps - anim_now.fps) < 0.01, f"MP4 has 6 frames at {fps} fps")
    dlg.close()
    ac.set_frame(3)
    win.set_workspace("modeling")
    pump(0.2)
    check(win.palette_dock.isVisible() and not win.timeline_dock.isVisible() and not ac.enabled,
          "back to Modeling: original layout restored")
except Exception:
    errors.append(traceback.format_exc())
    print(errors[-1])
if vp._last_paint_error:
    errors.append("PAINT: " + vp._last_paint_error)
print("ERRORS:", len(errors))
for e in errors:
    print(e[:2000])
for k, v in saved.items():
    if v is None:
        win.settings.remove(k)
    else:
        win.settings.setValue(k, v)
d.dirty = False
win.close()
win.settings.remove("state_animation")
sys.exit(1 if errors else 0)
