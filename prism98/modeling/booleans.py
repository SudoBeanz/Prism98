"""Boolean operations via trimesh + manifold3d."""
from __future__ import annotations

import numpy as np

from ..core.mesh import Mesh
from .editops import EditError


def boolean(a: Mesh, b: Mesh, op: str) -> Mesh:
    """Combine two meshes that are already in the same coordinate space.

    op: 'union' | 'difference' | 'intersection'
    """
    import trimesh

    ta = a.to_trimesh()
    tb = b.to_trimesh()
    for name, t in (("first", ta), ("second", tb)):
        trimesh.repair.fix_normals(t)
        if not t.is_volume:
            t.merge_vertices()
            if not t.is_volume:
                raise EditError(f"The {name} object is not a closed solid, so a boolean can't be computed. "
                                "Booleans need watertight meshes (planes and circles are open).")
    try:
        if op == "union":
            res = trimesh.boolean.union([ta, tb], engine="manifold")
        elif op == "difference":
            res = trimesh.boolean.difference([ta, tb], engine="manifold")
        elif op == "intersection":
            res = trimesh.boolean.intersection([ta, tb], engine="manifold")
        else:
            raise ValueError(op)
    except Exception as exc:  # pragma: no cover - engine failure
        raise EditError(f"Boolean failed: {exc}") from exc
    if res is None or len(res.faces) == 0:
        raise EditError("The boolean produced an empty result (the objects may not overlap).")
    out = Mesh.from_trimesh(res)
    return _merge_coplanar(out)


def _merge_coplanar(mesh: Mesh) -> Mesh:
    """Merge adjacent coplanar triangles into quads where possible (cleaner edit mode)."""
    tris = mesh.faces()
    if len(tris) > 20000:
        return mesh
    fn = mesh.face_normals()
    edges, ce = mesh.edges()
    ef, cnt = mesh.edge_faces()
    used = np.zeros(len(tris), bool)
    out = []
    # candidate pairs sorted by longest shared edge first (diagonals)
    v = mesh.vertices
    elen = np.linalg.norm(v[edges[:, 0]] - v[edges[:, 1]], axis=1)
    order = np.argsort(-elen)
    for e in order:
        if cnt[e] != 2:
            continue
        f1, f2 = ef[e]
        if used[f1] or used[f2] or len(tris[f1]) != 3 or len(tris[f2]) != 3:
            continue
        if np.dot(fn[f1], fn[f2]) < 0.99999:
            continue
        a, b = edges[e]
        t1, t2 = tris[f1], tris[f2]
        # build quad: t1 rotated so shared edge is last
        k = [i for i in range(3) if t1[i] not in (a, b)][0]
        t1r = t1[k:] + t1[:k]          # [x, p, q] where (p,q) is shared edge
        x = [w for w in t2 if w not in (a, b)][0]
        quad = [t1r[0], t1r[1], x, t1r[2]]
        # convexity check
        p = v[quad]
        n = fn[f1]
        conv = True
        for i in range(4):
            c = np.cross(p[(i + 1) % 4] - p[i], p[(i + 2) % 4] - p[(i + 1) % 4])
            if np.dot(c, n) <= 1e-12:
                conv = False
                break
        if not conv:
            continue
        used[f1] = used[f2] = True
        out.append(quad)
    for i, t in enumerate(tris):
        if not used[i]:
            out.append(t)
    return Mesh(mesh.vertices.copy(), out)
