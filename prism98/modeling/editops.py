"""Geometry editing operations. Every function returns a *new* Mesh (plus a new
selection where useful) and never modifies its input."""
from __future__ import annotations

import numpy as np

from ..core.mesh import Mesh


class EditError(Exception):
    """Raised with a user-readable message when an operation cannot be applied."""


# ----------------------------------------------------------------- selection
def selected_vertices(mesh: Mesh, mode: str, sel) -> np.ndarray:
    sel = np.fromiter(sel, dtype=np.int64) if not isinstance(sel, np.ndarray) else sel
    if len(sel) == 0:
        return np.zeros(0, np.int64)
    if mode == "vertex":
        return np.unique(sel[sel < mesh.n_verts])
    if mode == "edge":
        edges, _ = mesh.edges()
        sel = sel[sel < len(edges)]
        return np.unique(edges[sel].ravel())
    # face
    sel = sel[sel < mesh.n_faces]
    mask = np.zeros(mesh.n_faces, bool)
    mask[sel] = True
    return np.unique(mesh.loops[mask[mesh.corner_face]])


def selection_from_vertices(mesh: Mesh, verts, mode: str) -> set:
    vmask = np.zeros(mesh.n_verts, bool)
    vmask[np.fromiter(verts, dtype=np.int64)] = True
    if mode == "vertex":
        return set(np.nonzero(vmask)[0].tolist())
    if mode == "edge":
        edges, _ = mesh.edges()
        return set(np.nonzero(vmask[edges[:, 0]] & vmask[edges[:, 1]])[0].tolist())
    allin = np.logical_and.reduceat(vmask[mesh.loops], mesh.starts[:-1]) if mesh.n_faces else np.zeros(0, bool)
    return set(np.nonzero(allin)[0].tolist())


def _face_mask(mesh: Mesh, faces) -> np.ndarray:
    m = np.zeros(mesh.n_faces, bool)
    idx = [f for f in faces if 0 <= f < mesh.n_faces]
    m[idx] = True
    return m


# -------------------------------------------------------------------- extrude
def extrude_faces(mesh: Mesh, faces, distance: float = 0.5):
    fmask = _face_mask(mesh, faces)
    if not fmask.any():
        raise EditError("Select one or more faces to extrude (Face mode, key 3).")
    edges, ce = mesh.edges()
    cf = mesh.corner_face
    sel_corner = fmask[cf]
    counts = np.bincount(ce[sel_corner], minlength=len(edges))
    v = mesh.vertices
    region_verts = np.unique(mesh.loops[sel_corner])
    # direction: area-weighted normal of selected faces around each vertex
    fnr = mesh.face_normals_raw()
    dirs = np.zeros_like(v)
    np.add.at(dirs, mesh.loops[sel_corner], fnr[cf[sel_corner]])
    ln = np.linalg.norm(dirs, axis=1)
    ln[ln < 1e-20] = 1
    dirs /= ln[:, None]
    # keep flat regions flat: scale by inverse cos with region normal
    region_n = fnr[fmask].sum(axis=0)
    if np.linalg.norm(region_n) > 1e-12:
        region_n /= np.linalg.norm(region_n)
    new_index = -np.ones(mesh.n_verts, np.int64)
    new_index[region_verts] = np.arange(len(region_verts)) + mesh.n_verts
    new_verts = v[region_verts] + dirs[region_verts] * distance
    verts = np.concatenate([v, new_verts])
    faces_l = mesh.faces()
    out_faces = []
    new_sel = []
    for fi, f in enumerate(faces_l):
        if fmask[fi]:
            new_sel.append(len(out_faces))
            out_faces.append([int(new_index[x]) for x in f])
        else:
            out_faces.append(f)
    nxt = mesh.corner_next
    for c in np.nonzero(sel_corner & (counts[ce] == 1))[0]:
        a = int(mesh.loops[c])
        b = int(mesh.loops[nxt[c]])
        out_faces.append([a, b, int(new_index[b]), int(new_index[a])])
    out = Mesh(verts, out_faces).compacted()
    # compaction may renumber faces? no - only vertices; faces keep order
    return out, set(new_sel)


