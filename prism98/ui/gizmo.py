"""Transform gizmo: geometry generation and screen-space hit testing."""
from __future__ import annotations

import math

import numpy as np

AXIS_COLORS = [(0.93, 0.27, 0.25, 1.0), (0.42, 0.82, 0.25, 1.0), (0.25, 0.5, 0.95, 1.0)]
HOVER = (1.0, 0.85, 0.3, 1.0)
VIEW_RING = (0.85, 0.87, 0.9, 1.0)


def _cyl(a, b, r, color, seg=10):
    """Triangles for a cylinder from a to b."""
    d = b - a
    ln = np.linalg.norm(d)
    if ln < 1e-9:
        return [], []
    d = d / ln
    t = np.cross(d, [0, 1, 0] if abs(d[1]) < 0.9 else [1, 0, 0])
    t /= np.linalg.norm(t)
    u = np.cross(d, t)
    pts, cols = [], []
    for i in range(seg):
        a0 = 2 * math.pi * i / seg
        a1 = 2 * math.pi * (i + 1) / seg
        o0 = (t * math.cos(a0) + u * math.sin(a0)) * r
        o1 = (t * math.cos(a1) + u * math.sin(a1)) * r
        shade = 0.75 + 0.25 * math.cos(a0)
        c = (color[0] * shade, color[1] * shade, color[2] * shade, color[3])
        pts += [a + o0, b + o0, b + o1, a + o0, b + o1, a + o1]
        cols += [c] * 6
    return pts, cols


def _cone(base, tip, r, color, seg=14):
    d = tip - base
    ln = np.linalg.norm(d)
    d = d / ln
    t = np.cross(d, [0, 1, 0] if abs(d[1]) < 0.9 else [1, 0, 0])
    t /= np.linalg.norm(t)
    u = np.cross(d, t)
    pts, cols = [], []
    for i in range(seg):
        a0 = 2 * math.pi * i / seg
        a1 = 2 * math.pi * (i + 1) / seg
        o0 = (t * math.cos(a0) + u * math.sin(a0)) * r
        o1 = (t * math.cos(a1) + u * math.sin(a1)) * r
        shade = 0.7 + 0.3 * math.cos(a0 - 0.8)
        c = (min(color[0] * shade * 1.1, 1), min(color[1] * shade * 1.1, 1), min(color[2] * shade * 1.1, 1), color[3])
        pts += [base + o0, tip, base + o1, base + o0, base + o1, base]
        cols += [c] * 3 + [tuple(x * 0.6 for x in color[:3]) + (color[3],)] * 3
    return pts, cols


def _box(center, half, axes, color):
    pts, cols = [], []
    corners = []
    for sx in (-1, 1):
        for sy in (-1, 1):
            for sz in (-1, 1):
                corners.append(center + (axes[0] * sx + axes[1] * sy + axes[2] * sz) * half)
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    shades = [0.7, 0.9, 0.8, 1.0, 0.75, 0.95]
    for f, s in zip(faces, shades):
        c = (color[0] * s, color[1] * s, color[2] * s, color[3])
        a, b, cc, d = (corners[i] for i in f)
        pts += [a, b, cc, a, cc, d]
        cols += [c] * 6
    return pts, cols


