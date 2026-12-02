"""Regression: drag every handle of every transform tool (snap on and off) without errors."""
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import Qt
from PySide6.QtGui import QSurfaceFormat
from PySide6.QtWidgets import QApplication

fmt = QSurfaceFormat()
fmt.setVersion(3, 3)
fmt.setProfile(QSurfaceFormat.CoreProfile)
fmt.setDepthBufferSize(24)
QSurfaceFormat.setDefaultFormat(fmt)
QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
app = QApplication(sys.argv)
from prism98.ui.main_window import MainWindow
from prism98.app import operations as ops
from prism98.app.snapping import SnapSettings
import numpy as np

errors = []
sys.excepthook = lambda *a: errors.append("".join(traceback.format_exception(*a)))
win = MainWindow(show_welcome=False)
saved = win.settings.value("snap", "")
win.resize(1300, 850)
win.show()
for _ in range(30):
    app.processEvents()
vp, d = win.viewport, win.doc
HANDLES = {"move": ["x", "y", "z", "xy", "yz", "xz", "c"], "rotate": ["x", "y", "z", "v"],
           "scale": ["x", "y", "z", "c"]}
count = 0
try:
    win.file_new(ask=False)
    ops.add_primitive(d, "cube", (3, 0, 0))
    for kind in ("cone", "cylinder", "sphere"):
        ops.add_primitive(d, kind, (0, 0, 0))
        oid = d.active.id
        for snap_on in (False, True):
            d.snap = SnapSettings(enabled=snap_on, edge=True, surface=True, scale=True, align_to_normal=True)
            for mode in ("object", "edit"):
                if mode == "edit":
                    d.select([oid])
                    d.enter_edit()
                    d.set_elem_mode("face")
                    d.set_elem_selection({0})
                for tool, handles in HANDLES.items():
                    d.set_tool(tool)
                    for h in handles:
                        if mode == "object":
                            d.select([oid])
                        vp._update_gizmo()
                        cx, cy = vp.width() / 2, vp.height() / 2
                        vp._start_gizmo_drag(h, cx, cy)
                        for k in range(1, 6):
                            for mods in (Qt.NoModifier, Qt.ControlModifier):
                                vp._apply_gizmo_drag(cx + 9 * k, cy - 6 * k, mods)
                        vp._finish_gizmo_drag()
                        vp.repaint()
                        count += 1
                if mode == "edit":
                    d.exit_edit()
except Exception:
    errors.append(traceback.format_exc())
if vp._last_paint_error:
    errors.append("PAINT: " + vp._last_paint_error)
print(f"handle drags tested: {count}")
print("ERRORS:", len(errors))
for e in errors:
    print(e)
win.settings.setValue("snap", saved)
d.dirty = False
win.close()
sys.exit(1 if errors else 0)
