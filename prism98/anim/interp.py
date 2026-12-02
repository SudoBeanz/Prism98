"""Interpolation (tweening) maths. All easing functions map t in [0,1] -> [0,1]."""
from __future__ import annotations

import math


def ease_linear(t):
    return t


def ease_in(t):
    return t * t * t


def ease_out(t):
    u = 1.0 - t
    return 1.0 - u * u * u


def ease_in_out(t):
    if t < 0.5:
        return 4.0 * t * t * t
    u = -2.0 * t + 2.0
    return 1.0 - u * u * u / 2.0


EASINGS = {"linear": ease_linear, "ease_in": ease_in, "ease_out": ease_out, "ease_in_out": ease_in_out}


def cubic_bezier(t, x1, y1, x2, y2):
    """CSS-style timing curve through (0,0),(x1,y1),(x2,y2),(1,1): returns y for x = t."""
    x1 = min(max(x1, 0.0), 1.0)
    x2 = min(max(x2, 0.0), 1.0)

    def bx(s):
        return 3 * (1 - s) ** 2 * s * x1 + 3 * (1 - s) * s * s * x2 + s ** 3

    def by(s):
        return 3 * (1 - s) ** 2 * s * y1 + 3 * (1 - s) * s * s * y2 + s ** 3

    def dbx(s):
        return 3 * (1 - s) ** 2 * x1 + 6 * (1 - s) * s * (x2 - x1) + 3 * s * s * (1 - x2)

    s = t
    for _ in range(8):               # Newton
        err = bx(s) - t
        if abs(err) < 1e-7:
            return by(s)
        d = dbx(s)
        if abs(d) < 1e-6:
            break
        s = min(max(s - err / d, 0.0), 1.0)
    lo, hi = 0.0, 1.0                # bisection fallback
    s = t
    for _ in range(40):
        x = bx(s)
        if abs(x - t) < 1e-7:
            break
        if x < t:
            lo = s
        else:
            hi = s
        s = (lo + hi) / 2
    return by(s)


def hermite(v0, v1, m0, m1, dt, t):
    t2 = t * t
    t3 = t2 * t
    return ((2 * t3 - 3 * t2 + 1) * v0 + (t3 - 2 * t2 + t) * dt * m0 +
            (-2 * t3 + 3 * t2) * v1 + (t3 - t2) * dt * m1)


def auto_tangent(prev, cur, nxt):
    """Clamped Catmull-Rom style slope (value per frame) at key `cur`.

    Extremes and end keys get a flat tangent so the curve never overshoots."""
    if prev is None or nxt is None:
        return 0.0
    if (cur.value - prev.value) * (nxt.value - cur.value) <= 0:
        return 0.0
    m = (nxt.value - prev.value) / max(nxt.frame - prev.frame, 1e-9)
    # limit to avoid overshoot (Fritsch-Carlson style)
    s0 = (cur.value - prev.value) / max(cur.frame - prev.frame, 1e-9)
    s1 = (nxt.value - cur.value) / max(nxt.frame - cur.frame, 1e-9)
    lim = 3 * min(abs(s0), abs(s1))
    return math.copysign(min(abs(m), lim), m)
