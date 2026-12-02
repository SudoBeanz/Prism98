"""Snapping engine tests (no GUI): corners, flush faces, centres, cylinder end faces,
rotated/scaled targets, disabled snapping, hysteresis and performance."""
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from prism98.core import mathutil as mu
from prism98.core.scene import Scene, SceneObject
from prism98.modeling import primitives as P
from prism98.app.snapping import SnapEngine, SnapSettings, result_matrix

UPP = 0.01          # world units per pixel -> 16 px = 0.16 units detection radius


def scene_with(*objs):
    sc = Scene()
    for o in objs:
        sc.add(o)
    return sc


def obj(name, mesh, pos=(0, 0, 0), rot=(0, 0, 0), scl=(1, 1, 1)):
    o = SceneObject(name, "mesh", mesh)
    o.position = np.array(pos, float)
    o.rotation = np.array(rot, float)
    o.scale = np.array(scl, float)
    return o


def solve(sc, moving, settings, delta=(0, 0, 0), handle="c", ray=None):
    e = SnapEngine()
    e.begin(sc, [moving.id])
    res = e.solve_move(np.array(delta, float), settings, UPP, handle, np.eye(3), ray)
    w = result_matrix(res) @ sc.world_matrix(moving.id)
    return res, w


def world_verts(o, w):
    return mu.transform_points(w, o.mesh.vertices)


def on(**kw):
    s = SnapSettings(enabled=True)
    for k, v in kw.items():
        setattr(s, k, v)
    return s


def test_cube_corner_to_corner():
    a = obj("A", P.cube(), (0, 1, 0))
    b = obj("B", P.cube(), (2.07, 1.05, 0.04))
    sc = scene_with(a, b)
    res, w = solve(sc, b, on(face=False, grid=False))
    assert res.kind == "vertex", res.kind
    assert np.allclose(w[:3, 3], [2, 1, 0], atol=1e-9), w[:3, 3]
    # some corner of B coincides exactly with a corner of A
    va, vb = world_verts(a, sc.world_matrix(a.id)), world_verts(b, w)
    assert np.min(np.linalg.norm(va[:, None] - vb[None], axis=2)) < 1e-9


def test_cube_flush_against_face():
    a = obj("A", P.cube(), (0, 1, 0))
    b = obj("B", P.cube(), (2.08, 1.5, 0.3))
    sc = scene_with(a, b)
    res, w = solve(sc, b, on(grid=False))
    assert res.kind == "face", res.kind
    assert np.allclose(w[:3, 3], [2.0, 1.5, 0.3], atol=1e-9), w[:3, 3]


def test_sphere_centres_align():
    a = obj("A", P.quad_sphere(), (0, 1, 0))
    b = obj("B", P.quad_sphere(), (0.07, 1.05, -0.03), scl=(1.3, 1.3, 1.3))
    sc = scene_with(a, b)
    res, w = solve(sc, b, on(grid=False))
    assert res.kind == "center", res.kind
    assert np.allclose(w[:3, 3], [0, 1, 0], atol=1e-9), w[:3, 3]


def test_vertex_to_sphere_centre():
    a = obj("A", P.uv_sphere(), (0, 0, 0), scl=(3, 3, 3))
    b = obj("B", P.cube(0.2), (0.15, 0.1, 0.1))   # a small cube whose corner sits near the sphere centre
    sc = scene_with(a, b)
    res, w = solve(sc, b, on(grid=False, face=False))
    assert res.kind == "center"
    vb = world_verts(b, w)
    assert np.min(np.linalg.norm(vb, axis=1)) < 1e-9 or np.allclose(w[:3, 3], 0, atol=1e-9)


def test_cylinder_end_face_to_surface():
    ground = obj("Ground", P.plane(20), (0, 0, 0))
    cyl = obj("Cyl", P.cylinder(), (0, 1.1, 0), rot=(12, 0, 8))     # tilted, slightly above
    sc = scene_with(ground, cyl)
    res, w = solve(sc, cyl, on(grid=False, vertex=False, center=False, align_to_normal=True))
    assert res.kind == "face", res.kind
    vb = world_verts(cyl, w)
    assert abs(vb[:, 1].min()) < 1e-6, vb[:, 1].min()
    axis = mu.normalize(w[:3, 1])
    assert abs(abs(axis[1]) - 1) < 1e-6, axis           # end face now flat on the ground


def test_rotated_scaled_target():
    a = obj("A", P.cube(), (1, 1, -2), rot=(0, 30, 0), scl=(2, 1, 0.5))
    wa = mu.compose(a.position, a.rotation, a.scale)
    corner = mu.transform_points(wa, np.array([[1.0, 1.0, 1.0]]))[0]
    b = obj("B", P.cube(0.5), corner + np.array([0.25 + 0.05, 0.25 + 0.04, 0.25 - 0.03]))
    sc = scene_with(a, b)
    res, w = solve(sc, b, on(grid=False, face=False, center=False))
    assert res.kind == "vertex"
    vb = world_verts(b, w)
    assert np.min(np.linalg.norm(vb - corner, axis=1)) < 1e-9


