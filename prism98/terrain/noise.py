"""Vectorised 2D gradient (Perlin) noise and fractal helpers."""
from __future__ import annotations

import numpy as np

_GRADS = np.array([[1, 1], [-1, 1], [1, -1], [-1, -1], [1, 0], [-1, 0], [0, 1], [0, -1]], dtype=np.float64)
_GRADS /= np.linalg.norm(_GRADS, axis=1)[:, None]


def _perm(seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    p = rng.permutation(256)
    return np.concatenate([p, p]).astype(np.int64)


def perlin(x: np.ndarray, y: np.ndarray, seed: int = 0) -> np.ndarray:
    """Classic gradient noise in roughly [-1, 1]."""
    p = _perm(seed)
    xi = np.floor(x).astype(np.int64)
    yi = np.floor(y).astype(np.int64)
    xf = x - xi
    yf = y - yi
    xi &= 255
    yi &= 255
    u = xf * xf * xf * (xf * (xf * 6 - 15) + 10)
    v = yf * yf * yf * (yf * (yf * 6 - 15) + 10)

    def grad(ix, iy, dx, dy):
        g = _GRADS[p[p[ix] + iy] & 7]
        return g[..., 0] * dx + g[..., 1] * dy

    n00 = grad(xi, yi, xf, yf)
    n10 = grad(xi + 1, yi, xf - 1, yf)
    n01 = grad(xi, yi + 1, xf, yf - 1)
    n11 = grad(xi + 1, yi + 1, xf - 1, yf - 1)
    nx0 = n00 + u * (n10 - n00)
    nx1 = n01 + u * (n11 - n01)
    return (nx0 + v * (nx1 - nx0)) * 1.41


def fbm(x, y, octaves=6, persistence=0.5, lacunarity=2.0, seed=0) -> np.ndarray:
    total = np.zeros_like(x, dtype=np.float64)
    amp = 1.0
    freq = 1.0
    norm = 0.0
    for o in range(octaves):
        total += perlin(x * freq, y * freq, seed + o * 31) * amp
        norm += amp
        amp *= persistence
        freq *= lacunarity
    return total / norm


def ridged(x, y, octaves=5, persistence=0.5, lacunarity=2.0, seed=0) -> np.ndarray:
    """Ridged multifractal in [0, 1] - sharp mountain crests."""
    total = np.zeros_like(x, dtype=np.float64)
    amp = 1.0
    freq = 1.0
    norm = 0.0
    weight = np.ones_like(x, dtype=np.float64)
    for o in range(octaves):
        n = 1.0 - np.abs(perlin(x * freq, y * freq, seed + o * 17))
        n = n * n
        n *= weight
        weight = np.clip(n * 2.0, 0, 1)
        total += n * amp
        norm += amp
        amp *= persistence
        freq *= lacunarity
    return total / norm
