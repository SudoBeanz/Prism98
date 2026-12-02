"""Polygon mesh data structure.

Faces are stored in CSR form: ``loops`` is a flat array of vertex indices and
``starts`` (length F+1) marks where each face begins. Faces can be triangles,
quads or n-gons. Meshes are treated as *immutable values* by the rest of the
application: operations return new meshes. The only exception is interactive
dragging in edit mode, which works on a private copy and calls ``touch()``.
"""
from __future__ import annotations

import itertools
import numpy as np

_uid_counter = itertools.count(1)


class Mesh:
    __slots__ = ("vertices", "loops", "starts", "uid", "revision", "_cache")

    def __init__(self, vertices, faces=None, loops=None, starts=None):
        self.vertices = np.ascontiguousarray(np.asarray(vertices, dtype=np.float64).reshape(-1, 3))
        if faces is not None:
            faces = [list(f) for f in faces]
            counts = np.fromiter((len(f) for f in faces), dtype=np.int64, count=len(faces))
            loops = np.fromiter(itertools.chain.from_iterable(faces), dtype=np.int64, count=int(counts.sum()))
            starts = np.zeros(len(faces) + 1, dtype=np.int64)
            starts[1:] = np.cumsum(counts)
        if loops is None:
            loops = np.zeros(0, dtype=np.int64)
            starts = np.zeros(1, dtype=np.int64)
        self.loops = np.ascontiguousarray(loops, dtype=np.int64)
        self.starts = np.ascontiguousarray(starts, dtype=np.int64)
        self.uid = next(_uid_counter)
        self.revision = 0
        self._cache = {}

    # ------------------------------------------------------------------ basics
    @classmethod
    def from_triangles(cls, vertices, tris) -> "Mesh":
        tris = np.asarray(tris, dtype=np.int64).reshape(-1, 3)
        starts = np.arange(0, 3 * len(tris) + 1, 3, dtype=np.int64)
        return cls(vertices, loops=tris.reshape(-1), starts=starts)

    @classmethod
    def from_quads(cls, vertices, quads) -> "Mesh":
        quads = np.asarray(quads, dtype=np.int64).reshape(-1, 4)
        starts = np.arange(0, 4 * len(quads) + 1, 4, dtype=np.int64)
        return cls(vertices, loops=quads.reshape(-1), starts=starts)

    @property
    def n_verts(self) -> int:
        return len(self.vertices)

    @property
    def n_faces(self) -> int:
        return len(self.starts) - 1

    @property
    def sizes(self) -> np.ndarray:
        return np.diff(self.starts)

    def face(self, i: int) -> np.ndarray:
        return self.loops[self.starts[i]:self.starts[i + 1]]

    def faces(self) -> list:
        lo = self.loops.tolist()
        st = self.starts.tolist()
        return [lo[st[i]:st[i + 1]] for i in range(len(st) - 1)]

    def copy(self) -> "Mesh":
        return Mesh(self.vertices.copy(), loops=self.loops.copy(), starts=self.starts.copy())

    def with_vertices(self, vertices) -> "Mesh":
        return Mesh(vertices, loops=self.loops, starts=self.starts)

    def touch(self):
        """Mark vertices as modified in place (only for private working copies)."""
        self.revision += 1
        self._cache.clear()

    def _cached(self, key, fn):
        v = self._cache.get(key)
        if v is None:
            v = fn()
            self._cache[key] = v
        return v

    # -------------------------------------------------------------- topology
    @property
    def corner_face(self) -> np.ndarray:
        return self._cached("corner_face", lambda: np.repeat(np.arange(self.n_faces), self.sizes))

    @property
    def corner_next(self) -> np.ndarray:
        def build():
            nxt = np.arange(len(self.loops)) + 1
            if self.n_faces:
                nxt[self.starts[1:] - 1] = self.starts[:-1]
            return nxt
        return self._cached("corner_next", build)

    @property
    def corner_prev(self) -> np.ndarray:
        def build():
            prv = np.arange(len(self.loops)) - 1
            if self.n_faces:
                prv[self.starts[:-1]] = self.starts[1:] - 1
            return prv
        return self._cached("corner_prev", build)

    def triangle_corners(self):
        """Fan triangulation as corner indices. Returns (corners (T,3), tri_face (T,))."""
        def build():
            sizes = self.sizes
            valid = sizes >= 3
            ntri = np.where(valid, sizes - 2, 0)
            total = int(ntri.sum())
            if total == 0:
                return np.zeros((0, 3), np.int64), np.zeros(0, np.int64)
            tri_face = np.repeat(np.arange(self.n_faces), ntri)
            first = np.zeros(self.n_faces, np.int64)
            first[1:] = np.cumsum(ntri)[:-1]
            j = np.arange(total) - first[tri_face] + 1
            s = self.starts[tri_face]
            return np.stack([s, s + j, s + j + 1], axis=1), tri_face
        return self._cached("tri_corners", build)

    def triangles(self):
        """Fan triangulation. Returns (tris (T,3), tri_face (T,))."""
        def build():
            corners, tri_face = self.triangle_corners()
            return self.loops[corners], tri_face
        return self._cached("tris", build)

    def edges(self):
        """Unique undirected edges.

        Returns (edges (E,2) with edges[:,0] < edges[:,1], corner_edge (L,))
        where corner_edge[c] is the edge from loops[c] to loops[next[c]].
        """
        def build():
            if len(self.loops) == 0:
                return np.zeros((0, 2), np.int64), np.zeros(0, np.int64)
            a = self.loops
            b = self.loops[self.corner_next]
            lo = np.minimum(a, b)
            hi = np.maximum(a, b)
            key = lo * (self.n_verts + 1) + hi
            uniq, inv = np.unique(key, return_inverse=True)
            e = np.stack([uniq // (self.n_verts + 1), uniq % (self.n_verts + 1)], axis=1)
            return e.astype(np.int64), inv.astype(np.int64).reshape(-1)
        return self._cached("edges", build)

    def edge_faces(self):
        """For every edge, up to two adjacent faces (E,2), -1 where missing, plus face count (E,)."""
        def build():
            edges, ce = self.edges()
            ne = len(edges)
            ef = np.full((ne, 2), -1, np.int64)
            cnt = np.bincount(ce, minlength=ne)
            order = np.argsort(ce, kind="stable")
            sorted_e = ce[order]
            first_idx = np.searchsorted(sorted_e, np.arange(ne))
            has = cnt > 0
            ef[has, 0] = self.corner_face[order[first_idx[has]]]
            two = cnt > 1
            ef[two, 1] = self.corner_face[order[first_idx[two] + 1]]
            return ef, cnt
        return self._cached("edge_faces", build)

    # -------------------------------------------------------------- geometry
    def face_normals_raw(self) -> np.ndarray:
        """Newell normals (length = 2 * polygon area)."""
        def build():
            if self.n_faces == 0:
                return np.zeros((0, 3))
            v = self.vertices[self.loops]
            vn = self.vertices[self.loops[self.corner_next]]
            terms = np.stack([
                (v[:, 1] - vn[:, 1]) * (v[:, 2] + vn[:, 2]),
                (v[:, 2] - vn[:, 2]) * (v[:, 0] + vn[:, 0]),
                (v[:, 0] - vn[:, 0]) * (v[:, 1] + vn[:, 1]),
            ], axis=1)
            return np.add.reduceat(terms, self.starts[:-1], axis=0)
        return self._cached("fn_raw", build)

    def face_normals(self) -> np.ndarray:
        def build():
            n = self.face_normals_raw().copy()
            ln = np.linalg.norm(n, axis=1)
            ln[ln < 1e-20] = 1.0
            return n / ln[:, None]
        return self._cached("fn", build)

    def face_centers(self) -> np.ndarray:
        def build():
            if self.n_faces == 0:
                return np.zeros((0, 3))
            s = np.add.reduceat(self.vertices[self.loops], self.starts[:-1], axis=0)
            return s / self.sizes[:, None]
        return self._cached("fc", build)

    def vertex_normals(self) -> np.ndarray:
        def build():
            vn = np.zeros_like(self.vertices)
            if self.n_faces:
                np.add.at(vn, self.loops, self.face_normals_raw()[self.corner_face])
            ln = np.linalg.norm(vn, axis=1)
            ln[ln < 1e-20] = 1.0
            return vn / ln[:, None]
        return self._cached("vn", build)

    def corner_normals(self, angle_deg: float = 40.0) -> np.ndarray:
        """Per-corner normals smoothing only across edges sharper than angle_deg (auto-smooth)."""
        key = ("cn", round(angle_deg, 3))

        def build():
            nl = len(self.loops)
            fn = self.face_normals()
            fnr = self.face_normals_raw()
            cf = self.corner_face
            order = np.argsort(self.loops, kind="stable")
            sv = self.loops[order]
            uniq, gstart, gcount = np.unique(sv, return_index=True, return_counts=True)
            # group of each sorted corner
            grp = np.repeat(np.arange(len(uniq)), gcount)
            rep = gcount[grp]
            total = int(rep.sum())
            if total > 6_000_000:
                return self.vertex_normals()[self.loops]
            idx_i = np.repeat(np.arange(nl), rep)
            offs = np.arange(total) - np.repeat(np.cumsum(rep) - rep, rep)
            idx_j = gstart[grp][idx_i] + offs
            ci = order[idx_i]
            cj = order[idx_j]
            fi = cf[ci]
            fj = cf[cj]
            dots = np.einsum("ij,ij->i", fn[fi], fn[fj])
            keep = dots >= np.cos(np.radians(angle_deg)) - 1e-6
            out = np.zeros((nl, 3))
            np.add.at(out, ci[keep], fnr[fj[keep]])
            ln = np.linalg.norm(out, axis=1)
            bad = ln < 1e-20
            out[bad] = fn[cf[bad]]
            ln[bad] = 1.0
            return out / ln[:, None]
        return self._cached(key, build)

    def bounds(self):
        if len(self.vertices) == 0:
            return np.zeros(3), np.zeros(3)
        return self.vertices.min(axis=0), self.vertices.max(axis=0)

    def signed_volume(self) -> float:
        tris, _ = self.triangles()
        if len(tris) == 0:
            return 0.0
        v = self.vertices
        return float(np.einsum("ij,ij->i", v[tris[:, 0]], np.cross(v[tris[:, 1]], v[tris[:, 2]])).sum() / 6.0)

    # ------------------------------------------------------------ operations
    def transformed(self, m: np.ndarray) -> "Mesh":
        v = self.vertices @ m[:3, :3].T + m[:3, 3]
        mesh = Mesh(v, loops=self.loops, starts=self.starts)
        if np.linalg.det(m[:3, :3]) < 0:
            mesh = mesh.flipped()
        return mesh

    def flipped(self, face_mask=None) -> "Mesh":
        faces = self.faces()
        for i, f in enumerate(faces):
            if face_mask is None or face_mask[i]:
                faces[i] = f[::-1]
        return Mesh(self.vertices.copy(), faces)

    def compacted(self) -> "Mesh":
        """Remove unused vertices."""
        used = np.zeros(self.n_verts, bool)
        used[self.loops] = True
        if used.all():
            return Mesh(self.vertices, loops=self.loops, starts=self.starts)
        remap = np.cumsum(used) - 1
        return Mesh(self.vertices[used], loops=remap[self.loops], starts=self.starts)

    def welded(self, tol: float = 1e-6) -> "Mesh":
        if self.n_verts == 0:
            return self.copy()
        key = np.round(self.vertices / tol).astype(np.int64)
        _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
        inv = inv.reshape(-1)
        verts = self.vertices[first]
        faces = []
        for f in self.faces():
            nf = []
            for vi in f:
                m = int(inv[vi])
                if not nf or nf[-1] != m:
                    nf.append(m)
            if len(nf) > 1 and nf[0] == nf[-1]:
                nf.pop()
            if len(nf) >= 3:
                faces.append(nf)
        return Mesh(verts, faces)

    def oriented_outward(self) -> "Mesh":
        if self.signed_volume() < 0:
            return self.flipped()
        return self

    @staticmethod
    def merge(meshes) -> "Mesh":
        verts, loops, starts = [], [], [np.zeros(1, np.int64)]
        voff = 0
        loff = 0
        for m in meshes:
            verts.append(m.vertices)
            loops.append(m.loops + voff)
            starts.append(m.starts[1:] + loff)
            voff += m.n_verts
            loff += len(m.loops)
        if not verts:
            return Mesh(np.zeros((0, 3)))
        return Mesh(np.concatenate(verts), loops=np.concatenate(loops), starts=np.concatenate(starts))

    # -------------------------------------------------------------- trimesh
    def to_trimesh(self):
        import trimesh
        tris, _ = self.triangles()
        return trimesh.Trimesh(vertices=self.vertices.copy(), faces=tris.copy(), process=False)

    @classmethod
    def from_trimesh(cls, tm) -> "Mesh":
        return cls.from_triangles(np.asarray(tm.vertices, dtype=np.float64), np.asarray(tm.faces, dtype=np.int64))

    # --------------------------------------------------------- serialisation
    def to_arrays(self):
        return {"vertices": self.vertices, "loops": self.loops, "starts": self.starts}

    @classmethod
    def from_arrays(cls, d) -> "Mesh":
        return cls(d["vertices"], loops=d["loops"], starts=d["starts"])
