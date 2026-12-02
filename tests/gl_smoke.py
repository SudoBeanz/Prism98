"""Offscreen OpenGL smoke test: renders a small landscape scene to PNG."""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from PySide6.QtGui import QSurfaceFormat, QOpenGLContext, QOffscreenSurface
from PySide6.QtWidgets import QApplication

fmt = QSurfaceFormat()
fmt.setVersion(3, 3)
fmt.setProfile(QSurfaceFormat.CoreProfile)
fmt.setDepthBufferSize(24)
QSurfaceFormat.setDefaultFormat(fmt)
app = QApplication([])
ctx = QOpenGLContext()
ctx.setFormat(fmt)
assert ctx.create()
surf = QOffscreenSurface()
surf.setFormat(fmt)
surf.create()
assert ctx.makeCurrent(surf)

from prism98.render.renderer import GLRenderer, ViewSetup, RenderFlags
from prism98.app.document import Document
from prism98.app import operations as ops
from prism98.core import mathutil as mu
from PIL import Image

from OpenGL import GL
print("GL:", GL.glGetString(GL.GL_VERSION), GL.glGetString(GL.GL_RENDERER))
r = GLRenderer()
doc = Document()
ops.add_terrain(doc, "mountains", seed=7)
ops.add_water(doc)
ops.add_primitive(doc, "sphere", at=(0, 9, 8))
mid = ops.new_material(doc, "Chrome")
ops.add_primitive(doc, "cube", at=(4, 9, 6))
ops.new_material(doc, "Marble")
ops.add_primitive(doc, "torus", at=(-4, 9, 6))
ops.new_material(doc, "Glass")
ops.add_light(doc, "spot", at=(0, 8, 6))
sc = doc.scene
out = sys.argv[1] if len(sys.argv) > 1 else "."
W, H = 960, 540
eye = np.array([0.0, 14.0, 32.0])
view = mu.look_at(eye, (0, 6, 0))
proj = mu.perspective(45, W / H, 0.1, 8000)
setup = ViewSetup(view, proj, eye, W, H)
for mode in ("solid", "material", "rendered"):
    flags = RenderFlags(mode=mode, shadows=True, reflections=True, fog=True)
    t = time.time()
    arr = r.render_to_array(sc, setup, flags, ao=(mode == "rendered"))
    print(mode, "%.3fs" % (time.time() - t), arr[..., :3].mean())
    Image.fromarray((np.clip(arr[..., :3], 0, 1) * 255).astype(np.uint8)).save(os.path.join(out, f"smoke_{mode}.png"))
mat = list(sc.materials.values())
for i, m in enumerate(mat[:4]):
    img = r.render_material_preview(m, 128)
    Image.fromarray((img * 255).astype(np.uint8)).save(os.path.join(out, f"smoke_mat{i}.png"))
print("ok")