def test_disabled_is_unchanged():
    a = obj("A", P.cube(), (0, 1, 0))
    b = obj("B", P.cube(), (2.07, 1.05, 0.04))
    sc = scene_with(a, b)
    s = on()
    s.enabled = False
    res, w = solve(sc, b, s, delta=(0.013, 0, 0))
    assert res.kind is None and np.allclose(res.delta, [0.013, 0, 0])
    assert np.allclose(w[:3, 3], [2.083, 1.05, 0.04])


def test_grid_axes_and_constraint():
    a = obj("A", P.cube(), (0.3, 1, 0.3))
    sc = scene_with(a)
    s = on(grid_increment=0.5, grid_y=False)
    e = SnapEngine()
    e.begin(sc, [a.id])
    r = e.solve_move(np.array([0.33, 0.17, 0.1]), s, UPP, "c")
    assert r.kind == "grid"
    assert np.allclose(a.position + r.delta, [0.5, 1.17, 0.5])
    r = e.solve_move(np.array([0.33, 0.0, 0.0]), s, UPP, "x")       # X-axis drag only snaps X
    assert np.allclose(a.position + r.delta, [0.5, 1.0, 0.3])


def test_axis_constraint_kept_for_geometry_snaps():
    a = obj("A", P.cube(), (0, 1, 0))
    b = obj("B", P.cube(), (2.07, 1.05, 0.04))
    sc = scene_with(a, b)
    res, w = solve(sc, b, on(grid=False, face=False), handle="x")
    assert np.allclose(w[:3, 3], [2.0, 1.05, 0.04]), w[:3, 3]     # only X corrected


def test_surface_follow_sphere():
    a = obj("Ball", P.uv_sphere(2.0, 48, 24), (0, 0, 0))
    b = obj("Box", P.cube(0.4), (5, 5, 5))
    sc = scene_with(a, b)
    s = on(grid=False, vertex=False, center=False, face=False, edge=False, surface=True, surface_offset=0.1)
    d = mu.normalize(np.array([-1.0, -1.0, -0.4]))
    ray = (np.array([6.0, 6.0, 2.4]), d)
    res, w = solve(sc, b, s, ray=ray)
    assert res.kind == "surface"
    vb = world_verts(b, w)
    # lowest point (towards the sphere) floats exactly 'offset' above the curved surface
    gap = np.min(np.linalg.norm(vb, axis=1)) - 2.0
    assert -0.03 < gap < 0.13, gap


def test_hysteresis_keeps_target():
    a = obj("A", P.cube(), (0, 1, 0))
    b = obj("B", P.cube(), (2.07, 1.05, 0.04))
    sc = scene_with(a, b)
    s = on(grid=False, face=False)
    e = SnapEngine()
    e.begin(sc, [b.id])
    r1 = e.solve_move(np.zeros(3), s, UPP, "c")
    assert r1.kind == "vertex"
    # move a bit further than the detection radius (0.16): still locked thanks to hysteresis
    r2 = e.solve_move(np.array([0.13, 0.0, 0.0]), s, UPP, "c")
    assert r2.kind == "vertex" and np.allclose(b.position + r2.delta, [2, 1, 0])
    r3 = e.solve_move(np.array([0.6, 0.0, 0.0]), s, UPP, "c")
    assert r3.kind is None


def test_edge_snap():
    a = obj("A", P.cube(), (0, 1, 0))
    b = obj("B", P.cube(0.2), (1.12, 2.12, 0.3))     # small cube hovering near A's top-right edge
    sc = scene_with(a, b)
    res, w = solve(sc, b, on(grid=False, face=False, vertex=False, center=False, edge=True))
    assert res.kind == "edge"
    vb = world_verts(b, w)
    # some vertex now lies on the edge x=1, y=2
    assert np.min(np.abs(vb[:, 0] - 1) + np.abs(vb[:, 1] - 2)) < 1e-9


def test_performance_many_objects():
    from prism98.terrain.generator import settings_for_preset, generate_mesh
    objs = []
    rng = np.random.default_rng(1)
    for i in range(250):
        objs.append(obj(f"c{i}", P.cube() if i % 2 else P.quad_sphere(), rng.uniform(-40, 40, 3)))
    t = settings_for_preset("mountains", 3)
    t.resolution = 160
    objs.append(obj("terrain", generate_mesh(t)))
    mover = obj("mover", P.cube(), (0, 5, 0))
    sc = scene_with(*objs, mover)
    s = on(edge=True, surface=True)
    e = SnapEngine()
    t0 = time.perf_counter()
    e.begin(sc, [mover.id])
    t_begin = time.perf_counter() - t0
    t0 = time.perf_counter()
    n = 30
    for k in range(n):
        e.solve_move(np.array([k * 0.3, 0, 0]), s, UPP * 5, "c", np.eye(3),
                     (np.array([k * 0.3, 30.0, 0]), np.array([0, -1.0, 0])))
    per = (time.perf_counter() - t0) / n
    print(f"  begin {t_begin * 1000:.0f} ms, solve {per * 1000:.1f} ms/move")
    assert per < 0.05, per
    # second begin reuses cached target data
    t0 = time.perf_counter()
    e.begin(sc, [mover.id])
    assert time.perf_counter() - t0 < t_begin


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
