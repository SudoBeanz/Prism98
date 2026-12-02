"""Core (non-GUI) tests: meshes, primitives, editing, booleans, terrain, IO, undo."""
import os
import sys
import tempfile

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from prism98.core import mathutil as mu
from prism98.core.mesh import Mesh
from prism98.modeling import primitives as P, editops as E
from prism98.modeling.booleans import boolean
from prism98.terrain.generator import TerrainSettings, generate_mesh, settings_for_preset, PRESETS


def closed(m: Mesh):
    _, cnt = m.edge_faces()
    return bool((cnt == 2).all())


def test_primitives_closed_and_outward():
    for kind in P.PRIMITIVES:
        m = P.make_primitive(kind)
        assert m.n_faces > 0, kind
        if kind in ("plane", "circle"):
            assert m.face_normals()[0][1] > 0.99, kind
            continue
        assert closed(m), kind
        assert m.signed_volume() > 0, kind


def test_euler_roundtrip():
    rng = np.random.default_rng(3)
    for _ in range(50):
        e = rng.uniform(-80, 80, 3)
        m = mu.compose([1, 2, 3], e, [1, 2, 0.5])
        p, r, s = mu.decompose(m)
        m2 = mu.compose(p, r, s)
        assert np.allclose(m, m2, atol=1e-8)


def test_extrude_inset_bevel():
    c = P.cube()
    top = int(np.argmax(c.face_normals()[:, 1]))
    m, sel = E.extrude_faces(c, {top}, 1.0)
    assert closed(m) and m.n_faces == 10 and len(sel) == 1
    assert abs(m.vertices[:, 1].max() - 2.0) < 1e-9
    assert m.signed_volume() > 0
    m2, sel2 = E.inset_faces(c, {top}, 0.3, 0.0)
    assert closed(m2) and m2.n_faces == 10
    m3, _ = E.bevel_faces(c, set(range(6)), 0.2, 0.1)
    assert closed(m3)
    ch = E.chamfer_mesh(c, 0.2)
    assert closed(ch)
    assert ch.n_faces == 6 + 12 + 8
    assert ch.signed_volume() > 0


def test_loop_cut_and_subdivision():
    c = P.cube()
    m, newv = E.loop_cut(c, 0, cuts=2)
    assert closed(m)
    assert m.n_faces == 6 + 4 * 2 and len(newv) == 8
    s = E.catmull_clark(c, 2)
    assert closed(s) and s.n_faces == 6 * 16
    r = np.linalg.norm(s.vertices, axis=1)
    assert r.max() < 1.75
    # open mesh subdivision
    p = E.catmull_clark(P.plane(), 1)
    assert p.n_faces == 4


def test_delete_merge_makeface_recalc():
    c = P.cube()
    m = E.delete_elements(c, "face", {0})
    assert m.n_faces == 5
    m2 = E.make_face(m, set(range(8)) - set())  # will pick all 8 verts -> polygon; just ensure it runs
    assert m2.n_faces == 6
    mm = E.merge_vertices(c, {0, 1})
    assert mm.n_verts == 7
    bad = c.flipped(np.array([True, False, False, False, False, False]))
    fixed = E.recalculate_normals(bad)
    assert fixed.signed_volume() > 0
    _, cnt = fixed.edge_faces()
    # every edge must be traversed in opposite directions
    f = fixed.faces()
    directed = set()
    for face in f:
        for i in range(len(face)):
            directed.add((face[i], face[(i + 1) % len(face)]))
    assert all((b, a) in directed for a, b in directed)


def test_booleans():
    a = P.cube()
    b = P.quad_sphere(1.3).transformed(mu.translation([1, 1, 1]))
    for op in ("union", "difference", "intersection"):
        r = boolean(a, b, op)
        assert r.n_faces > 0
        assert r.signed_volume() > 0, op


def test_terrain_presets():
    for p in PRESETS:
        s = settings_for_preset(p, seed=4)
        s.resolution = 48
        m = generate_mesh(s)
        assert m.n_verts == 48 * 48
        assert m.face_normals_raw()[:, 1].sum() > 0
        assert np.isfinite(m.vertices).all()