class Gizmo:
    def __init__(self):
        self.mode = "move"
        self.origin = np.zeros(3)
        self.axes = np.eye(3)       # rows = world directions of gizmo X, Y, Z
        self.size_px = 95.0

    def world_size(self, cam, vp_h):
        if cam.ortho:
            upp = 2 * cam.ortho_half_height() / max(vp_h, 1)
        else:
            dist = max(np.dot(self.origin - cam.eye(), -cam.direction()), 0.05)
            upp = 2 * dist * math.tan(math.radians(cam.fov) / 2) / max(vp_h, 1)
        return self.size_px * upp

    def geometry(self, cam, vp_h, hover=None, active=None):
        s = self.world_size(cam, vp_h)
        o = self.origin
        tris, tcols = [], []
        lines, lcols = [], []
        view_dir = -cam.direction()

        def col(i, key):
            if key == active or (active is None and key == hover):
                return HOVER
            return AXIS_COLORS[i]

        if self.mode in ("move", "scale"):
            for i in range(3):
                a = self.axes[i]
                key = "xyz"[i]
                c = col(i, key)
                if abs(np.dot(a, view_dir)) > 0.985:
                    continue  # axis points at the viewer, hide it
                p, cc = _cyl(o + a * s * 0.16, o + a * s * 0.82, s * 0.022, c)
                tris += p
                tcols += cc
                if self.mode == "move":
                    p, cc = _cone(o + a * s * 0.78, o + a * s * 1.08, s * 0.07, c)
                else:
                    p, cc = _box(o + a * s * 0.9, s * 0.065, self.axes, c)
                tris += p
                tcols += cc
            if self.mode == "move":
                for (i, j, k) in ((0, 1, 2), (1, 2, 0), (0, 2, 1)):
                    key = "xyz"[i] + "xyz"[j]
                    key = "".join(sorted(key))
                    c = HOVER if key in (hover, active) else AXIS_COLORS[k]
                    c = (c[0], c[1], c[2], 0.55 if key not in (hover, active) else 0.9)
                    a, b = self.axes[i], self.axes[j]
                    q0 = o + (a + b) * s * 0.22
                    q1 = o + (a * 0.42 + b * 0.22) * s
                    q2 = o + (a + b) * s * 0.42
                    q3 = o + (a * 0.22 + b * 0.42) * s
                    tris += [q0, q1, q2, q0, q2, q3]
                    tcols += [c] * 6
            # centre handle
            c = HOVER if "c" in (hover, active) else (0.92, 0.92, 0.95, 1.0)
            p, cc = _box(o, s * 0.055, self.axes, c)
            tris += p
            tcols += cc
        else:  # rotate
            for i in range(3):
                n = self.axes[i]
                key = "xyz"[i]
                c = col(i, key)
                a = self.axes[(i + 1) % 3]
                b = self.axes[(i + 2) % 3]
                seg = 72
                ring = []
                for k in range(seg + 1):
                    t = 2 * math.pi * k / seg
                    ring.append(o + (a * math.cos(t) + b * math.sin(t)) * s)
                for k in range(seg):
                    p0, p1 = ring[k], ring[k + 1]
                    facing = np.dot((p0 + p1) / 2 - o, view_dir)
                    alpha = 1.0 if facing <= 0.02 * s else 0.18
                    pts, cc = _cyl(p0, p1, s * 0.022, (c[0], c[1], c[2], alpha), seg=5)
                    tris += pts
                    tcols += cc
            # view-aligned ring
            v = cam.view_matrix()
            right, up = v[0, :3], v[1, :3]
            c = HOVER if "v" in (hover, active) else VIEW_RING
            seg = 72
            for k in range(seg):
                t0 = 2 * math.pi * k / seg
                t1 = 2 * math.pi * (k + 1) / seg
                p0 = o + (right * math.cos(t0) + up * math.sin(t0)) * s * 1.2
                p1 = o + (right * math.cos(t1) + up * math.sin(t1)) * s * 1.2
                lines += [p0, p1]
                lcols += [c, c]
        return (np.array(tris) if tris else np.zeros((0, 3)), np.array(tcols) if tcols else np.zeros((0, 4)),
                np.array(lines) if lines else np.zeros((0, 3)), np.array(lcols) if lcols else np.zeros((0, 4)))

    # ------------------------------------------------------------ hit test
    def hit(self, project, cam, vp_h, mx, my):
        """project: fn(points (N,3)) -> (N,2) screen coords and (N,) valid mask."""
        s = self.world_size(cam, vp_h)
        o = self.origin
        m = np.array([mx, my], dtype=float)
        view_dir = -cam.direction()
        best = None
        best_d = 9.0
        if self.mode in ("move", "scale"):
            sc, ok = project(np.array([o]))
            if ok[0] and np.linalg.norm(sc[0] - m) < 10:
                return "c"
            if self.mode == "move":
                for (i, j) in ((0, 1), (1, 2), (0, 2)):
                    a, b = self.axes[i], self.axes[j]
                    quad = np.array([o + (a + b) * s * 0.22, o + (a * 0.42 + b * 0.22) * s,
                                     o + (a + b) * s * 0.42, o + (a * 0.22 + b * 0.42) * s])
                    q, ok = project(quad)
                    if ok.all() and _point_in_poly(m, q):
                        return "".join(sorted("xyz"[i] + "xyz"[j]))
            for i in range(3):
                a = self.axes[i]
                if abs(np.dot(a, view_dir)) > 0.985:
                    continue
                pts, ok = project(np.array([o + a * s * 0.15, o + a * s * 1.1]))
                if not ok.all():
                    continue
                d = _seg_dist(m, pts[0], pts[1])
                if d < best_d:
                    best_d = d
                    best = "xyz"[i]
            return best
        # rotate
        v = cam.view_matrix()
        right, up = v[0, :3], v[1, :3]
        for i in range(3):
            a = self.axes[(i + 1) % 3]
            b = self.axes[(i + 2) % 3]
            ts = np.linspace(0, 2 * math.pi, 73)
            ring = o + (np.outer(np.cos(ts), a) + np.outer(np.sin(ts), b)) * s
            facing = (ring - o) @ view_dir
            q, ok = project(ring)
            for k in range(72):
                if not (ok[k] and ok[k + 1]):
                    continue
                if facing[k] > 0.05 * s and facing[k + 1] > 0.05 * s:
                    continue
                d = _seg_dist(m, q[k], q[k + 1])
                if d < best_d:
                    best_d = d
                    best = "xyz"[i]
        if best is None:
            ts = np.linspace(0, 2 * math.pi, 73)
            ring = o + (np.outer(np.cos(ts), right) + np.outer(np.sin(ts), up)) * s * 1.2
            q, ok = project(ring)
            for k in range(72):
                if ok[k] and ok[k + 1] and _seg_dist(m, q[k], q[k + 1]) < 8:
                    return "v"
        return best


def _seg_dist(p, a, b):
    ab = b - a
    t = np.clip(np.dot(p - a, ab) / max(np.dot(ab, ab), 1e-9), 0, 1)
    return float(np.linalg.norm(p - (a + ab * t)))


def _point_in_poly(p, poly):
    inside = False
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        if (a[1] > p[1]) != (b[1] > p[1]):
            x = a[0] + (p[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            if p[0] < x:
                inside = not inside
    return inside
