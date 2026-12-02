"""Procedural terrain generation (Bryce-style heightfields)."""
from __future__ import annotations

from dataclasses import dataclass, asdict, field

import numpy as np

from ..core.mesh import Mesh
from .noise import fbm, ridged

PRESETS = {
    "mountains": "Mountains",
    "hills": "Rolling Hills",
    "valleys": "Valleys",
    "flat": "Flat Plains",
    "craters": "Craters",
    "island": "Island",
}


@dataclass
class TerrainSettings:
    preset: str = "mountains"
    size: float = 40.0              # world width / depth
    height: float = 8.0             # maximum elevation
    roughness: float = 0.5          # 0 smooth .. 1 jagged
    erosion: float = 0.3            # 0 none .. 1 heavy
    mountain_frequency: float = 1.0
    mountain_height: float = 0.7
    noise_scale: float = 1.0
    resolution: int = 128
    smoothing: int = 1
    seed: int = 1

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        s = cls()
        for k, v in (d or {}).items():
            if hasattr(s, k):
                setattr(s, k, type(getattr(s, k))(v))
        return s

    def copy(self):
        return TerrainSettings(**asdict(self))


PRESET_DEFAULTS = {
    "mountains": dict(height=9.0, roughness=0.55, erosion=0.35, mountain_frequency=1.0, mountain_height=0.8),
    "hills": dict(height=4.0, roughness=0.3, erosion=0.15, mountain_frequency=0.6, mountain_height=0.25),
    "valleys": dict(height=7.0, roughness=0.45, erosion=0.4, mountain_frequency=0.9, mountain_height=0.7),
    "flat": dict(height=1.2, roughness=0.35, erosion=0.0, mountain_frequency=0.5, mountain_height=0.1),
    "craters": dict(height=5.0, roughness=0.4, erosion=0.1, mountain_frequency=1.0, mountain_height=0.6),
    "island": dict(height=7.0, roughness=0.5, erosion=0.3, mountain_frequency=1.2, mountain_height=0.7),
}


def settings_for_preset(preset: str, seed: int = 1) -> TerrainSettings:
    s = TerrainSettings(preset=preset, seed=seed)
    for k, v in PRESET_DEFAULTS.get(preset, {}).items():
        setattr(s, k, v)
    return s


def _blur(h: np.ndarray, passes: int) -> np.ndarray:
    for _ in range(passes):
        p = np.pad(h, 1, mode="edge")
        h = (p[:-2, :-2] + p[:-2, 1:-1] * 2 + p[:-2, 2:] + p[1:-1, :-2] * 2 + p[1:-1, 1:-1] * 4 +
             p[1:-1, 2:] * 2 + p[2:, :-2] + p[2:, 1:-1] * 2 + p[2:, 2:]) / 16.0
    return h


def _thermal(h: np.ndarray, iters: int, talus: float) -> np.ndarray:
    for _ in range(iters):
        p = np.pad(h, 1, mode="edge")
        nb = [p[:-2, 1:-1], p[2:, 1:-1], p[1:-1, :-2], p[1:-1, 2:]]
        delta = np.zeros_like(h)
        for n in nb:
            d = h - n
            move = np.where(d > talus, (d - talus) * 0.12, 0.0)
            delta -= move
        # deposit: approximate by distributing to neighbours symmetrically
        dp = np.pad(-delta / 4.0, 1, mode="constant")
        gain = dp[:-2, 1:-1] + dp[2:, 1:-1] + dp[1:-1, :-2] + dp[1:-1, 2:]
        h = h + delta + gain
    return h


