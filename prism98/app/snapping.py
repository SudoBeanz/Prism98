"""Geometry-aware snapping (grid, vertex, edge, face, centre, surface).

The engine works purely in world space on real mesh geometry and object
transforms, so it handles rotated and scaled objects. Per-object target data
(vertices in a KD-tree, edges, planar faces, centres, triangles) is cached by
(mesh identity, revision, world matrix), so it's rebuilt automatically when
objects move or their geometry changes, and reused otherwise.

Usage per drag:
    engine.begin(scene, moving_ids)                 # or begin_edit(...)
    result = engine.solve_move(delta, settings, upp, handle, axes, ray)
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict

import numpy as np

from ..core import mathutil as mu

SNAP_TYPES = ["center", "vertex", "edge", "face", "surface", "grid"]
SNAP_LABELS = {"vertex": "Vertex", "center": "Centre", "edge": "Edge", "face": "Face", "surface": "Surface",
               "grid": "Grid"}
SNAP_HELP = {
    "vertex": "Corners/vertices of the moving object lock onto vertices of other objects.",
    "center": "Object centres, origins and large-face centres (e.g. cylinder caps) become targets.",
    "edge": "Vertices slide onto nearby edges; parallel edges line up.",
    "face": "The object sits flush against nearby flat faces.",
    "surface": "The object follows the surface under the mouse (works on curved shapes).",
    "grid": "Positions jump to grid increments on the enabled axes.",
}


@dataclass
class SnapSettings:
    enabled: bool = False
    grid: bool = True
    vertex: bool = True
    edge: bool = False
    face: bool = True
    center: bool = True
    surface: bool = False
    rotation: bool = True
    scale: bool = False
    grid_increment: float = 1.0
    grid_x: bool = True
    grid_y: bool = True
    grid_z: bool = True
    rotation_increment: float = 15.0
    scale_increment: float = 0.1
    distance_px: float = 16.0
    surface_offset: float = 0.0
    align_to_normal: bool = False
    priority: list = field(default_factory=lambda: list(SNAP_TYPES))

    def type_on(self, kind):
        return bool(getattr(self, kind, False))

    def active_types(self):
        return [t for t in self.priority if self.type_on(t)]

    def to_json(self):
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, text):
        s = cls()
        try:
            d = json.loads(text) if text else {}
        except (TypeError, ValueError):
            d = {}
        for k, v in d.items():
            if hasattr(s, k):
                cur = getattr(s, k)
                try:
                    if isinstance(cur, bool):
                        v = bool(v)
                    elif isinstance(cur, float):
                        v = float(v)
                    elif isinstance(cur, list):
                        v = [x for x in v if x in SNAP_TYPES]
                        v += [x for x in SNAP_TYPES if x not in v]
                    setattr(s, k, v)
                except (TypeError, ValueError):
                    pass
        return s

    def summary(self):
        if not self.enabled:
            return "Snap off"
        parts = [SNAP_LABELS[t] + (f" {self.grid_increment:g}" if t == "grid" else "") for t in self.active_types()]
        if self.rotation:
            parts.append(f"Rot {self.rotation_increment:g}°")
        if self.scale:
            parts.append(f"Scale {self.scale_increment:g}")
        return "Snap: " + (", ".join(parts) if parts else "nothing enabled")


@dataclass
class SnapResult:
    kind: str | None = None             # winning snap type or None
    delta: np.ndarray | None = None      # final translation (world)
    rotation: np.ndarray | None = None   # optional 3x3 world rotation (face/surface alignment)
    pivot: np.ndarray | None = None      # rotation pivot (world, before translation)
    source: np.ndarray | None = None     # source point (after snapping)
    target: np.ndarray | None = None     # target point
    feature: dict = field(default_factory=dict)   # what to highlight
    label: str = ""
    approach: dict | None = None         # nearest candidate not yet in range (for preview)


# --------------------------------------------------------------------- data
class TargetData:
    """World-space snap features of one object."""

    def __init__(self, oid, verts, edges, centers, center_labels, faces, tris, tri_normals_fn, aabb):
        self.oid = oid
        self.verts = verts
        self.edges = edges
        self.centers = centers
        self.center_labels = center_labels
        self.faces = faces            # dict or None
        self.tris = tris              # (v0, v1, v2, tri_face) or None
        self.tri_normals_fn = tri_normals_fn
        self.lo, self.hi = aabb
        self.tree = None
        if verts is not None and len(verts) > 48:
            try:
                from scipy.spatial import cKDTree
                self.tree = cKDTree(verts)
            except Exception:   # pragma: no cover
                self.tree = None
        self.edge_mid = None
        self.edge_half = 0.0
        if edges is not None and len(edges):
            a, b = verts[edges[:, 0]], verts[edges[:, 1]]
            self.edge_mid = (a + b) / 2
            self.edge_half = float(np.max(np.linalg.norm(b - a, axis=1)) / 2)


def _planar_faces(mesh, world, max_faces=60000):
    """Planar faces of a mesh in world space."""
    if mesh.n_faces == 0 or mesh.n_faces > max_faces:
        return None
    v = mu.transform_points(world, mesh.vertices)
    from ..core.mesh import Mesh
    m = Mesh(v, loops=mesh.loops, starts=mesh.starts)
    if np.linalg.det(world[:3, :3]) < 0:
        m = m.flipped()
    n = m.face_normals()
    c = m.face_centers()
    area = np.linalg.norm(m.face_normals_raw(), axis=1) / 2
    dev = np.abs(np.einsum("ij,ij->i", v[m.loops] - c[m.corner_face], n[m.corner_face]))
    maxdev = np.maximum.reduceat(dev, m.starts[:-1])
    size = np.sqrt(np.maximum(area, 1e-12))
    planar = (maxdev <= 1e-3 * np.maximum(size, 1e-3)) & (area > 1e-10)
    rad = np.zeros(m.n_faces)
    dist = np.linalg.norm(v[m.loops] - c[m.corner_face], axis=1)
    rad = np.maximum.reduceat(dist, m.starts[:-1])
    return {"normals": n, "centers": c, "d": np.einsum("ij,ij->i", n, c), "area": area, "planar": planar,
            "radius": rad, "loops": m.loops, "starts": m.starts, "verts": v}


def build_target(scene, obj, exclude_verts=None):
    w = scene.world_matrix(obj.id)
    origin = w[:3, 3].copy()
    if not obj.is_renderable_mesh or obj.mesh.n_verts == 0:
        return TargetData(obj.id, None, None, origin[None], ["Origin"], None, None, None,
                          (origin - 1e-3, origin + 1e-3))
    mesh = obj.mesh
    verts = mu.transform_points(w, mesh.vertices)
    edges, _ = mesh.edges()
    faces = _planar_faces(mesh, w)
    lo_l, hi_l = mesh.bounds()
    centers = [mu.transform_points(w, ((lo_l + hi_l) / 2)[None])[0], origin]
    labels = ["Centre", "Origin"]
    if faces is not None:
        total = faces["area"].sum()
        big = np.nonzero(faces["planar"] & (faces["area"] >= 0.04 * total) &
                         (np.diff(faces["starts"]) >= 3))[0][:64]
        for f in big:
            centers.append(faces["centers"][f])
            labels.append("Face centre")
    tris_idx, tri_face = mesh.triangles()
    tris = (verts[tris_idx[:, 0]], verts[tris_idx[:, 1]], verts[tris_idx[:, 2]], tri_face, tris_idx)
    vn_local = mesh.vertex_normals()
    nm = mu.normal_matrix(w)

    def normals_fn():
        vn = vn_local @ nm.T
        ln = np.linalg.norm(vn, axis=1)
        ln[ln < 1e-12] = 1
        return vn / ln[:, None]

    if exclude_verts is not None and len(exclude_verts):
        # edit mode: the object's own unselected vertices/edges are targets
        from scipy.spatial import cKDTree
        keep = np.ones(len(verts), bool)
        keep[exclude_verts] = False
        idx = np.nonzero(keep)[0]
        kept_edges = edges[keep[edges[:, 0]] & keep[edges[:, 1]]]
        box = (verts[idx].min(axis=0), verts[idx].max(axis=0)) if len(idx) else (origin, origin)
        td = TargetData(obj.id, None, None, np.array(centers[:2]), ["Centre", "Origin"], None, None, None, box)
        td.verts = verts
        td.edges = kept_edges
        td.tree = cKDTree(verts[idx]) if len(idx) else None
        td.tree_index = idx
        if len(kept_edges):
            a, b = verts[kept_edges[:, 0]], verts[kept_edges[:, 1]]
            td.edge_mid = (a + b) / 2
            td.edge_half = float(np.max(np.linalg.norm(b - a, axis=1)) / 2)
        return td
    td = TargetData(obj.id, verts, edges, np.array(centers), labels, faces, tris, normals_fn,
                    (verts.min(axis=0), verts.max(axis=0)))
    return td


def _source_points(mesh, max_points=2500):
    """Representative vertices of a moving mesh (the convex hull for large meshes)."""
    v = mesh.vertices
    if len(v) <= max_points:
        return np.arange(len(v))
    try:
        from scipy.spatial import ConvexHull
        idx = ConvexHull(v).vertices
        if len(idx) > max_points:
            idx = idx[np.linspace(0, len(idx) - 1, max_points).astype(int)]
        return idx
    except Exception:
        return np.linspace(0, len(v) - 1, max_points).astype(int)


def _closest_on_segments(p, a, b):
    ab = b - a
    t = np.clip(np.einsum("ij,ij->i", p - a, ab) / np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-18), 0, 1)
    return a + ab * t[:, None], t


def _rotation_between(a, b):
    a = mu.normalize(a)
    b = mu.normalize(b)
    c = float(np.clip(np.dot(a, b), -1, 1))
    if c > 0.999999:
        return np.eye(3)
    if c < -0.999999:
        axis = np.cross(a, [1, 0, 0])
        if np.linalg.norm(axis) < 1e-6:
            axis = np.cross(a, [0, 1, 0])
        return mu.axis_angle3(axis, np.pi)
    return mu.axis_angle3(np.cross(a, b), np.arccos(c))


def _aabb_overlap(lo1, hi1, lo2, hi2, pad):
    return bool(np.all(lo1 - pad <= hi2) and np.all(lo2 - pad <= hi1))


def _ray_aabb(o, d, lo, hi):
    inv = 1.0 / np.where(np.abs(d) < 1e-12, 1e-12, d)
    t1 = (lo - o) * inv
    t2 = (hi - o) * inv
    return np.max(np.minimum(t1, t2)) <= np.min(np.maximum(t1, t2)) and np.min(np.maximum(t1, t2)) >= 0


# ------------------------------------------------------------------- engine
class SnapEngine:
    def __init__(self):
        self._cache: dict = {}
        self.targets: list[TargetData] = []
        self.locked = None
        self.mode = "object"
        self.src = None

    # ----- setup
    def _target_for(self, scene, obj):
        w = scene.world_matrix(obj.id)
        mesh = obj.mesh if obj.is_renderable_mesh else None
        key = (obj.id, mesh.uid if mesh is not None else None, mesh.revision if mesh is not None else None,
               w.tobytes())
        td = self._cache.get(obj.id)
        if td is None or td[0] != key:
            td = (key, build_target(scene, obj))
            self._cache[obj.id] = td
        return td[1]

    def begin(self, scene, moving_ids):
        """Prepare for moving whole objects."""
        self.mode = "object"
        self.locked = None
        moving = set(moving_ids)
        for i in list(moving):
            moving.update(d.id for d in scene.descendants(i))
        live = set(scene.objects)
        for k in list(self._cache):
            if k not in live:
                self._cache.pop(k)
        self.targets = []
        for oid in scene.order:
            if oid in moving or not scene.is_visible(oid):
                continue
            o = scene.objects[oid]
            if o.kind == "camera" or o.kind == "light":
                continue
            self.targets.append(self._target_for(scene, o))
        pts, centers, normals, fcenters = [], [], [], []
        for oid in moving_ids:
            o = scene.objects[oid]
            w = scene.world_matrix(oid)
            centers.append(w[:3, 3].copy())
            for sub in [o] + scene.descendants(oid):
                if not sub.is_renderable_mesh or sub.mesh.n_verts == 0:
                    continue
                ws = scene.world_matrix(sub.id)
                idx = _source_points(sub.mesh)
                pts.append(mu.transform_points(ws, sub.mesh.vertices[idx]))
                lo, hi = sub.mesh.bounds()
                centers.append(mu.transform_points(ws, ((lo + hi) / 2)[None])[0])
                pf = _planar_faces(sub.mesh, ws)
                if pf is not None:
                    big = pf["planar"] & (pf["area"] >= 0.04 * pf["area"].sum())
                    normals.append(pf["normals"][big])
                    fcenters.append(pf["centers"][big])
        pts = np.concatenate(pts) if pts else np.array(centers)
        self.src = {
            "pts": pts, "centers": np.array(centers),
            "center": (pts.min(axis=0) + pts.max(axis=0)) / 2,
            "radius": float(np.linalg.norm(pts.max(axis=0) - pts.min(axis=0)) / 2),
            "face_normals": np.concatenate(normals) if normals else np.zeros((0, 3)),
            "face_centers": np.concatenate(fcenters) if fcenters else np.zeros((0, 3)),
            "up": mu.normalize(scene.world_matrix(moving_ids[-1])[:3, 1]) if moving_ids else np.array([0, 1, 0.]),
        }

    def begin_edit(self, scene, obj, sel_verts):
        """Prepare for moving selected vertices of an object in edit mode."""
        self.mode = "edit"
        self.locked = None
        self.targets = []
        for oid in scene.order:
            o = scene.objects[oid]
            if oid == obj.id or not scene.is_visible(oid) or o.kind in ("camera", "light"):
                continue
            self.targets.append(self._target_for(scene, o))
        own = build_target(scene, obj, exclude_verts=np.asarray(sel_verts))
        self.targets.append(own)
        w = scene.world_matrix(obj.id)
        pts = mu.transform_points(w, obj.mesh.vertices[sel_verts])
        self.src = {"pts": pts, "centers": pts.mean(axis=0)[None], "center": pts.mean(axis=0),
                    "radius": float(np.linalg.norm(pts.max(axis=0) - pts.min(axis=0)) / 2),
                    "face_normals": np.zeros((0, 3)), "face_centers": np.zeros((0, 3)), "up": np.array([0, 1, 0.])}

    # ----- solving
    def solve_move(self, delta, s: SnapSettings, upp: float, handle="c", axes=None, ray=None,
                   force_grid=False) -> SnapResult:
        """delta: proposed (constrained) translation. Returns the snapped result."""
        delta = np.asarray(delta, dtype=float)
        res = SnapResult(delta=delta.copy())
        if self.src is None or (not s.enabled and not force_grid):
            return res
        axes = np.eye(3) if axes is None else np.asarray(axes)
        free = handle == "c"
        r = max(s.distance_px, 1.0) * max(upp, 1e-9)
        R = r * 2.5
        cands = []
        if s.enabled:
            src_pts = self.src["pts"] + delta
            src_c = self.src["centers"] + delta
            slo = np.minimum(src_pts.min(axis=0), src_c.min(axis=0))
            shi = np.maximum(src_pts.max(axis=0), src_c.max(axis=0))
            near = [t for t in self.targets if _aabb_overlap(slo, shi, t.lo, t.hi, R)]
            types = s.active_types()
            if "vertex" in types:
                cands += self._vertex_cands(near, src_pts, R)
            if "center" in types:
                cands += self._center_cands(self.targets, np.concatenate([src_c, src_pts]), R, slo, shi)
            if "edge" in types:
                cands += self._edge_cands(near, src_pts, R)
            if "face" in types and self.mode == "object":
                cands += self._face_cands(near, delta, R, s, free)
            if "surface" in types and self.mode == "object" and free and ray is not None:
                c = self._surface_cand(ray, s, r)
                if c is not None:
                    cands.append(c)
        rank = {t: i for i, t in enumerate(s.priority)}
        best, best_eff = None, np.inf
        approach, approach_d = None, np.inf
        for c in cands:
            locked = self.locked is not None and c["key"] == self.locked
            limit = r * (1.5 if locked else 1.0)
            score = c["dist"] / r if c["kind"] != "surface" else 0.5
            if c["dist"] <= limit:
                eff = score + 0.3 * rank.get(c["kind"], 9) - (0.25 if locked else 0.0)
                if eff < best_eff:
                    best, best_eff = c, eff
            elif c["dist"] < approach_d:
                approach, approach_d = c, c["dist"]
        if best is not None:
            corr = best["corr"]
            if best.get("absolute"):
                new_delta = corr
            else:
                new_delta = delta + corr
            if not free:
                # keep the user's axis/plane constraint
                diff = new_delta - delta
                if handle in ("x", "y", "z"):
                    a = axes["xyz".index(handle)]
                    diff = a * np.dot(diff, a)
                else:
                    k = [c for c in "xyz" if c not in handle][0]
                    n = axes["xyz".index(k)]
                    diff = diff - n * np.dot(diff, n)
                new_delta = delta + diff
            self.locked = best["key"]
            res.kind = best["kind"]
            res.delta = new_delta
            res.source = best["src"] + (new_delta - delta) if not best.get("absolute") else best["src"]
            res.target = best["tgt"]
            res.feature = dict(best.get("feature", {}))
            if not best.get("absolute"):
                res.feature["from"] = best["src"]          # where the source was before snapping
            res.label = best.get("label", SNAP_LABELS[best["kind"]])
            if free and best.get("rotation") is not None:
                res.rotation = best["rotation"]
                res.pivot = best["pivot"]
            return res
        self.locked = None
        if approach is not None and approach["kind"] != "surface":
            res.approach = {"kind": approach["kind"], "src": approach["src"], "tgt": approach["tgt"],
                            "feature": approach.get("feature", {})}
        if (s.enabled and s.grid) or force_grid:
            res.delta = self._grid(delta, s, handle, axes)
            if not np.allclose(res.delta, delta):
                res.kind = "grid"
                res.label = f"Grid {s.grid_increment:g}"
                res.target = self.src["centers"][0] + res.delta
        return res

    def _grid(self, delta, s, handle, axes):
        g = max(float(s.grid_increment), 1e-6)
        origin = self.src.get("grid_origin", self.src["centers"][0])
        on = np.array([s.grid_x, s.grid_y, s.grid_z])
        if handle in ("x", "y", "z"):
            moved = np.zeros(3, bool)
            moved["xyz".index(handle)] = True
        elif handle != "c":
            moved = np.array([c in handle for c in "xyz"])
        else:
            moved = np.ones(3, bool)
        if np.allclose(axes, np.eye(3)):
            target = origin + delta
            mask = moved & on
            target = np.where(mask, np.round(target / g) * g, target)
            return target - origin
        # local axes: snap the distance moved along each gizmo axis
        local = axes @ delta
        local = np.where(moved & on, np.round(local / g) * g, local)
        return axes.T @ local

    def _vertex_cands(self, targets, src_pts, R):
        out = []
        for t in targets:
            if t.verts is None:
                continue
            if t.tree is None and hasattr(t, "tree_index"):
                continue
            if t.tree is not None:
                d, i = t.tree.query(src_pts, k=1, distance_upper_bound=R)
                ok = np.isfinite(d)
                if not ok.any():
                    continue
                k = int(np.argmin(np.where(ok, d, np.inf)))
                ti = int(i[k])
                if hasattr(t, "tree_index"):
                    ti = int(t.tree_index[ti])
                dist = float(d[k])
            else:
                valid = np.isfinite(t.verts[:, 0])
                if not valid.any():
                    continue
                dm = np.linalg.norm(src_pts[:, None, :] - t.verts[None, valid, :], axis=2)
                k, j = np.unravel_index(np.argmin(dm), dm.shape)
                dist = float(dm[k, j])
                if dist > R:
                    continue
                ti = int(np.nonzero(valid)[0][j])
            tp = t.verts[ti]
            sp = src_pts[k]
            out.append({"kind": "vertex", "dist": dist, "corr": tp - sp, "src": sp, "tgt": tp,
                        "key": ("vertex", t.oid, ti), "feature": {"point": tp}, "label": "Vertex"})
        return out

    def _center_cands(self, targets, src_pts, R, slo, shi):
        out = []
        for t in targets:
            if t.centers is None or not len(t.centers):
                continue
            if not _aabb_overlap(slo, shi, t.centers.min(axis=0), t.centers.max(axis=0), R):
                continue
            dm = np.linalg.norm(src_pts[:, None, :] - t.centers[None, :, :], axis=2)
            k, j = np.unravel_index(np.argmin(dm), dm.shape)
            dist = float(dm[k, j])
            if dist > R:
                continue
            tp = t.centers[j]
            out.append({"kind": "center", "dist": dist, "corr": tp - src_pts[k], "src": src_pts[k], "tgt": tp,
                        "key": ("center", t.oid, int(j)), "feature": {"point": tp},
                        "label": t.center_labels[j] if j < len(t.center_labels) else "Centre"})
        return out

    def _edge_cands(self, targets, src_pts, R):
        out = []
        for t in targets:
            if t.edge_mid is None or t.verts is None:
                continue
            mid = t.edge_mid
            slo, shi = src_pts.min(axis=0) - R - t.edge_half, src_pts.max(axis=0) + R + t.edge_half
            emask = np.all((mid >= slo) & (mid <= shi), axis=1)
            if not emask.any():
                continue
            eidx = np.nonzero(emask)[0]
            if len(eidx) > 6000:
                eidx = eidx[:6000]
            a = t.verts[t.edges[eidx, 0]]
            b = t.verts[t.edges[eidx, 1]]
            pts = src_pts
            if len(pts) > 400:
                pts = pts[np.linspace(0, len(pts) - 1, 400).astype(int)]
            best = (np.inf, None)
            chunk = max(1, 400000 // max(len(eidx), 1))
            for s0 in range(0, len(pts), chunk):
                P = pts[s0:s0 + chunk]
                ab = b - a
                denom = np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-18)
                tt = np.clip(np.einsum("pij,ij->pi", P[:, None, :] - a[None], ab) / denom, 0.02, 0.98)
                cp = a[None] + ab[None] * tt[..., None]
                dd = np.linalg.norm(P[:, None, :] - cp, axis=2)
                dd = np.where(np.isfinite(dd), dd, np.inf)
                k = np.unravel_index(np.argmin(dd), dd.shape)
                if dd[k] < best[0]:
                    best = (float(dd[k]), (s0 + k[0], k[1], cp[k]))
            if best[1] is None or best[0] > R:
                continue
            si, ej, cpt = best[1]
            sp = pts[si]
            e = eidx[ej]
            out.append({"kind": "edge", "dist": best[0], "corr": cpt - sp, "src": sp, "tgt": cpt,
                        "key": ("edge", t.oid, int(e)),
                        "feature": {"segment": (t.verts[t.edges[e, 0]], t.verts[t.edges[e, 1]])}, "label": "Edge"})
        return out

    def _align_rotation(self, n, s):
        """Rotation turning the moving object's best flat face (or up axis) to face -n."""
        fn = self.src["face_normals"]
        if len(fn):
            k = int(np.argmin(fn @ n))
            if float(fn[k] @ n) < -0.7:
                return _rotation_between(fn[k], -n)
            return None
        return _rotation_between(-self.src["up"], -n)

    def _face_cands(self, targets, delta, R, s, free):
        out = []
        base_pts = self.src["pts"]
        center0 = self.src["center"]
        rad = self.src["radius"]
        for t in targets:
            f = t.faces
            if f is None:
                continue
            c = center0 + delta
            dc = np.linalg.norm(f["centers"] - c, axis=1)
            cand = np.nonzero(f["planar"] & (dc <= rad + f["radius"] + R))[0]
            if not len(cand):
                continue
            N = f["normals"][cand]
            D = f["d"][cand]
            outside = (c @ N.T - D) >= -1e-6          # object centre must be on the outer side
            cand, N, D = cand[outside], N[outside], D[outside]
            if not len(cand):
                continue
            align = free and s.align_to_normal
            if align:
                # rotation depends on each face normal: only examine the closest planes
                order = np.argsort(np.abs(c @ N.T - D))[:24]
            else:
                gaps = ((base_pts + delta) @ N.T - D).min(axis=0)     # vectorised support distance
                order = np.nonzero(np.abs(gaps) <= R)[0]
                order = order[np.argsort(np.abs(gaps[order]))][:48]
            for j in order:
                fi = cand[j]
                n = N[j]
                d = D[j]
                rot = None
                pts = base_pts
                if align:
                    rot = self._align_rotation(n, s)
                    if rot is not None:
                        pts = (base_pts - center0) @ rot.T + center0
                p = pts + delta
                sd = p @ n - d
                gap = float(sd.min())
                if gap > R or gap < -R:
                    continue
                # in-plane overlap test
                u = mu.normalize(np.cross(n, [0, 1, 0] if abs(n[1]) < 0.9 else [1, 0, 0]))
                v = np.cross(n, u)
                fl = f["loops"][f["starts"][fi]:f["starts"][fi + 1]]
                fv = f["verts"][fl]
                pu, pv = p @ u, p @ v
                fu, fvv = fv @ u, fv @ v
                tol = R * 0.25
                if pu.max() < fu.min() - tol or pu.min() > fu.max() + tol or \
                        pv.max() < fvv.min() - tol or pv.min() > fvv.max() + tol:
                    continue
                k = int(np.argmin(sd))
                contact = p[k]
                tgt = contact - n * gap
                corr = -n * gap
                out.append({"kind": "face", "dist": abs(gap), "corr": corr, "src": contact, "tgt": tgt,
                            "key": ("face", t.oid, int(fi)), "feature": {"polygon": fv, "normal": n},
                            "label": "Face (flush)" + (" + aligned" if rot is not None and not np.allclose(rot, np.eye(3)) else ""),
                            "rotation": rot, "pivot": center0.copy()})
        out.sort(key=lambda c: c["dist"])
        return out[:4]

    def raycast(self, origin, direction):
        best = None
        for t in self.targets:
            if t.tris is None or not _ray_aabb(origin, direction, t.lo - 1e-4, t.hi + 1e-4):
                continue
            v0, v1, v2, tri_face, tri_idx = t.tris
            dist = mu.ray_triangles(origin, direction, v0, v1, v2)
            if not len(dist):
                continue
            k = int(np.argmin(dist))
            if not np.isfinite(dist[k]):
                continue
            if best is None or dist[k] < best[0]:
                best = (float(dist[k]), t, k)
        if best is None:
            return None
        dist, t, k = best
        p = origin + direction * dist
        v0, v1, v2, tri_face, tri_idx = t.tris
        # smooth normal via barycentric interpolation of vertex normals
        e1, e2 = v1[k] - v0[k], v2[k] - v0[k]
        fn = mu.normalize(np.cross(e1, e2))
        vn = t.tri_normals_fn()
        a, b, c = tri_idx[k]
        area = np.linalg.norm(np.cross(e1, e2))
        if area > 1e-14:
            w1 = np.linalg.norm(np.cross(p - v0[k], e2)) / area
            w2 = np.linalg.norm(np.cross(e1, p - v0[k])) / area
            n = mu.normalize(vn[a] * (1 - w1 - w2) + vn[b] * w1 + vn[c] * w2)
            if np.dot(n, fn) < 0.3:
                n = fn
        else:
            n = fn
        if np.dot(n, direction) > 0:
            n = -n
        return p, n, t, int(tri_face[k])

    def _surface_cand(self, ray, s, r):
        hit = self.raycast(*ray)
        if hit is None:
            return None
        p, n, t, face = hit
        center0 = self.src["center"]
        pts = self.src["pts"]
        rot = None
        if s.align_to_normal:
            rot = _rotation_between(self.src["up"], n)
            pts = (pts - center0) @ rot.T + center0
        k = int(np.argmin((pts - center0) @ n))
        contact = pts[k]
        new_center = p + n * (float((center0 - contact) @ n) + s.surface_offset)
        delta_abs = new_center - center0
        return {"kind": "surface", "dist": 0.0, "corr": delta_abs, "absolute": True, "src": contact + delta_abs,
                "tgt": p, "key": ("surface", t.oid), "feature": {"point": p, "normal": n},
                "label": "Surface", "rotation": rot, "pivot": center0.copy()}


def result_matrix(res: SnapResult) -> np.ndarray:
    """World-space 4x4 transform to pre-multiply onto the starting world matrices."""
    m = np.eye(4)
    if res.rotation is not None and res.pivot is not None:
        r = np.eye(4)
        r[:3, :3] = res.rotation
        m = mu.translation(res.pivot) @ r @ mu.translation(-res.pivot)
    d = res.delta if res.delta is not None else np.zeros(3)
    return mu.translation(d) @ m


def snap_angle(deg, inc):
    inc = max(float(inc), 1e-6)
    return round(deg / inc) * inc


def snap_scale(v, inc):
    inc = max(float(inc), 1e-6)
    return np.round(np.asarray(v) / inc) * inc
