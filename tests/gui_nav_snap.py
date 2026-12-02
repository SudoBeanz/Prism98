"""Fly navigation + snapping, driven through the real viewport with simulated input.

Covers the update's test checklist: right-drag look, WASD/QE, Shift/Ctrl speed, right-click release,
context menu without navigating, corner/face/centre/cylinder snaps, rotated+scaled targets,
snapping disabled, and responsiveness with many objects.
"""
import os
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import Qt, QPoint, QPointF, QEvent, QTimer
from PySide6.QtGui import QSurfaceFormat, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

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
from prism98.app.snapping import SnapSettings
from prism98.core import mathutil as mu
import numpy as np

apply_theme(app)
OUT = sys.argv[1] if len(sys.argv) > 1 else "."
errors = []
sys.excepthook = lambda *a: errors.append("".join(traceback.format_exception(*a)))
win = MainWindow(show_welcome=False)
saved_snap = win.settings.value("snap", "")
saved_speed = win.settings.value("fly_speed", 8.0)
win.resize(1500, 900)
win.show()
vp = win.viewport
d = win.doc


def pump(sec=0.15):
    t = time.time()
    while time.time() - t < sec:
        app.processEvents()
        time.sleep(0.005)


def check(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        errors.append("CHECK FAILED: " + msg)


def mouse(kind, pos, button, buttons, mods=Qt.NoModifier):
    gp = vp.mapToGlobal(pos)
    ev = QMouseEvent(kind, QPointF(pos), QPointF(gp), button, buttons, mods)
    QApplication.sendEvent(vp, ev)


def rmb_drag(start, steps):
    mouse(QEvent.MouseButtonPress, start, Qt.RightButton, Qt.RightButton)
    for dx, dy in steps:
        anchor = vp._drag["anchor"] if vp.is_flying() else vp.mapToGlobal(start)
        mouse(QEvent.MouseMove, vp.mapFromGlobal(QPoint(anchor.x() + dx, anchor.y() + dy)), Qt.NoButton,
              Qt.RightButton)
        pump(0.01)


def C(oid):
    return d.scene.objects[oid]


def screen_of(p):
    s2, _ = vp.project(np.array([p]))
    return QPoint(int(round(s2[0][0])), int(round(s2[0][1])))


def drag_axis(oid, axis_idx, world_dx, steps=8, center=False):
    """Drag the move gizmo's axis arrow (or centre box) so the unsnapped motion is world_dx."""
    d.select([oid])
    d.set_tool("move")
    pump(0.05)
    vp._update_gizmo()
    s = vp.gizmo.world_size(vp._camera_gizmo_proxy(), vp.height())
    o = vp.gizmo.origin.copy()
    a = np.eye(3)[axis_idx]
    grab = o if center else o + a * 0.6 * s
    p0 = screen_of(grab)
    h = vp._gizmo_hit(p0.x(), p0.y())
    want = "c" if center else "xyz"[axis_idx]
    if h != want:
        errors.append(f"gizmo handle {want} not hit (got {h})")
        return None
    QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, p0)
    snap_seen = None
    for k in range(1, steps + 1):
        tgt = grab + np.asarray(world_dx) * k / steps if center else grab + a * world_dx * k / steps
        QTest.mouseMove(vp, screen_of(tgt))
        pump(0.02)
        if vp._drag and vp._drag.get("snap") is not None and vp._drag["snap"].kind:
            snap_seen = vp._drag["snap"].kind
    if snap_seen:
        app.primaryScreen().grabWindow(0, win.x(), win.y(), win.width(), win.height()).save(
            os.path.join(OUT, f"snap_{snap_seen}_{oid[:4]}.png"))
    QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, screen_of(tgt))
    pump(0.05)
    return snap_seen