def _flow_erosion(h: np.ndarray, strength: float) -> np.ndarray:
    """Carve river valleys using D8 flow accumulation."""
    n = h.shape[0]
    p = np.pad(h, 1, mode="edge")
    offs = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]
    stack = np.stack([p[1 + dy:n + 1 + dy, 1 + dx:n + 1 + dx] for dy, dx in offs])
    dist = np.array([1.414, 1, 1.414, 1, 1, 1.414, 1, 1.414])[:, None, None]
    drop = (h[None] - stack) / dist
    best = np.argmax(drop, axis=0)
    has = np.max(drop, axis=0) > 0
    iy, ix = np.mgrid[0:n, 0:n]
    dy = np.array([o[0] for o in offs])[best]
    dx = np.array([o[1] for o in offs])[best]
    ty = np.clip(iy + dy, 0, n - 1)
    tx = np.clip(ix + dx, 0, n - 1)
    recv = np.where(has, ty * n + tx, -1).ravel().tolist()
    order = np.argsort(-h.ravel()).tolist()
    acc = [1.0] * (n * n)
    for i in order:
        r = recv[i]
        if r >= 0:
            acc[r] += acc[i]
    acc = np.array(acc).reshape(n, n)
    a = np.sqrt(acc)
    a /= a.max()
    rng = h.max() - h.min() + 1e-9
    h = h - a * strength * rng * 0.18
    return h


def generate_heights(s: TerrainSettings, resolution: int | None = None) -> np.ndarray:
    """Return an (N, N) height array in world units."""
    n = int(resolution or s.resolution)
    n = max(8, min(n, 1024))
    lin = np.linspace(0.0, 1.0, n)
    v, u = np.meshgrid(lin, lin, indexing="ij")
    ns = max(s.noise_scale, 0.05)
    mf = max(s.mountain_frequency, 0.05)
    pers = 0.3 + 0.4 * float(np.clip(s.roughness, 0, 1))
    seed = int(s.seed)
    off = (seed % 97) * 7.31
    base = fbm(u * 3 * ns + off, v * 3 * ns + off, octaves=7, persistence=pers, seed=seed)
    b01 = base * 0.5 + 0.5
    mh = float(s.mountain_height)
    preset = s.preset
    if preset == "mountains":
        r = ridged(u * 1.6 * mf + off, v * 1.6 * mf + off, octaves=7, persistence=pers + 0.05, seed=seed + 5)
        mask = fbm(u * 1.1 * mf + 3.3, v * 1.1 * mf + 1.7, octaves=3, persistence=0.5, seed=seed + 11) * 0.5 + 0.5
        mask = np.clip(mask * 1.25 - 0.1, 0, 1) ** 1.6
        h = 0.3 * b01 + mh * 1.4 * r * (0.25 + 0.95 * mask)
    elif preset == "hills":
        h = 0.8 * (b01 ** 1.3) + mh * 0.5 * fbm(u * 1.5 * mf, v * 1.5 * mf, octaves=4, persistence=0.4, seed=seed + 3)
    elif preset == "valleys":
        n2 = fbm(u * 2.0 * mf + off, v * 2.0 * mf + off, octaves=5, persistence=pers, seed=seed + 9)
        h = 0.35 * b01 + mh * np.abs(n2) ** 0.75 * 1.6
    elif preset == "flat":
        h = 0.15 * b01 + 0.05 * mh * ridged(u * 3 * mf, v * 3 * mf, octaves=4, seed=seed + 2)
    elif preset == "craters":
        h = 0.3 * b01
        rng = np.random.default_rng(seed)
        count = int(3 + 9 * min(mf, 2.0) / 2.0 * 1.5)
        for _ in range(count):
            cx, cy = rng.uniform(0.1, 0.9, 2)
            rad = rng.uniform(0.05, 0.22)
            d = np.sqrt((u - cx) ** 2 + (v - cy) ** 2) / rad
            bowl = np.where(d < 1, (d ** 2 - 1) * 0.6, 0)
            rim = np.exp(-((d - 1.0) ** 2) / 0.04) * 0.35
            h = h + (bowl + rim) * mh * rad * 4
    elif preset == "island":
        r = ridged(u * 1.8 * mf + off, v * 1.8 * mf + off, octaves=6, persistence=pers, seed=seed + 5)
        h = 0.4 * b01 + mh * 0.9 * r
        dx, dy = u - 0.5, v - 0.5
        rad = np.sqrt(dx * dx + dy * dy)
        rad = rad + fbm(u * 4 + 11, v * 4 + 7, octaves=4, seed=seed + 1) * 0.08
        fall = np.clip(1 - (rad - 0.12) / 0.33, 0, 1)
        fall = fall * fall * (3 - 2 * fall)
        h = h * fall - 0.22 * (1 - fall)
    else:
        h = b01
    # erosion
    er = float(np.clip(s.erosion, 0, 1))
    if er > 0:
        h = _flow_erosion(h, er)
        h = _thermal(h, int(er * 30) + 1, talus=4.0 / n)
    h = _blur(h, int(max(0, s.smoothing)))
    # normalise
    if preset == "island":
        top = h.max()
        h = h / (top if top > 1e-9 else 1)
    else:
        lo, hi = h.min(), h.max()
        h = (h - lo) / (hi - lo if hi - lo > 1e-9 else 1)
    return h * s.height