def test_project_roundtrip():
    from prism98.core.scene import Scene, SceneObject, LightData
    from prism98.core.material import make_preset
    from prism98.core.project_io import save_project, load_project
    from prism98.terrain.generator import settings_for_preset
    sc = Scene()
    o = SceneObject("Box", "mesh", P.cube())
    o.position = np.array([1.0, 2.0, 3.0])
    mat = make_preset("Gold")
    sc.materials[mat.id] = mat
    o.material = mat.id
    sc.add(o)
    l = SceneObject("Lamp", "light")
    l.light = LightData(type="spot", intensity=77)
    sc.add(l, parent=o.id)
    t = SceneObject("Terrain", "terrain", P.plane())
    t.terrain = settings_for_preset("island", 9)
    sc.add(t)
    sc.environment.sun_elevation = 12.5
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "t.prism98")
        save_project(sc, path)
        sc2, _ = load_project(path)
    assert len(sc2.objects) == 3
    o2 = sc2.objects[o.id]
    assert np.allclose(o2.position, [1, 2, 3])
    assert sc2.materials[mat.id].name == "Gold"
    assert sc2.objects[l.id].parent == o.id and sc2.objects[l.id].light.intensity == 77
    assert sc2.objects[t.id].terrain.preset == "island"
    assert np.allclose(o2.mesh.vertices, o.mesh.vertices)
    assert sc2.environment.sun_elevation == 12.5


def test_import_export():
    from prism98.core.mesh_io import export_file, import_file
    m = P.torus()
    with tempfile.TemporaryDirectory() as d:
        for ext in (".obj", ".stl", ".ply", ".glb", ".gltf"):
            path = os.path.join(d, "x" + ext)
            export_file(path, [("Torus", m, mu.translation([0, 1, 0]), (1, 0, 0))])
            items = import_file(path)
            assert items and items[0][1].n_faces > 0, ext
            v = items[0][1].vertices
            assert abs(v[:, 1].mean() - 1.0) < 0.05, ext


def test_undo_document():
    from PySide6.QtCore import QCoreApplication
    app = QCoreApplication.instance() or QCoreApplication([])
    from prism98.app.document import Document
    from prism98.app import operations as ops
    doc = Document()
    ops.add_primitive(doc, "cube")
    ops.add_primitive(doc, "sphere")
    assert len(doc.scene.objects) == 2
    oid = doc.selection[0]
    doc.scene.objects[oid].position[0] = 5
    doc.commit("Move")
    doc.undo()
    assert doc.scene.objects[oid].position[0] == 0
    doc.redo()
    assert doc.scene.objects[oid].position[0] == 5
    doc.undo(); doc.undo()
    assert len(doc.scene.objects) == 1
    doc.redo()
    # edit mode extrude + readjust
    doc.select([oid])
    cube_id = [o.id for o in doc.scene.objects.values() if o.name == "Cube"][0]
    doc.select([cube_id])
    assert doc.enter_edit()
    doc.elem_mode = "face"
    top = int(np.argmax(doc.edit_obj.mesh.face_normals()[:, 1]))
    doc.elem_sel = {top}
    ops.extrude(doc, 1.0)
    h1 = doc.edit_obj.mesh.vertices[:, 1].max()
    doc.readjust({"distance": 3.0})
    h2 = doc.edit_obj.mesh.vertices[:, 1].max()
    assert abs(h2 - h1 - 2.0) < 1e-9
    doc.undo()
    assert doc.edit_obj.mesh.n_faces == 6
    # boolean through ops
    doc.exit_edit()
    ops.add_primitive(doc, "cylinder")
    cyl = doc.selection[0]
    doc.select([cube_id, cyl])
    ops.boolean_op(doc, "difference")
    assert cyl not in doc.scene.objects
    # group / ungroup
    ids = list(doc.scene.objects)
    doc.select(ids)
    ops.group_selected(doc)
    g = doc.selection[0]
    assert all(doc.scene.objects[i].parent == g for i in ids)
    ops.ungroup_selected(doc)
    assert g not in doc.scene.objects
    ops.duplicate_selected(doc)
    assert len(doc.scene.objects) == 2 * len(ids)
    ops.drop_to_ground(doc)


if __name__ == "__main__":
    import traceback
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("PASS", name)
            except Exception:
                fails += 1
                print("FAIL", name)
                traceback.print_exc()
    print("failures:", fails)
    sys.exit(1 if fails else 0)