try:
    pump(0.6)
    win.file_new(ask=False)
    d.snap = SnapSettings()      # defaults for a repeatable test
    win.snap_settings_changed()
    ops.add_primitive(d, "cube", (0, 0, 0))
    cube = d.active.id
    d.clear_selection()
    vp.cam.target = np.array([0.0, 1.0, 0.0])
    vp.cam.distance = 14
    vp.cam.yaw, vp.cam.pitch = 20, 20
    vp.update()
    vp.setFocus()
    pump(0.3)
    centre = QPoint(vp.width() // 2, vp.height() // 2)

    # 1. right-drag look in every direction; eye fixed, distance fixed, pitch clamped
    eye0 = vp.cam.eye().copy()
    dist0 = vp.cam.distance
    yaw0, pitch0 = vp.cam.yaw, vp.cam.pitch
    rmb_drag(centre, [(30, 0), (30, 0)])
    check(vp.is_flying(), "right-drag enters fly/look mode")
    check(vp.cursor().shape() == Qt.BlankCursor, "cursor hidden while looking")
    check(vp.cam.yaw < yaw0, f"mouse right turns right (yaw {yaw0:.1f} -> {vp.cam.yaw:.1f})")
    rmb_y = vp.cam.pitch
    mouse(QEvent.MouseMove, vp.mapFromGlobal(QPoint(vp._drag["anchor"].x(), vp._drag["anchor"].y() - 40)),
          Qt.NoButton, Qt.RightButton)
    check(vp.cam.pitch < rmb_y, "mouse up looks up")
    mouse(QEvent.MouseMove, vp.mapFromGlobal(QPoint(vp._drag["anchor"].x() - 50, vp._drag["anchor"].y() + 60)),
          Qt.NoButton, Qt.RightButton)
    mouse(QEvent.MouseMove, vp.mapFromGlobal(QPoint(vp._drag["anchor"].x(), vp._drag["anchor"].y() + 5000)),
          Qt.NoButton, Qt.RightButton)
    check(vp.cam.pitch <= 89.0 + 1e-9, f"pitch clamped ({vp.cam.pitch:.2f})")
    mouse(QEvent.MouseMove, vp.mapFromGlobal(QPoint(vp._drag["anchor"].x(), vp._drag["anchor"].y() - 9000)),
          Qt.NoButton, Qt.RightButton)
    check(vp.cam.pitch >= -89.0 - 1e-9, f"pitch clamped upward ({vp.cam.pitch:.2f})")
    check(np.allclose(vp.cam.eye(), eye0, atol=1e-6), "camera rotates in place (eye unchanged)")
    check(abs(vp.cam.distance - dist0) < 1e-9, "distance unchanged while looking")
    mouse(QEvent.MouseMove, vp.mapFromGlobal(QPoint(vp._drag["anchor"].x(), vp._drag["anchor"].y() + 9000 // 2)),
          Qt.NoButton, Qt.RightButton)
    vp.cam.pitch = 10.0     # level-ish for the movement checks
    vp.cam.target = vp.cam.eye() - vp.cam.direction() * vp.cam.distance

    # 2. WASD / QE movement (frame-time based) - tested with controlled time steps
    def tick_with(keys, dt=0.1, mods=()):
        vp._fly_keys = set(keys)
        vp._fly_mods = set(mods)
        e0 = vp.cam.eye().copy()
        vp._fly_last = time.perf_counter() - dt
        vp._fly_tick()
        vp._fly_keys = set()
        return vp.cam.eye() - e0

    vp.cam.pitch = 35.0        # looking down: W must still move horizontally
    vp.cam.target = vp.cam.eye() - vp.cam.direction() * vp.cam.distance
    fwd, right, up = vp.cam.fly_axes()
    mv = tick_with({"w"})
    check(np.dot(mv, fwd) > 0 and abs(mv[1]) < 1e-9, f"W moves forward horizontally ({mv})")
    check(np.dot(tick_with({"s"}), fwd) < 0, "S moves backward")
    check(np.dot(tick_with({"a"}), right) < 0, "A strafes left")
    check(np.dot(tick_with({"d"}), right) > 0, "D strafes right")
    check(tick_with({"e"})[1] > 0, "E moves up")
    check(tick_with({"q"})[1] < 0, "Q moves down")
    # real key events while flying are captured (and don't trigger tool shortcuts W/E/S...)
    tool0 = d.tool
    nfaces0 = None
    QTest.keyPress(vp, Qt.Key_W)
    pump(0.25)
    eye_a = vp.cam.eye().copy()
    pump(0.25)
    QTest.keyRelease(vp, Qt.Key_W)
    check(np.linalg.norm(vp.cam.eye() - eye_a) > 0.5, "holding W (real key event) flies forward")
    QTest.keyClick(vp, Qt.Key_E)
    QTest.keyClick(vp, Qt.Key_S)
    pump(0.05)
    check(d.tool == tool0 and d.mode == "object", "W/E/S while flying do not trigger tool shortcuts")

    # 3. speed: Shift faster, Ctrl slower, consistent with frame time
    base = np.linalg.norm(tick_with({"w"}, 0.1))
    fast = np.linalg.norm(tick_with({"w"}, 0.1, {"shift"}))
    slow = np.linalg.norm(tick_with({"w"}, 0.1, {"ctrl"}))
    check(abs(fast / base - 3) < 1e-6 and abs(slow / base - 0.25) < 1e-6,
          f"Shift x3 / Ctrl x0.25 (base {base:.3f}, fast {fast:.3f}, slow {slow:.3f})")
    two = np.linalg.norm(tick_with({"w"}, 0.05)) + np.linalg.norm(tick_with({"w"}, 0.05))
    check(abs(two - base) / base < 5e-3, "distance depends on elapsed time, not on the number of frames")
    spd = vp.fly_speed
    vp.wheelEvent.__func__  # noqa
    from PySide6.QtGui import QWheelEvent
    we = QWheelEvent(QPointF(centre), QPointF(vp.mapToGlobal(centre)), QPoint(0, 0), QPoint(0, 120), Qt.RightButton,
                     Qt.NoModifier, Qt.NoScrollPhase, False)
    QApplication.sendEvent(vp, we)
    check(vp.fly_speed > spd and win.bottom.fly.value() > spd, "mouse wheel while flying raises fly speed")
    vp.set_fly_speed(spd)

    # 4. release restores normal interaction, no context menu
    ctx = []
    vp.contextRequested.connect(lambda *a: ctx.append(a))
    win.viewport.contextRequested.disconnect(win.viewport_context_menu)
    mouse(QEvent.MouseButtonRelease, centre, Qt.RightButton, Qt.NoButton)
    pump(0.05)
    check(not vp.is_flying() and vp.cursor().shape() != Qt.BlankCursor, "releasing right button ends fly mode")
    check(len(ctx) == 0, "no context menu after navigating")
    QTest.keyClick(vp, Qt.Key_G)
    pump(0.05)
    check(d.tool == "move", "tool shortcuts work again after navigation (G = Move)")
    d.set_tool("select")
    vp.cam.target = np.array([0.0, 1.0, 0.0])
    vp.cam.distance = 14
    vp.cam.yaw, vp.cam.pitch = 20, 20
    vp.update()
    pump(0.1)
    QTest.mouseClick(vp, Qt.LeftButton, Qt.NoModifier, screen_of(np.array([0, 1, 0])))
    pump(0.05)
    check(d.selection == [cube], "left-click selection works after navigating")

    # 5. plain right-click still opens the original context menu
    win.viewport.contextRequested.connect(win.viewport_context_menu)
    shown = []

    def close_menu():
        w = QApplication.activePopupWidget()
        if isinstance(w, QMenu):
            shown.append([a.text() for a in w.actions()])
            w.close()
    QTimer.singleShot(300, close_menu)
    p = screen_of(np.array([0, 1, 0]))
    mouse(QEvent.MouseButtonPress, p, Qt.RightButton, Qt.RightButton)
    mouse(QEvent.MouseButtonRelease, p, Qt.RightButton, Qt.NoButton)
    pump(0.5)
    check(len(ctx) == 1 and shown and any("Duplicate" in t for t in shown[0]),
          "right-click without moving opens the object context menu")
    # typing in a text field never moves the camera
    win.hierarchy.filter.setFocus()
    eye_b = vp.cam.eye().copy()
    QTest.keyClicks(win.hierarchy.filter, "wasdqe")
    pump(0.1)
    check(np.allclose(vp.cam.eye(), eye_b) and win.hierarchy.filter.text() == "wasdqe",
          "typing WASD in a text field types text and doesn't move the camera")
    win.hierarchy.filter.clear()
    vp.setFocus()

    # ---------------------------------------------------------- snapping
    win.file_new(ask=False)
    s = SnapSettings(enabled=True, grid=False)
    d.snap = s
    win.snap_settings_changed()
    vp.cam.target = np.array([1.5, 1.0, 0.0])
    vp.cam.distance = 12
    vp.cam.yaw, vp.cam.pitch = 15, 18
    vp.update()
    pump(0.2)
    ops.add_primitive(d, "cube", (0, 0, 0))
    A = d.active.id
    ops.add_primitive(d, "cube", (0, 0, 0))
    B = d.active.id
    C(B).position = np.array([2.6, 1.0, 0.0])
    d.commit("place")

    # 6. corner to corner (dragging along X so corners meet)
    s.face = False
    kind = drag_axis(B, 0, -0.55)
    check(kind == "vertex" and np.allclose(C(B).position, [2.0, 1.0, 0.0], atol=1e-6),
          f"cube corner snaps to cube corner ({kind}, {C(B).position})")
    va = mu.transform_points(d.scene.world_matrix(A), C(A).mesh.vertices)
    vb = mu.transform_points(d.scene.world_matrix(B), C(B).mesh.vertices)
    check(np.min(np.linalg.norm(va[:, None] - vb[None], axis=2)) < 1e-6, "corners coincide exactly")
    check(d.history[d.hindex].label == "Move", "snapped move is one undo step")

    # 7. flush against a face
    s.face = True
    s.vertex = False
    s.center = False
    C(B).position = np.array([2.7, 1.45, 0.35])
    d.commit("place")
    kind = drag_axis(B, 0, -0.62)
    check(kind == "face" and abs(C(B).position[0] - 2.0) < 1e-6,
          f"cube sits flush against the other cube's face ({kind}, {C(B).position})")

    # 8. sphere centres
    s.center = True
    s.face = False
    ops.add_primitive(d, "sphere", (0, 0, 0))
    S1 = d.active.id
    C(S1).position = np.array([0.0, 4.0, 0.0])
    ops.add_primitive(d, "sphere", (0, 0, 0))
    S2 = d.active.id
    C(S2).position = np.array([0.8, 4.0, 0.0])
    C(S2).scale = np.array([1.4, 1.4, 1.4])
    d.commit("place")
    vp.frame_selected()
    pump(0.1)
    kind = drag_axis(S2, 0, -0.76)
    check(kind == "center" and np.allclose(C(S2).position, [0, 4, 0], atol=1e-6),
          f"sphere centres align ({kind}, {C(S2).position})")

    # 9. cylinder end face onto a flat surface (free move, align to normal)
    win.file_new(ask=False)
    d.snap = s = SnapSettings(enabled=True, grid=False, vertex=False, center=False, edge=False, face=True,
                              align_to_normal=True)
    win.snap_settings_changed()
    ops.add_primitive(d, "plane", (0, 0, 0))
    C(d.active.id).scale = np.array([6.0, 1.0, 6.0])
    ops.add_primitive(d, "cylinder", (0, 0, 0))
    CY = d.active.id
    C(CY).position = np.array([0.0, 1.6, 0.0])
    C(CY).rotation = np.array([14.0, 0.0, 9.0])
    d.commit("place")
    vp.cam.target = np.array([0.0, 1.0, 0.0])
    vp.cam.distance = 10
    vp.cam.yaw, vp.cam.pitch = 25, 15
    vp.update()
    pump(0.15)
    kind = drag_axis(CY, 1, np.array([0.0, -0.45, 0.0]), center=True)
    w = d.scene.world_matrix(CY)
    v = mu.transform_points(w, C(CY).mesh.vertices)
    up = mu.normalize(w[:3, 1])
    check(kind == "face" and abs(v[:, 1].min()) < 1e-6 and abs(abs(up[1]) - 1) < 1e-6,
          f"cylinder end face lands flat on the plane ({kind}, min y {v[:, 1].min():.5f}, axis {up})")

    # 10. rotated + scaled target, vertex snap with an axis drag
    win.file_new(ask=False)
    d.snap = s = SnapSettings(enabled=True, grid=False, face=False, center=False)
    win.snap_settings_changed()
    ops.add_primitive(d, "cube", (0, 0, 0))
    T = d.active.id
    C(T).position = np.array([0.0, 1.0, 0.0])
    C(T).rotation = np.array([0.0, 35.0, 0.0])
    C(T).scale = np.array([1.5, 1.0, 0.7])
    wt = mu.compose(C(T).position, C(T).rotation, C(T).scale)
    corners = mu.transform_points(wt, C(T).mesh.vertices)
    top = corners[np.argmax(corners[:, 0])]           # right-most corner of the rotated box
    ops.add_primitive(d, "cube", (0, 0, 0))
    M = d.active.id
    C(M).scale = np.array([0.5, 0.5, 0.5])
    # place so the mover's (-x,-y,-z) corner is level with the target corner, 0.7 units away along X
    C(M).position = top + np.array([0.5 + 0.7, 0.5, 0.5])
    d.commit("place")
    vp.cam.target = top
    vp.cam.distance = 9
    vp.update()
    pump(0.15)
    kind = drag_axis(M, 0, -0.66)
    vm = mu.transform_points(d.scene.world_matrix(M), C(M).mesh.vertices)
    check(kind == "vertex" and np.min(np.linalg.norm(vm - top, axis=1)) < 1e-6,
          f"vertex snap onto a rotated, scaled object ({kind})")

    # 11. snapping disabled: identical to the old behaviour
    d.snap.enabled = False
    win.snap_settings_changed()
    C(M).position = top + np.array([1.2, 0.5, 0.5])
    d.commit("place")
    p_before = C(M).position.copy()
    kind = drag_axis(M, 0, -0.66)
    moved = C(M).position - p_before
    check(kind is None and abs(moved[0] + 0.66) < 0.03 and abs(moved[1]) < 1e-9 and abs(moved[2]) < 1e-9,
          f"snapping off: plain axis move ({moved})")

    # 12. many objects stay responsive
    d.snap.enabled = True
    d.snap.edge = True
    d.snap.face = True
    d.snap.center = True
    win.snap_settings_changed()
    rng = np.random.default_rng(2)
    for i in range(150):
        ops.add_primitive(d, ["cube", "sphere", "cylinder"][i % 3], tuple(rng.uniform(-25, 25, 3) * [1, 0, 1]))
    ops.add_terrain(d, "hills", seed=5)
    d.commit("many")
    d.select([M])
    d.set_tool("move")
    vp._update_gizmo()
    s_px = vp.gizmo.world_size(vp._camera_gizmo_proxy(), vp.height())
    o = vp.gizmo.origin.copy()
    p0 = screen_of(o + np.array([0.6 * s_px, 0, 0]))
    t0 = time.perf_counter()
    QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, p0)
    t_press = time.perf_counter() - t0
    times = []
    for k in range(20):
        t0 = time.perf_counter()
        vp._apply_gizmo_drag(p0.x() - 4 * k, p0.y(), Qt.NoModifier)
        times.append(time.perf_counter() - t0)
    QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, p0)
    avg = sum(times) / len(times)
    print(f"     drag start {t_press * 1000:.0f} ms, per-move {avg * 1000:.1f} ms with {len(d.scene.objects)} objects")
    check(avg < 0.06, f"snapping stays responsive ({avg * 1000:.1f} ms per mouse move)")
except Exception:
    errors.append(traceback.format_exc())
if vp._last_paint_error:
    errors.append("PAINT: " + vp._last_paint_error)
print("ERRORS:", len(errors))
for e in errors:
    print(e)
win.settings.setValue("snap", saved_snap)
win.settings.setValue("fly_speed", saved_speed)
win.doc.dirty = False
win.close()
sys.exit(1 if errors else 0)