def heights_to_mesh(h: np.ndarray, size: float) -> Mesh:
    n = h.shape[0]
    lin = np.linspace(-size / 2, size / 2, n)
    zz, xx = np.meshgrid(lin, lin, indexing="ij")
    verts = np.stack([xx.ravel(), h.ravel(), zz.ravel()], axis=1)
    idx = np.arange(n * n).reshape(n, n)
    # row = z, col = x ; CCW seen from +Y: (z,x)->(z+1,x)->(z+1,x+1)->(z,x+1)
    q = np.stack([idx[:-1, :-1], idx[1:, :-1], idx[1:, 1:], idx[:-1, 1:]], axis=-1).reshape(-1, 4)
    m = Mesh.from_quads(verts, q)
    if m.face_normals_raw()[:, 1].sum() < 0:
        m = Mesh.from_quads(verts, q[:, ::-1])
    return m


def generate_mesh(s: TerrainSettings, resolution: int | None = None) -> Mesh:
    h = generate_heights(s, resolution)
    return heights_to_mesh(h, s.size)


def preview_image(h: np.ndarray, colors, levels, max_height: float):
    """Hill-shaded colour preview (H, W, 3) uint8 using terrain band colours (sRGB 0..1)."""
    n = h.shape[0]
    gy, gx = np.gradient(h)
    scale = n / 40.0
    nx, nz = -gx * scale, -gy * scale
    norm = np.sqrt(nx * nx + nz * nz + 1)
    light = np.array([-0.5, 0.75, -0.45])
    light /= np.linalg.norm(light)
    shade = np.clip((nx * light[0] + light[1] + nz * light[2]) / norm, 0, 1) * 0.85 + 0.25
    slope = 1 - 1 / norm
    lo = min(h.min(), 0.0)
    t = (h - lo) / max(h.max() - lo, 1e-6)
    grass, dirt, rock, snow = [np.array(c) for c in colors]
    dl, rl, sl, blend = levels
    b = max(blend, 0.01)

    def ss(e0, e1, x):
        y = np.clip((x - e0) / (e1 - e0), 0, 1)
        return y * y * (3 - 2 * y)

    col = np.broadcast_to(grass, h.shape + (3,)).copy()
    col = col + (dirt - col) * ss(dl - b, dl + b, t)[..., None]
    col = col + (rock - col) * ss(rl - b, rl + b, t)[..., None]
    col = col + (rock - col) * ss(0.35, 0.55, slope)[..., None]
    col = col + (snow - col) * (ss(sl - b, sl + b, t) * (1 - ss(0.45, 0.7, slope)))[..., None]
    water = h < 0
    col[water] = np.array([0.15, 0.35, 0.55])
    img = np.clip(col * shade[..., None], 0, 1)
    return (img * 255).astype(np.uint8)
