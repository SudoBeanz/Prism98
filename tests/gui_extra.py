"""Extra GUI checks: welcome screen, context menus, camera view, DOF render, textures, dialogs."""
import os
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import Qt, QTimer, QPoint
from PySide6.QtGui import QSurfaceFormat
from PySide6.QtWidgets import QApplication, QMenu, QDialog, QMessageBox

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
from prism98.ui.welcome import WelcomeDialog
from prism98.app import operations as ops
import numpy as np
from PIL import Image

apply_theme(app)
OUT = sys.argv[1] if len(sys.argv) > 1 else "."
errors = []
sys.excepthook = lambda *a: errors.append("".join(traceback.format_exception(*a)))
win = MainWindow(show_welcome=False)
win.resize(1500, 900)
win.show()


def pump(sec=0.2):
    t = time.time()
    while time.time() - t < sec:
        app.processEvents()
        time.sleep(0.01)


def close_popups_later(save_name=None, delay=400):
    def do():
        w = QApplication.activePopupWidget() or QApplication.activeModalWidget()
        if w is not None:
            if save_name:
                w.grab().save(os.path.join(OUT, save_name))
            if isinstance(w, QMenu):
                w.close()
            elif isinstance(w, QDialog):
                w.reject()
            else:
                w.close()
    QTimer.singleShot(delay, do)


d = win.doc
vp = win.viewport
try:
    pump(0.6)
    # welcome dialog
    dlg = WelcomeDialog(win, [], True, True)
    dlg.show()
    pump(0.3)
    dlg.grab().save(os.path.join(OUT, "x_welcome.png"))
    dlg.close()
    win.file_new_landscape(ask=False)
    pump(0.5)
    # context menus: object, empty, edit
    sphere = [o for o in d.scene.objects.values() if o.name == "Chrome Sphere"][0]
    close_popups_later("x_ctx_object.png")
    win.viewport_context_menu(vp.mapToGlobal(QPoint(300, 300)), sphere.id)
    pump(0.3)
    close_popups_later("x_ctx_empty.png")
    win.viewport_context_menu(vp.mapToGlobal(QPoint(300, 300)), None)
    pump(0.3)
    # through camera
    win.cmds.action("camera_view").trigger()
    pump(0.6)
    vp.grab().save(os.path.join(OUT, "x_camera_view.png"))
    assert vp.through_camera
    # image + normal map textures on a cube
    tex = os.path.join(OUT, "tex_checker.png")
    a = (np.indices((64, 64)).sum(axis=0) // 8 % 2 * 200 + 30).astype(np.uint8)
    Image.fromarray(np.stack([a, a // 2 + 60, 255 - a], axis=-1)).save(tex)
    nm = os.path.join(OUT, "tex_normal.png")
    yy, xx = np.mgrid[0:64, 0:64]
    n = np.stack([np.sin(xx / 4) * 0.5, np.cos(yy / 4) * 0.5, np.ones_like(xx, dtype=float)], -1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    Image.fromarray(((n * 0.5 + 0.5) * 255).astype(np.uint8)).save(nm)
    ops.add_primitive(d, "cube", (2, 0, 14))
    cube = d.active
    mid = ops.new_material(d)
    m = d.scene.materials[mid]
    m.texture = "image"
    m.texture_path = tex
    m.normal_map_path = nm
    m.texture_scale = 0.5
    d.commit("tex")
    ops.drop_to_ground(d)
    # camera DOF + render
    cam = d.scene.objects[d.scene.active_camera]
    cam.camera.dof = True
    cam.camera.fstop = 0.8
    cam.camera.focus_distance = 30
    cam.camera.res_x, cam.camera.res_y = 480, 270
    d.scene.render.quality = "draft"
    d.scene.render.antialiasing = 4
    d.commit("dof")
    win.render_image()
    rw = win.render_window
    t0 = time.time()
    while rw.job is not None and time.time() - t0 < 60:
        pump(0.1)
    rw.write_image(os.path.join(OUT, "x_dof_render.jpg"))
    assert os.path.getsize(os.path.join(OUT, "x_dof_render.jpg")) > 1000
    rw.close()
    # material preview of textured material
    win.show_material_editor(mid)
    pump(0.6)
    win.mat_dock.grab().save(os.path.join(OUT, "x_material_panel.png"))
    win.props_dock.raise_()
    d.select([cam.id])
    pump(0.4)
    win.props_dock.grab().save(os.path.join(OUT, "x_camera_props.png"))
    lights = [o for o in d.scene.objects.values() if o.kind == "light"]
    ops.add_light(d, "spot", (0, 0, 0))
    pump(0.4)
    win.props_dock.grab().save(os.path.join(OUT, "x_light_props.png"))
    # shortcuts dialog + quick start (modal) auto-closed
    close_popups_later("x_shortcuts.png", 600)
    win.show_shortcuts()
    pump(0.2)
    # hierarchy rename via ops & collections
    ops.new_collection(d, "Props")
    ops.move_to_collection(d, [cube.id], "Props")
    pump(0.3)
    win.scene_dock.grab().save(os.path.join(OUT, "x_hierarchy.png"))
    # recover autosave path
    d.dirty = True
    win.autosave()
    win.doc.dirty = False
    win.recover_autosave()
    pump(0.3)
    assert len(d.scene.objects) > 3
    # wire mode + overlay screenshots
    vp.leave_camera_view()
    win.set_shading("wire")
    pump(0.3)
    vp.grab().save(os.path.join(OUT, "x_wire.png"))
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
