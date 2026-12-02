"""Primitive mesh generators. All meshes are welded (closed shapes are watertight),
centred on the origin and wound counter-clockwise when seen from outside."""
from __future__ import annotations

import math
import numpy as np

from ..core.mesh import Mesh


def cube(size: float = 2.0) -> Mesh:
    h = size / 2
    v = np.array([[-h, -h, -h], [h, -h, -h], [h, h, -h], [-h, h, -h],
                  [-h, -h, h], [h, -h, h], [h, h, h], [-h, h, h]], dtype=np.float64)
    faces = [[0, 3, 2, 1], [4, 5, 6, 7], [0, 1, 5, 4], [3, 7, 6, 2], [0, 4, 7, 3], [1, 2, 6, 5]]
    return Mesh(v, faces).oriented_outward()


def uv_sphere(radius: float = 1.0, segments: int = 32, rings: int = 16) -> Mesh:
    verts = [[0.0, radius, 0.0]]
    for i in range(1, rings):
        phi = math.pi * i / rings
        y = math.cos(phi) * radius
        r = math.sin(phi) * radius
        for j in range(segments):
            th = 2 * math.pi * j / segments
            verts.append([r * math.cos(th), y, r * math.sin(th)])
    verts.append([0.0, -radius, 0.0])
    bottom = len(verts) - 1
    faces = []

    def ring(i, j):
        return 1 + (i - 1) * segments + (j % segments)

    for j in range(segments):
        faces.append([0, ring(1, j + 1), ring(1, j)])
    for i in range(1, rings - 1):
        for j in range(segments):
            faces.append([ring(i, j), ring(i, j + 1), ring(i + 1, j + 1), ring(i + 1, j)])
    for j in range(segments):
        faces.append([bottom, ring(rings - 1, j), ring(rings - 1, j + 1)])
    return Mesh(verts, faces).oriented_outward()


def quad_sphere(radius: float = 1.0, div: int = 8) -> Mesh:
    """A 'spherified cube': evenly distributed quads, no poles."""
    parts = []
    for axis in range(3):
        for sign in (-1, 1):
            u = np.linspace(-1, 1, div + 1)
            uu, vv = np.meshgrid(u, u, indexing="ij")
            pts = np.zeros((div + 1, div + 1, 3))
            a1, a2 = [k for k in range(3) if k != axis]
            pts[..., axis] = sign
            pts[..., a1] = uu
            pts[..., a2] = vv
            pts = pts.reshape(-1, 3)
            idx = np.arange((div + 1) ** 2).reshape(div + 1, div + 1)
            q = np.stack([idx[:-1, :-1], idx[1:, :-1], idx[1:, 1:], idx[:-1, 1:]], axis=-1).reshape(-1, 4)
            m = Mesh.from_quads(pts, q)
            # orient each face outwards
            if np.dot(m.face_normals()[0], m.face_centers()[0]) < 0:
                m = m.flipped()
            parts.append(m)
    m = Mesh.merge(parts).welded(1e-6)
    v = m.vertices
    # equal-area-ish spherify mapping
    x, y, z = v[:, 0], v[:, 1], v[:, 2]
    sx = x * np.sqrt(1 - y * y / 2 - z * z / 2 + y * y * z * z / 3)
    sy = y * np.sqrt(1 - z * z / 2 - x * x / 2 + z * z * x * x / 3)
    sz = z * np.sqrt(1 - x * x / 2 - y * y / 2 + x * x * y * y / 3)
    return Mesh(np.stack([sx, sy, sz], axis=1) * radius, loops=m.loops, starts=m.starts).oriented_outward()