# ---------------------------------------------------------------------- inset
def inset_faces(mesh: Mesh, faces, amount: float = 0.25, depth: float = 0.0):
    fmask = _face_mask(mesh, faces)
    if not fmask.any():
        raise EditError("Select one or more faces to inset (Face mode, key 3).")
    amount = float(np.clip(amount, 0.0, 0.99))
    v = mesh.vertices
    fn = mesh.face_normals()
    fc = mesh.face_centers()
    verts = [v]
    nv = mesh.n_verts
    out_faces = []
    new_sel = []
    extra = []
    for fi, f in enumerate(mesh.faces()):
        if not fmask[fi]:
            out_faces.append(f)
            continue
        pts = v[f]
        inner = pts + (fc[fi] - pts) * amount + fn[fi] * depth
        ids = list(range(nv, nv + len(f)))
        nv += len(f)
        extra.append(inner)
        new_sel.append(len(out_faces))
        out_faces.append(ids)
        k = len(f)
        for i in range(k):
            j = (i + 1) % k
            out_faces.append([f[i], f[j], ids[j], ids[i]])
    verts = np.concatenate([v] + extra)
    return Mesh(verts, out_faces), set(new_sel)


def bevel_faces(mesh: Mesh, faces, width: float = 0.2, height: float = 0.15):
    """Face bevel: inset the faces and push them outwards, producing chamfered borders."""
    return inset_faces(mesh, faces, amount=width, depth=height)


# ---------------------------------------------------------------- full bevel
def chamfer_mesh(mesh: Mesh, width: float = 0.1) -> Mesh:
    """Bevel every edge of a closed polygon mesh with a single flat segment."""
    if mesh.n_faces == 0:
        raise EditError("Mesh has no faces to bevel.")
    _, cnt = mesh.edge_faces()
    if (cnt != 2).any():
        raise EditError("Object bevel needs a closed (watertight) mesh. "
                        "For open meshes, select faces in Edit Mode and use Bevel Faces.")
    v = mesh.vertices
    loops = mesh.loops
    nxt = mesh.corner_next
    prv = mesh.corner_prev
    nl = len(loops)
    pv = v[loops]
    pn = v[loops[nxt]]
    pp = v[loops[prv]]
    d1 = pp - pv
    d2 = pn - pv
    l1 = np.linalg.norm(d1, axis=1)
    l2 = np.linalg.norm(d2, axis=1)
    u1 = d1 / np.maximum(l1, 1e-12)[:, None]
    u2 = d2 / np.maximum(l2, 1e-12)[:, None]
    cosang = np.clip(np.einsum("ij,ij->i", u1, u2), -0.999, 0.999)
    sinang = np.sqrt(1 - cosang ** 2)
    off = (u1 + u2) * (width / np.maximum(sinang, 0.05))[:, None]
    # clamp so corners never cross
    olen = np.linalg.norm(off, axis=1)
    lim = 0.45 * np.minimum(l1, l2)
    scale = np.where(olen > lim, lim / np.maximum(olen, 1e-12), 1.0)
    corner_pos = pv + off * scale[:, None]
    # one new vertex per corner
    faces = []
    for fi in range(mesh.n_faces):
        s, e = mesh.starts[fi], mesh.starts[fi + 1]
        faces.append(list(range(s, e)))
    # half-edge lookup: (a,b) -> corner c with loops[c]=a, loops[next[c]]=b
    half = {}
    lo = loops.tolist()
    nx = nxt.tolist()
    for c in range(nl):
        half[(lo[c], lo[nx[c]])] = c
    done_edges = set()
    for c in range(nl):
        a, b = lo[c], lo[nx[c]]
        key = (min(a, b), max(a, b))
        if key in done_edges:
            continue
        done_edges.add(key)
        c2 = half.get((b, a))
        if c2 is None:
            continue
        # corners: f1 at a = c, f1 at b = nx[c]; f2 at b = c2, f2 at a = nx[c2]
        faces.append([nx[c], c, nx[c2], c2])
    # vertex polygons
    pvl = prv.tolist()
    visited = np.zeros(nl, bool)
    vn = mesh.vertex_normals()
    for c in range(nl):
        if visited[c]:
            continue
        ring = []
        cur = c
        vtx = lo[c]
        ok = True
        while True:
            visited[cur] = True
            ring.append(cur)
            p = lo[pvl[cur]]
            nxt_c = half.get((vtx, p))
            if nxt_c is None:
                ok = False
                break
            if nxt_c == c:
                break
            if visited[nxt_c]:
                ok = False
                break
            cur = nxt_c
        if ok and len(ring) >= 3:
            poly = ring
            pts = corner_pos[poly]
            n = np.cross(pts[1] - pts[0], pts[2] - pts[0])
            nn = np.zeros(3)
            for i in range(len(pts)):
                nn += np.cross(pts[i], pts[(i + 1) % len(pts)])
            if np.dot(nn, vn[vtx]) < 0:
                poly = poly[::-1]
            faces.append(poly)
    return Mesh(corner_pos, faces).welded(1e-9)


