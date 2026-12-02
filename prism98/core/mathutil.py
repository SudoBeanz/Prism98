"""Small linear-algebra helpers (4x4 matrices, Euler angles, projections).

Conventions: right-handed, Y-up, matrices are numpy float64 row-major and
operate on column vectors (p' = M @ p). Euler rotations are in degrees and
applied X first, then Y, then Z (R = Rz @ Ry @ Rx).
"""
from __future__ import annotations

import math
import numpy as np


def vec3(x=0.0, y=0.0, z=0.0) -> np.ndarray:
    return np.array([x, y, z], dtype=np.float64)


def normalize(v) -> np.ndarray:
    v = np.asarray(v, dtype=np.float64)
    n = np.linalg.norm(v)
    return v / n if n > 1e-12 else v.copy()


def translation(t) -> np.ndarray:
    m = np.eye(4)
    m[:3, 3] = t
    return m


def scaling(s) -> np.ndarray:
    m = np.eye(4)
    m[0, 0], m[1, 1], m[2, 2] = s
    return m


def rot_x(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]], dtype=np.float64)


def rot_y(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]], dtype=np.float64)


def rot_z(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], dtype=np.float64)


def euler_to_matrix3(deg) -> np.ndarray:
    rx, ry, rz = np.radians(np.asarray(deg, dtype=np.float64))
    return rot_z(rz) @ rot_y(ry) @ rot_x(rx)


def euler_matrix(deg) -> np.ndarray:
    m = np.eye(4)
    m[:3, :3] = euler_to_matrix3(deg)
    return m


def matrix3_to_euler(r: np.ndarray) -> np.ndarray:
    sy = float(np.clip(-r[2, 0], -1.0, 1.0))
    b = math.asin(sy)
    if abs(sy) < 0.99999:
        a = math.atan2(r[2, 1], r[2, 2])
        c = math.atan2(r[1, 0], r[0, 0])
    else:
        a = math.atan2(-r[1, 2], r[1, 1])
        c = 0.0
    return np.degrees(np.array([a, b, c]))


def euler_closest(e, ref) -> np.ndarray:
    """Of the two Euler triples describing the same rotation, return the one
    (wrapped by multiples of 360) closest to `ref`, so values change smoothly."""
    e = np.asarray(e, dtype=np.float64)
    ref = np.asarray(ref, dtype=np.float64)
    cands = [e, np.array([e[0] + 180.0, 180.0 - e[1], e[2] + 180.0])]
    best, best_d = e, np.inf
    for c in cands:
        c = ref + (c - ref + 180.0) % 360.0 - 180.0
        dist = float(np.abs(c - ref).sum())
        if dist < best_d:
            best, best_d = c, dist
    best = np.where(np.abs(best) < 1e-9, 0.0, best)
    return best


def axis_angle3(axis, angle: float) -> np.ndarray:
    axis = normalize(axis)
    x, y, z = axis
    c, s = math.cos(angle), math.sin(angle)
    t = 1 - c
    return np.array([
        [t * x * x + c, t * x * y - s * z, t * x * z + s * y],
        [t * x * y + s * z, t * y * y + c, t * y * z - s * x],
        [t * x * z - s * y, t * y * z + s * x, t * z * z + c],
    ])


def compose(pos, rot_deg, scl) -> np.ndarray:
    m = np.eye(4)
    m[:3, :3] = euler_to_matrix3(rot_deg) * np.asarray(scl, dtype=np.float64)[None, :]
    m[:3, 3] = pos
    return m


def decompose(m: np.ndarray):
    """Split an affine matrix into (position, euler_deg, scale). Assumes no shear."""
    pos = m[:3, 3].copy()
    a = m[:3, :3].copy()
    s = np.linalg.norm(a, axis=0)
    s[s < 1e-12] = 1e-12
    if np.linalg.det(a) < 0:
        s[0] = -s[0]
    r = a / s[None, :]
    # re-orthonormalise to be safe
    u, _, vt = np.linalg.svd(r)
    r = u @ vt
    return pos, matrix3_to_euler(r), s


def transform_points(m: np.ndarray, pts: np.ndarray) -> np.ndarray:
    pts = np.asarray(pts, dtype=np.float64)
    return pts @ m[:3, :3].T + m[:3, 3]


def transform_dirs(m: np.ndarray, dirs: np.ndarray) -> np.ndarray:
    return np.asarray(dirs, dtype=np.float64) @ m[:3, :3].T


def normal_matrix(m: np.ndarray) -> np.ndarray:
    a = m[:3, :3]
    try:
        return np.linalg.inv(a).T
    except np.linalg.LinAlgError:
        return np.eye(3)


def perspective(fovy_deg: float, aspect: float, near: float, far: float) -> np.ndarray:
    f = 1.0 / math.tan(math.radians(fovy_deg) / 2)
    m = np.zeros((4, 4))
    m[0, 0] = f / max(aspect, 1e-6)
    m[1, 1] = f
    m[2, 2] = (far + near) / (near - far)
    m[2, 3] = 2 * far * near / (near - far)
    m[3, 2] = -1
    return m


def frustum(l, r, b, t, n, f) -> np.ndarray:
    m = np.zeros((4, 4))
    m[0, 0] = 2 * n / (r - l)
    m[1, 1] = 2 * n / (t - b)
    m[0, 2] = (r + l) / (r - l)
    m[1, 2] = (t + b) / (t - b)
    m[2, 2] = -(f + n) / (f - n)
    m[2, 3] = -2 * f * n / (f - n)
    m[3, 2] = -1
    return m