def icosphere(radius: float = 1.0, subdivisions: int = 2) -> Mesh:
    t = (1 + 5 ** 0.5) / 2
    verts = [[-1, t, 0], [1, t, 0], [-1, -t, 0], [1, -t, 0], [0, -1, t], [0, 1, t],
             [0, -1, -t], [0, 1, -t], [t, 0, -1], [t, 0, 1], [-t, 0, -1], [-t, 0, 1]]
    verts = [list(np.array(p) / np.linalg.norm(p)) for p in verts]
    faces = [[0, 11, 5], [0, 5, 1], [0, 1, 7], [0, 7, 10], [0, 10, 11], [1, 5, 9], [5, 11, 4],
             [11, 10, 2], [10, 7, 6], [7, 1, 8], [3, 9, 4], [3, 4, 2], [3, 2, 6], [3, 6, 8],
             [3, 8, 9], [4, 9, 5], [2, 4, 11], [6, 2, 10], [8, 6, 7], [9, 8, 1]]
    for _ in range(subdivisions):
        cache = {}

        def mid(a, b):
            key = (min(a, b), max(a, b))
            if key not in cache:
                p = (np.array(verts[a]) + np.array(verts[b])) / 2
                verts.append(list(p / np.linalg.norm(p)))
                cache[key] = len(verts) - 1
            return cache[key]

        nf = []
        for a, b, c in faces:
            ab, bc, ca = mid(a, b), mid(b, c), mid(c, a)
            nf += [[a, ab, ca], [b, bc, ab], [c, ca, bc], [ab, bc, ca]]
        faces = nf
    return Mesh(np.array(verts) * radius, faces).oriented_outward()


def cylinder(radius: float = 1.0, height: float = 2.0, segments: int = 32) -> Mesh:
    h = height / 2
    th = np.linspace(0, 2 * np.pi, segments, endpoint=False)
    ring = np.stack([np.cos(th) * radius, np.zeros_like(th), np.sin(th) * radius], axis=1)
    bot = ring + [0, -h, 0]
    top = ring + [0, h, 0]
    verts = np.concatenate([bot, top])
    faces = [[j, (j + 1) % segments, segments + (j + 1) % segments, segments + j] for j in range(segments)]
    faces.append(list(range(segments)))
    faces.append(list(range(2 * segments - 1, segments - 1, -1)))
    m = Mesh(verts, faces)
    return _fix_faces_outward(m)


def cone(radius: float = 1.0, height: float = 2.0, segments: int = 32) -> Mesh:
    h = height / 2
    th = np.linspace(0, 2 * np.pi, segments, endpoint=False)
    ring = np.stack([np.cos(th) * radius, np.full_like(th, -h), np.sin(th) * radius], axis=1)
    verts = np.concatenate([ring, [[0, h, 0]]])
    apex = segments
    faces = [[j, apex, (j + 1) % segments] for j in range(segments)]
    faces.append(list(range(segments)))
    return _fix_faces_outward(Mesh(verts, faces))


def torus(major: float = 1.0, minor: float = 0.35, segments: int = 32, sides: int = 16) -> Mesh:
    verts = []
    for i in range(segments):
        u = 2 * math.pi * i / segments
        cu, su = math.cos(u), math.sin(u)
        for j in range(sides):
            v = 2 * math.pi * j / sides
            r = major + minor * math.cos(v)
            verts.append([r * cu, minor * math.sin(v), r * su])
    faces = []
    for i in range(segments):
        for j in range(sides):
            a = i * sides + j
            b = ((i + 1) % segments) * sides + j
            c = ((i + 1) % segments) * sides + (j + 1) % sides
            d = i * sides + (j + 1) % sides
            faces.append([a, d, c, b])
    return Mesh(verts, faces).oriented_outward()


def plane(size: float = 2.0, divisions: int = 1) -> Mesh:
    n = max(1, int(divisions))
    u = np.linspace(-size / 2, size / 2, n + 1)
    xx, zz = np.meshgrid(u, u, indexing="ij")
    verts = np.stack([xx.ravel(), np.zeros(xx.size), zz.ravel()], axis=1)
    idx = np.arange((n + 1) ** 2).reshape(n + 1, n + 1)
    q = np.stack([idx[:-1, :-1], idx[:-1, 1:], idx[1:, 1:], idx[1:, :-1]], axis=-1).reshape(-1, 4)
    m = Mesh.from_quads(verts, q)
    if m.face_normals()[0][1] < 0:
        m = m.flipped()
    return m