# ------------------------------------------------------------------- loop cut
def _edge_lookup(mesh: Mesh):
    edges, _ = mesh.edges()
    n = mesh.n_verts + 1
    keys = edges[:, 0] * n + edges[:, 1]
    return {int(k): i for i, k in enumerate(keys)}, n


def edge_ring(mesh: Mesh, edge_index: int):
    """Walk the ring of quads crossing an edge.

    Returns (ring_faces, split) where split maps edge index -> start vertex
    (all start vertices lie on the same side of the loop)."""
    edges, _ = mesh.edges()
    if not (0 <= edge_index < len(edges)):
        raise EditError("Pick an edge for the loop cut.")
    ef, _ = mesh.edge_faces()
    faces = mesh.faces()
    lookup, n = _edge_lookup(mesh)

    def eidx(a, b):
        return lookup[min(a, b) * n + max(a, b)]

    a0, b0 = (int(x) for x in edges[edge_index])
    split = {edge_index: a0}
    ring = []
    ring_set = set()

    def walk(face):
        e = edge_index
        start = a0
        f = face
        while f >= 0:
            fv = faces[f]
            if len(fv) != 4 or f in ring_set:
                return
            ea, eb = (int(x) for x in edges[e])
            i = None
            for k in range(4):
                if {fv[k], fv[(k + 1) % 4]} == {ea, eb}:
                    i = k
                    break
            if i is None:
                return
            qa, qb, qc, qd = fv[i], fv[(i + 1) % 4], fv[(i + 2) % 4], fv[(i + 3) % 4]
            ring.append(f)
            ring_set.add(f)
            new_start = qd if start == qa else qc
            e2 = eidx(qc, qd)
            if e2 in split:
                return
            split[e2] = new_start
            pair = ef[e2]
            nf = int(pair[0]) if int(pair[0]) != f else int(pair[1])
            e, start, f = e2, new_start, nf
            if nf < 0:
                return

    walk(int(ef[edge_index][0]))
    if ef[edge_index][1] >= 0:
        walk(int(ef[edge_index][1]))
    return ring, split


def loop_cut(mesh: Mesh, edge_index: int, cuts: int = 1, position: float = 0.5):
    ring, split = edge_ring(mesh, edge_index)
    if not ring:
        raise EditError("Loop cut needs quads next to the chosen edge.")
    cuts = max(1, int(cuts))
    if cuts == 1:
        ts = [float(np.clip(position, 0.02, 0.98))]
    else:
        ts = [(k + 1) / (cuts + 1) for k in range(cuts)]
    edges, _ = mesh.edges()
    v = mesh.vertices
    new_pts = []
    nv = mesh.n_verts
    pts_on = {}  # (start, end) -> list of vertex ids ordered start->end
    for e, start in split.items():
        a, b = (int(x) for x in edges[e])
        end = b if start == a else a
        ids = []
        for t in ts:
            new_pts.append(v[start] + (v[end] - v[start]) * t)
            ids.append(nv)
            nv += 1
        pts_on[(start, end)] = ids
        pts_on[(end, start)] = ids[::-1]
    new_vids = set(range(mesh.n_verts, nv))
    ring_set = set(ring)
    out = []
    for fi, f in enumerate(mesh.faces()):
        if fi in ring_set:
            k = None
            for i in range(4):
                if (f[i], f[(i + 1) % 4]) in pts_on and (f[(i + 3) % 4], f[(i + 2) % 4]) in pts_on:
                    k = i
                    break
            if k is None:
                out.append(f)
                continue
            q0, q1, q2, q3 = f[k], f[(k + 1) % 4], f[(k + 2) % 4], f[(k + 3) % 4]
            c0 = [q0] + pts_on[(q0, q1)] + [q1]
            c1 = [q3] + pts_on[(q3, q2)] + [q2]
            for j in range(len(c0) - 1):
                out.append([c0[j], c0[j + 1], c1[j + 1], c1[j]])
        else:
            nf = []
            m = len(f)
            for i in range(m):
                nf.append(f[i])
                key = (f[i], f[(i + 1) % m])
                if key in pts_on:
                    nf.extend(pts_on[key])
            out.append(nf)
    verts = np.concatenate([v, np.array(new_pts)]) if new_pts else v.copy()
    return Mesh(verts, out), new_vids


