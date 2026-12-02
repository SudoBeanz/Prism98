"""GUI integration smoke test: drives the real main window and takes screenshots.

usage: python tests/gui_smoke.py OUTPUT_DIR
"""
import os
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QSurfaceFormat
from PySide6.QtWidgets import QApplication

fmt = QSurfaceFormat()
fmt.setVersion(3, 3)
fmt.setProfile(QSurfaceFormat.CoreProfile)
fmt.setDepthBufferSize(24)
fmt.setStencilBufferSize(8)
fmt.setSamples(4)
QSurfaceFormat.setDefaultFormat(fmt)
QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
app = QApplication(sys.argv)

from prism98.ui.theme import apply_theme
from prism98.ui.main_window import MainWindow
from prism98.app import operations as ops
import numpy as np

OUT = sys.argv[1] if len(sys.argv) > 1 else "."
os.makedirs(OUT, exist_ok=True)
apply_theme(app)
errors = []
sys.excepthook = lambda *a: errors.append("".join(traceback.format_exception(*a)))

win = MainWindow(show_welcome=False)
win.settings.setValue("state", None)
win.resize(1600, 960)
win.show()


def pump(sec=0.3):
    t = time.time()
    while time.time() - t < sec:
        app.processEvents()
        time.sleep(0.01)


def shot(name):
    pump(0.4)
    win.grab().save(os.path.join(OUT, name + ".png"))


def run(cid):
    win.cmds.action(cid).trigger()
    pump(0.15)


steps = []
try:
    pump(1.0)
    d = win.doc
    # 1. starter landscape
    win.file_new_landscape(ask=False)
    pump(1.0)
    shot("01_landscape")
    # 2. empty scene + primitives
    win.file_new(ask=False)
    for k in ("cube", "sphere", "uvsphere", "icosphere", "cylinder", "cone", "torus", "plane", "circle",
              "pyramid", "capsule"):
        run(f"create_{k}")
        o = d.active
        o.position[0] = (len(d.scene.objects) - 6) * 2.6
        d.commit("arrange")
    run("create_light_spot")
    run("create_light_point")
    run("create_camera")
    run("frame_all")
    win.set_shading("solid")
    d.select([o.id for o in d.scene.objects.values() if o.name == "Torus"])
    d.set_tool("move")
    shot("02_primitives_move")
    d.set_tool("rotate")
    shot("03_rotate")
    # 3. edit mode on cube
    cube = [o for o in d.scene.objects.values() if o.name == "Cube"][0]
    d.select([cube.id])
    run("frame_selected")
    run("toggle_edit")
    run("elem_face")
    top = int(np.argmax(cube.mesh.face_normals()[:, 1]))
    d.set_elem_selection({top})
    run("extrude")
    win.bottom.update_adjust()
    d.readjust({"distance": 1.2})
    run("inset")
    run("extrude")
    d.set_tool("move")
    shot("04_edit_extrude")
    run("elem_edge")
    d.set_elem_selection({0})
    run("loopcut")
    run("elem_vertex")
    shot("05_loopcut_vertex")
    run("toggle_edit")
    run("subdivide")
    run("bevel") if False else None
    # 4. boolean
    run("create_cube")
    a = d.active
    a.position = np.array([20.0, 1.0, 0.0])
    run("create_sphere")
    b = d.active
    b.position = np.array([21.0, 2.0, 1.0])
    d.commit("place")
    d.select([a.id, b.id])
    run("difference")
    assert b.id not in d.scene.objects, "boolean did not consume tool"
    d.select([a.id])
    run("bevel")
    # 5. materials
    d.select([a.id])
    win._new_material("Gold")
    win.set_shading("material")
    d.select([cube.id])
    win._new_material("Marble")
    shot("06_materials")
    # 6. terrain + sky
    win.add_terrain("island")
    pump(0.5)
    t = d.active
    win.terrain._changed("erosion", 0.6)
    win.terrain._apply()
    win._add_water()
    win.apply_sky("Golden Sunset")
    run("frame_all")
    win.set_shading("rendered")
    win.sky_dock.raise_()
    shot("07_rendered_sunset")
    win.terrain_dock.raise_()
    d.select([t.id])
    shot("08_terrain_editor")
    # 7. undo/redo many
    n = d.hindex
    for _ in range(5):
        run("undo")
    for _ in range(5):
        run("redo")
    assert d.hindex == n
    # 8. hierarchy ops
    ids = [o.id for o in d.scene.objects.values() if o.kind == "mesh"][:3]
    d.select(ids)
    run("group")
    run("ungroup")
    run("duplicate")
    run("delete")
    run("new_collection")
    # 9. render
    cam = [o for o in d.scene.objects.values() if o.kind == "camera"][0]
    d.scene.active_camera = cam.id
    run("align_camera_to_view")
    cam.camera.res_x, cam.camera.res_y = 640, 360
    win.render_image()
    rw = win.render_window
    t0 = time.time()
    while rw.job is not None and time.time() - t0 < 60:
        pump(0.1)
    rw.write_image(os.path.join(OUT, "09_render.png"))
    win.render_window.grab().save(os.path.join(OUT, "10_render_window.png"))
    rw.close()
    # 10. save/load roundtrip
    path = os.path.join(OUT, "test_project.prism98")
    d.path = path
    assert win.file_save()
    nobj = len(d.scene.objects)
    win.file_new(ask=False)
    assert win.load_path(path)
    assert len(d.scene.objects) == nobj
    pump(0.5)
    shot("11_reloaded")
    # 11. command palette
    win.palette_dialog.open()
    win.palette_dialog.edit.setText("ext")
    pump(0.3)
    win.palette_dialog.grab().save(os.path.join(OUT, "12_palette.png"))
    win.palette_dialog.hide()
    # 12. autosave
    d.dirty = True
    win.autosave()
    assert win.autosave_path().exists()
    print("objects:", len(d.scene.objects), "history:", len(d.history))
except Exception:
    errors.append(traceback.format_exc())

pump(0.3)
if win.viewport._last_paint_error:
    errors.append("PAINT: " + win.viewport._last_paint_error)
print("ERRORS:", len(errors))
for e in errors:
    print(e)
win.doc.dirty = False
win.close()
sys.exit(1 if errors else 0)