def circle(radius: float = 1.0, segments: int = 32) -> Mesh:
    th = np.linspace(0, 2 * np.pi, segments, endpoint=False)
    verts = np.stack([np.cos(th) * radius, np.zeros_like(th), np.sin(th) * radius], axis=1)
    m = Mesh(verts, [list(range(segments))])
    if m.face_normals()[0][1] < 0:
        m = m.flipped()
    return m


def pyramid(base: float = 2.0, height: float = 2.0) -> Mesh:
    b = base / 2
    h = height / 2
    verts = [[-b, -h, -b], [b, -h, -b], [b, -h, b], [-b, -h, b], [0, h, 0]]
    faces = [[0, 1, 2, 3], [0, 4, 1], [1, 4, 2], [2, 4, 3], [3, 4, 0]]
    return _fix_faces_outward(Mesh(verts, faces))


def capsule(radius: float = 0.5, height: float = 2.0, segments: int = 32, rings: int = 8) -> Mesh:
    """Capsule along Y; total height includes the hemispherical caps."""
    half_cyl = max(height / 2 - radius, 0.0)
    lat = []
    for i in range(1, rings + 1):  # top hemisphere incl. equator
        phi = (math.pi / 2) * i / rings
        lat.append((math.cos(phi) * radius + half_cyl, math.sin(phi) * radius))
    for i in range(0, rings):  # bottom hemisphere incl. equator
        phi = math.pi / 2 + (math.pi / 2) * i / rings
        lat.append((math.cos(phi) * radius - half_cyl, math.sin(phi) * radius))
    verts = [[0.0, radius + half_cyl, 0.0]]
    for y, r in lat:
        for j in range(segments):
            th = 2 * math.pi * j / segments
            verts.append([r * math.cos(th), y, r * math.sin(th)])
    verts.append([0.0, -radius - half_cyl, 0.0])
    nr = len(lat)
    bottom = len(verts) - 1

    def ring(i, j):
        return 1 + i * segments + (j % segments)

    faces = [[0, ring(0, j + 1), ring(0, j)] for j in range(segments)]
    for i in range(nr - 1):
        for j in range(segments):
            faces.append([ring(i, j), ring(i, j + 1), ring(i + 1, j + 1), ring(i + 1, j)])
    faces += [[bottom, ring(nr - 1, j), ring(nr - 1, j + 1)] for j in range(segments)]
    return Mesh(verts, faces).oriented_outward()


def _fix_faces_outward(m: Mesh) -> Mesh:
    """For convex shapes: flip any face whose normal points toward the centroid."""
    c = m.vertices.mean(axis=0)
    fc = m.face_centers()
    fn = m.face_normals()
    bad = np.einsum("ij,ij->i", fn, fc - c) < 0
    if bad.any():
        return m.flipped(bad)
    return m


PRIMITIVES = {
    "cube": ("Cube", cube),
    "sphere": ("Sphere", quad_sphere),
    "uvsphere": ("UV Sphere", uv_sphere),
    "icosphere": ("Icosphere", icosphere),
    "cylinder": ("Cylinder", cylinder),
    "cone": ("Cone", cone),
    "torus": ("Torus", torus),
    "plane": ("Plane", plane),
    "circle": ("Circle", circle),
    "pyramid": ("Pyramid", pyramid),
    "capsule": ("Capsule", capsule),
}

# Primitives that look best with smooth shading by default
SMOOTH_DEFAULT = {"sphere", "uvsphere", "icosphere", "cylinder", "cone", "torus", "capsule"}


def make_primitive(kind: str) -> Mesh:
    return PRIMITIVES[kind][1]()