def loop_preview_segments(mesh: Mesh, edge_index: int):
    """World-independent line segments showing where a loop cut would go."""
    try:
        ring, split = edge_ring(mesh, edge_index)
    except (EditError, KeyError):
        return np.zeros((0, 3))
    edges, _ = mesh.edges()
    v = mesh.vertices
    mids = {}
    for e in split:
        a, b = edges[e]
        mids[e] = (v[a] + v[b]) / 2
    lookup, n = _edge_lookup(mesh)
    faces = mesh.faces()
    segs = []
    for f in ring:
        fv = faces[f]
        es = []
        for i in range(4):
            a, b = fv[i], fv[(i + 1) % 4]
            e = lookup.get(min(a, b) * n + max(a, b))
            if e in mids:
                es.append(mids[e])
        if len(es) == 2:
            segs += es
    return np.array(segs) if segs else np.zeros((0, 3))


# ------------------------------------------------------------- Catmull-Clark
def catmull_clark(mesh: Mesh, levels: int = 1) -> Mesh:
    m = mesh
    for _ in range(max(1, int(levels))):
        m = _cc_once(m)
    return m


def _cc_once(mesh: Mesh) -> Mesh:
    if mesh.n_faces == 0:
        return mesh.copy()
    V = mesh.vertices
    nv = mesh.n_verts
    edges, ce = mesh.edges()
    ne = len(edges)
    ef, cnt = mesh.edge_faces()
    fp = mesh.face_centers()
    nf = mesh.n_faces
    mid = (V[edges[:, 0]] + V[edges[:, 1]]) / 2
    interior = cnt == 2
    epts = mid.copy()
    epts[interior] = (V[edges[interior, 0]] + V[edges[interior, 1]] + fp[ef[interior, 0]] + fp[ef[interior, 1]]) / 4
    # vertex points
    nfv = np.bincount(mesh.loops, minlength=nv).astype(np.float64)
    q = np.zeros_like(V)
    np.add.at(q, mesh.loops, fp[mesh.corner_face])
    necount = np.bincount(edges.ravel(), minlength=nv).astype(np.float64)
    r = np.zeros_like(V)
    np.add.at(r, edges[:, 0], mid)
    np.add.at(r, edges[:, 1], mid)
    newv = V.copy()
    ok = (nfv > 0) & (necount > 0)
    n = nfv[ok][:, None]
    newv[ok] = (q[ok] / n + 2 * r[ok] / necount[ok][:, None] + (n - 3) * V[ok]) / n
    # boundary vertices
    bmask_e = ~interior
    if bmask_e.any():
        be = edges[bmask_e]
        bsum = np.zeros_like(V)
        bcnt = np.zeros(nv)
        np.add.at(bsum, be[:, 0], V[be[:, 1]])
        np.add.at(bsum, be[:, 1], V[be[:, 0]])
        np.add.at(bcnt, be[:, 0], 1)
        np.add.at(bcnt, be[:, 1], 1)
        bv = bcnt > 0
        two = bcnt == 2
        newv[bv] = V[bv]
        newv[two] = 0.75 * V[two] + 0.125 * bsum[two]
    verts = np.concatenate([newv, epts, fp])
    c = np.arange(len(mesh.loops))
    quads = np.stack([
        mesh.loops,
        nv + ce,
        nv + ne + mesh.corner_face,
        nv + ce[mesh.corner_prev[c]],
    ], axis=1)
    return Mesh.from_quads(verts, quads)