def ortho(l, r, b, t, n, f) -> np.ndarray:
    m = np.eye(4)
    m[0, 0] = 2 / (r - l)
    m[1, 1] = 2 / (t - b)
    m[2, 2] = -2 / (f - n)
    m[0, 3] = -(r + l) / (r - l)
    m[1, 3] = -(t + b) / (t - b)
    m[2, 3] = -(f + n) / (f - n)
    return m


def look_at(eye, target, up=(0, 1, 0)) -> np.ndarray:
    eye = np.asarray(eye, dtype=np.float64)
    f = normalize(np.asarray(target, dtype=np.float64) - eye)
    up = np.asarray(up, dtype=np.float64)
    if abs(np.dot(f, normalize(up))) > 0.999:
        up = np.array([0.0, 0.0, -1.0]) if f[1] < 0 else np.array([0.0, 0.0, 1.0])
    s = normalize(np.cross(f, up))
    u = np.cross(s, f)
    m = np.eye(4)
    m[0, :3] = s
    m[1, :3] = u
    m[2, :3] = -f
    m[:3, 3] = -m[:3, :3] @ eye
    return m


def rotation_looking(direction, up=(0, 1, 0)) -> np.ndarray:
    """3x3 rotation whose local -Z points along `direction` (camera/light convention)."""
    f = normalize(direction)
    up = np.asarray(up, dtype=np.float64)
    if abs(np.dot(f, up)) > 0.999:
        up = np.array([0.0, 0.0, -1.0])
    s = normalize(np.cross(f, up))
    u = np.cross(s, f)
    return np.stack([s, u, -f], axis=1)


def reflect_y(height: float) -> np.ndarray:
    m = np.eye(4)
    m[1, 1] = -1
    m[1, 3] = 2 * height
    return m


def ray_triangles(origin, direction, v0, v1, v2):
    """Vectorised Moller-Trumbore. Returns array of hit distances (inf for miss)."""
    eps = 1e-12
    e1 = v1 - v0
    e2 = v2 - v0
    p = np.cross(direction, e2)
    det = np.einsum("ij,ij->i", e1, p)
    ok = np.abs(det) > eps
    inv = np.zeros_like(det)
    inv[ok] = 1.0 / det[ok]
    t_vec = origin - v0
    u = np.einsum("ij,ij->i", t_vec, p) * inv
    q = np.cross(t_vec, e1)
    v = (q @ direction) * inv
    t = np.einsum("ij,ij->i", e2, q) * inv
    hit = ok & (u >= -1e-9) & (v >= -1e-9) & (u + v <= 1 + 1e-9) & (t > 1e-7)
    out = np.full(det.shape, np.inf)
    out[hit] = t[hit]
    return out


def closest_line_params(p1, d1, p2, d2):
    """Closest points between two infinite lines; returns (t1, t2)."""
    w = p1 - p2
    a = np.dot(d1, d1)
    b = np.dot(d1, d2)
    c = np.dot(d2, d2)
    d = np.dot(d1, w)
    e = np.dot(d2, w)
    den = a * c - b * b
    if abs(den) < 1e-12:
        return 0.0, e / c if c > 1e-12 else 0.0
    return (b * e - c * d) / den, (a * e - b * d) / den


def ray_plane(origin, direction, plane_point, plane_normal):
    den = float(np.dot(direction, plane_normal))
    if abs(den) < 1e-9:
        return None
    t = float(np.dot(plane_point - origin, plane_normal)) / den
    return origin + direction * t if t > 0 else None


def quat_from_matrix3(r: np.ndarray) -> np.ndarray:
    """Unit quaternion (w, x, y, z) from a rotation matrix."""
    m = r
    tr = m[0, 0] + m[1, 1] + m[2, 2]
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2
        q = [0.25 * s, (m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s]
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = math.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2]) * 2
        q = [(m[2, 1] - m[1, 2]) / s, 0.25 * s, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s]
    elif m[1, 1] > m[2, 2]:
        s = math.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2]) * 2
        q = [(m[0, 2] - m[2, 0]) / s, (m[0, 1] + m[1, 0]) / s, 0.25 * s, (m[1, 2] + m[2, 1]) / s]
    else:
        s = math.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1]) * 2
        q = [(m[1, 0] - m[0, 1]) / s, (m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, 0.25 * s]
    q = np.array(q)
    return q / np.linalg.norm(q)


def quat_to_matrix3(q) -> np.ndarray:
    w, x, y, z = q / np.linalg.norm(q)
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ])


def quat_slerp(a, b, t) -> np.ndarray:
    """Shortest-path spherical interpolation between unit quaternions."""
    a = np.asarray(a, float)
    b = np.asarray(b, float)
    d = float(np.dot(a, b))
    if d < 0:
        b = -b
        d = -d
    if d > 0.9995:
        q = a + (b - a) * t
        return q / np.linalg.norm(q)
    th = math.acos(min(d, 1.0))
    s = math.sin(th)
    return (math.sin((1 - t) * th) * a + math.sin(t * th) * b) / s


def srgb_to_linear(c):
    c = np.clip(np.asarray(c, dtype=np.float64), 0, None)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def linear_to_srgb(c):
    c = np.clip(np.asarray(c, dtype=np.float64), 0, None)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055)
