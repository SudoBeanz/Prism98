"""Simulated mouse/keyboard interaction with the viewport."""
import os
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import Qt, QPoint
from PySide6.QtGui import QSurfaceFormat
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
import numpy as np

apply_theme(app)
errors = []
sys.excepthook = lambda *a: errors.append("".join(traceback.format_exception(*a)))
win = MainWindow(show_welcome=False)
win.resize(1500, 900)
win.show()
OUT = sys.argv[1] if len(sys.argv) > 1 else "."


def pump(sec=0.2):
    t = time.time()
    while time.time() - t < sec:
        app.processEvents()
        time.sleep(0.01)


def check(cond, msg):
    if not cond:
        errors.append("CHECK FAILED: " + msg)
        print("FAIL", msg)
    else:
        print("ok  ", msg)


vp = win.viewport
C = lambda: win.doc.scene.objects.get(cube_id)
d = win.doc
try:
    pump(0.8)
    win.file_new(ask=False)
    ops.add_primitive(d, "cube", (0, 0, 0))
    cube_id = d.active.id
    d.clear_selection()
    vp.cam.target = np.array([0.0, 1.0, 0.0])
    vp.cam.distance = 12
    vp.cam.yaw, vp.cam.pitch = 30, 20
    vp.update()
    pump(0.3)
    # click on cube centre to select it
    sc, ok = vp.project(np.array([[0.0, 1.0, 0.0]]))
    p = QPoint(int(sc[0][0]), int(sc[0][1]))
    QTest.mouseClick(vp, Qt.LeftButton, Qt.NoModifier, p)
    pump()
    check(d.selection == [C().id], "click selects the cube")
    # click empty space deselects
    QTest.mouseClick(vp, Qt.LeftButton, Qt.NoModifier, QPoint(40, 300))
    pump()
    check(d.selection == [], "click on empty space deselects")
    # box select
    QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, QPoint(p.x() - 150, p.y() - 120))
    QTest.mouseMove(vp, QPoint(p.x() - 50, p.y() - 50))
    QTest.mouseMove(vp, QPoint(p.x() + 150, p.y() + 120))
    QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, QPoint(p.x() + 150, p.y() + 120))
    pump()
    check(d.selection == [C().id], "box select selects the cube")
    # move gizmo along X
    d.set_tool("move")
    pump()
    vp._update_gizmo()
    cam = vp._camera_gizmo_proxy()
    s = vp.gizmo.world_size(cam, vp.height())
    pts, _ = vp.project(np.array([C().position, C().position + np.array([0.6 * s, 0, 0])]))
    a = QPoint(int(pts[1][0]), int(pts[1][1]))
    h = vp._gizmo_hit(a.x(), a.y())
    check(h == "x", f"gizmo X arrow hit (got {h})")
    x0 = C().position[0]
    QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, a)
    for k in range(1, 11):
        QTest.mouseMove(vp, QPoint(a.x() + 12 * k, a.y()))
        pump(0.02)
    QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, QPoint(a.x() + 120, a.y()))
    pump()
    check(C().position[0] > x0 + 0.5 and abs(C().position[1] - 1) < 1e-6 and abs(C().position[2]) < 1e-6,
          f"drag X arrow moves along X only ({C().position})")
    check(d.history[d.hindex].label == "Move", "gizmo drag creates one undo step")
    win.cmds.action("undo").trigger()
    pump()
    check(abs(C().position[0] - x0) < 1e-9, "undo restores position")
    # rotate with ctrl snap
    d.set_tool("rotate")
    pump()
    vp._update_gizmo()
    s = vp.gizmo.world_size(vp._camera_gizmo_proxy(), vp.height())
    # Y ring point (ring in XZ plane): pick the front-most point
    ring_pt = C().position + np.array([np.sin(np.radians(30)), 0, np.cos(np.radians(30))]) * s
    rp, _ = vp.project(np.array([ring_pt]))
    rp = QPoint(int(rp[0][0]), int(rp[0][1]))
    h = vp._gizmo_hit(rp.x(), rp.y())
    check(h == "y", f"rotate ring Y hit (got {h})")
    QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, rp)
    for k in range(1, 15):
        QTest.mouseMove(vp, QPoint(rp.x() + 10 * k, rp.y() - 4 * k))
        pump(0.02)
    QTest.mouseRelease(vp, Qt.LeftButton, Qt.ControlModifier, QPoint(rp.x() + 140, rp.y() - 56))
    pump()
    check(abs(C().rotation[1]) > 1 and abs(C().rotation[0]) < 1e-6 and abs(C().rotation[2]) < 1e-6, f"rotation changed around Y only ({C().rotation})")
    # scale uniform
    d.set_tool("scale")
    pump()
    sc0, _ = vp.project(np.array([C().position]))
    c = QPoint(int(sc0[0][0]), int(sc0[0][1]))
    check(vp._gizmo_hit(c.x(), c.y()) == "c", "scale centre handle hit")
    QTest.mousePress(vp, Qt.LeftButton, Qt.NoModifier, c)
    QTest.mouseMove(vp, QPoint(c.x() + 60, c.y()))
    QTest.mouseRelease(vp, Qt.LeftButton, Qt.NoModifier, QPoint(c.x() + 75, c.y()))
    pump()
    check(C().scale[0] > 1.2 and np.allclose(C().scale, C().scale[0]), f"uniform scale ({C().scale})")
    # orbit with MMB
    yaw0 = vp.cam.yaw
    QTest.mousePress(vp, Qt.MiddleButton, Qt.NoModifier, QPoint(500, 400))
    QTest.mouseMove(vp, QPoint(560, 400))
    QTest.mouseRelease(vp, Qt.MiddleButton, Qt.NoModifier, QPoint(560, 400))
    pump()
    check(vp.cam.yaw != yaw0, "middle-drag orbits")
    # keyboard: numpad 1 => front view, '3' => face mode
    vp.setFocus()
    QTest.keyClick(vp, Qt.Key_1, Qt.KeypadModifier)
    pump()
    check(vp.cam.view_name == "Front" and vp.cam.ortho, f"Numpad 1 gives front view ({vp.cam.view_name})")
    QTest.keyClick(vp, Qt.Key_5, Qt.KeypadModifier)
    pump()
    check(not vp.cam.ortho, "Numpad 5 toggles perspective")
    d.select([C().id])
    QTest.keyClick(vp, Qt.Key_Tab)
    pump()
    check(d.mode == "edit", "Tab enters edit mode")
    QTest.keyClick(vp, Qt.Key_3)
    pump()
    check(d.elem_mode == "face", "key 3 selects face mode")
    QTest.keyClick(vp, Qt.Key_1)
    pump()
    check(d.elem_mode == "vertex" and vp.cam.view_name == "Front", "key 1 selects vertex mode (not a view change)")
    QTest.keyClick(vp, Qt.Key_3)
    pump()
    vp.cam.yaw, vp.cam.pitch = 30, 25
    vp.cam.ortho = False
    vp.frame_selected()
    pump(0.3)
    # click top face
    w = d.scene.world_matrix(cube_id)
    top = int(np.argmax(C().mesh.face_normals()[:, 1]))
    fc = (w @ np.append(C().mesh.face_centers()[top], 1))[:3]
    sp, _ = vp.project(np.array([fc]))
    QTest.mouseClick(vp, Qt.LeftButton, Qt.NoModifier, QPoint(int(sp[0][0]), int(sp[0][1])))
    pump()
    check(d.elem_sel == {top}, f"click picks the top face ({d.elem_sel} vs {top})")
    QTest.keyClick(vp, Qt.Key_E)
    pump()
    check(C().mesh.n_faces == 10, "E extrudes")
    # loop cut tool hover + click
    QTest.keyClick(vp, Qt.Key_R, Qt.ControlModifier)
    pump()
    check(d.tool == "loopcut", "Ctrl+R activates loop cut tool")
    # hover over a side vertical edge midpoint
    edges, _ = C().mesh.edges()
    v = C().mesh.vertices
    vertical = [i for i, (a, b) in enumerate(edges) if abs(v[a][1] - v[b][1]) > 0.5 and abs(v[a][0] - v[b][0]) < 1e-6
                and abs(v[a][2] - v[b][2]) < 1e-6]
    best = None
    for ei in vertical:
        mid = (v[edges[ei][0]] + v[edges[ei][1]]) / 2
        wm = (w @ np.append(mid, 1))[:3]
        sp, ok = vp.project(np.array([wm]))
        if ok[0] and vp._visible_point(C(), wm, vp.logical_setup()):
            best = QPoint(int(sp[0][0]), int(sp[0][1]))
            break
    nf = C().mesh.n_faces
    if best is not None:
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtCore import QEvent, QPointF
        QApplication.sendEvent(vp, QMouseEvent(QEvent.MouseMove, QPointF(best), QPointF(vp.mapToGlobal(best)),
                                               Qt.NoButton, Qt.NoButton, Qt.NoModifier))
        pump()
        check(vp._loop_hover is not None, "loop cut hover finds an edge")
        QTest.mouseClick(vp, Qt.LeftButton, Qt.NoModifier, best)
        pump()
        check(C().mesh.n_faces > nf, f"loop cut click adds faces ({nf} -> {C().mesh.n_faces})")
    else:
        errors.append("no visible vertical edge found for loop cut test")
    vp.grab().save(os.path.join(OUT, "interact_edit.png"))
    QTest.keyClick(vp, Qt.Key_Escape)
    QTest.keyClick(vp, Qt.Key_Tab)
    pump()
    check(d.mode == "object", "Tab exits edit mode")
    # delete via key
    QTest.keyClick(vp, Qt.Key_Delete)
    pump()
    check(cube_id not in d.scene.objects, "Delete key removes object")
    QTest.keyClick(vp, Qt.Key_Z, Qt.ControlModifier)
    pump()
    check(cube_id in d.scene.objects, "Ctrl+Z restores it")
except Exception:
    errors.append(traceback.format_exc())
if vp._last_paint_error:
    errors.append("PAINT: " + vp._last_paint_error)
print("ERRORS:", len(errors))
for e in errors:
    print(e)
win.doc.dirty = False
win.close()
sys.exit(1 if errors else 0)