# --------------------------------------------------------------- misc edits
def delete_elements(mesh: Mesh, mode: str, sel) -> Mesh:
    sel = set(sel)
    if not sel:
        raise EditError("Nothing selected to delete.")
    if mode == "face":
        fmask = _face_mask(mesh, sel)
    elif mode == "vertex":
        vmask = np.zeros(mesh.n_verts, bool)
        vmask[[i for i in sel if i < mesh.n_verts]] = True
        fmask = np.logical_or.reduceat(vmask[mesh.loops], mesh.starts[:-1])
    else:
        edges, ce = mesh.edges()
        emask = np.zeros(len(edges), bool)
        emask[[i for i in sel if i < len(edges)]] = True
        fmask = np.logical_or.reduceat(emask[ce], mesh.starts[:-1])
    keep = [f for i, f in enumerate(mesh.faces()) if not fmask[i]]
    return Mesh(mesh.vertices.copy(), keep).compacted()


def merge_vertices(mesh: Mesh, verts) -> Mesh:
    verts = sorted(set(int(x) for x in verts if 0 <= x < mesh.n_verts))
    if len(verts) < 2:
        raise EditError("Select at least two vertices to merge.")
    target = verts[0]
    v = mesh.vertices.copy()
    v[target] = mesh.vertices[verts].mean(axis=0)
    remap = np.arange(mesh.n_verts)
    remap[verts] = target
    faces = []
    for f in mesh.faces():
        nf = []
        for x in f:
            y = int(remap[x])
            if not nf or nf[-1] != y:
                nf.append(y)
        if len(nf) > 1 and nf[0] == nf[-1]:
            nf.pop()
        if len(nf) >= 3 and len(set(nf)) == len(nf):
            faces.append(nf)
    return Mesh(v, faces).compacted()


def make_face(mesh: Mesh, verts) -> Mesh:
    verts = sorted(set(int(x) for x in verts if 0 <= x < mesh.n_verts))
    if len(verts) < 3:
        raise EditError("Select at least three vertices to make a face.")
    pts = mesh.vertices[verts]
    c = pts.mean(axis=0)
    _, _, vt = np.linalg.svd(pts - c)
    n = vt[2]
    ax1 = vt[0]
    ax2 = np.cross(n, ax1)
    ang = np.arctan2((pts - c) @ ax2, (pts - c) @ ax1)
    order = [verts[i] for i in np.argsort(ang)]
    # face normal should point away from the mesh centre
    mc = mesh.vertices.mean(axis=0)
    if np.dot(n, c - mc) < 0:
        order = order[::-1]
    return Mesh(mesh.vertices.copy(), mesh.faces() + [order])


def flip_normals(mesh: Mesh, faces=None) -> Mesh:
    mask = None if faces is None else _face_mask(mesh, faces)
    return mesh.flipped(mask)


def recalculate_normals(mesh: Mesh) -> Mesh:
    """Make winding consistent across connected faces, then point outwards."""
    faces = mesh.faces()
    nfc = len(faces)
    if nfc == 0:
        return mesh.copy()
    edge_map = {}
    for fi, f in enumerate(faces):
        for i in range(len(f)):
            a, b = f[i], f[(i + 1) % len(f)]
            edge_map.setdefault((min(a, b), max(a, b)), []).append((fi, a, b))
    done = np.zeros(nfc, bool)
    for seed in range(nfc):
        if done[seed]:
            continue
        done[seed] = True
        stack = [seed]
        while stack:
            fi = stack.pop()
            f = faces[fi]
            for i in range(len(f)):
                a, b = f[i], f[(i + 1) % len(f)]
                for (gj, ga, gb) in edge_map[(min(a, b), max(a, b))]:
                    if gj == fi or done[gj]:
                        continue
                    g = faces[gj]
                    # find current direction of this edge in g
                    k = len(g)
                    same = any(g[t] == a and g[(t + 1) % k] == b for t in range(k))
                    if same:
                        faces[gj] = g[::-1]
                    done[gj] = True
                    stack.append(gj)
            # edge_map stale directions are fine: we re-check against faces[]
    out = Mesh(mesh.vertices.copy(), faces)
    if out.signed_volume() < 0:
        out = out.flipped()
    return out


def mirror_mesh(mesh: Mesh, axis: int) -> Mesh:
    v = mesh.vertices.copy()
    v[:, axis] *= -1
    return Mesh(v, loops=mesh.loops, starts=mesh.starts).flipped()


def move_vertices(mesh: Mesh, verts, delta) -> Mesh:
    v = mesh.vertices.copy()
    v[list(verts)] += delta
    return mesh.with_vertices(v)
