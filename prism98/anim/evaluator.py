"""Evaluate animations at any (fractional) frame and apply them to a scene.

Only animated properties are written; everything else in the scene is left
alone. Keyframes are the source of truth: the displayed value of an animated
property is always re-derived from them, so scrubbing, playback and rendering
all agree.
"""
from __future__ import annotations

import bisect

import numpy as np

from ..core import mathutil as mu
from .interp import EASINGS, cubic_bezier, hermite, auto_tangent
from .model import parse_channel_id, set_value, target_exists


def segment_t(k0, t):
    """Eased fraction for the segment starting at keyframe k0."""
    mode = k0.interp
    if mode in EASINGS:
        return EASINGS[mode](t)
    if mode == "bezier":
        return cubic_bezier(t, *k0.bezier)
    if mode == "constant":
        return 0.0
    return t


def eval_channel(ch, frame):
    keys = ch.keys
    if not keys:
        return None
    if frame <= keys[0].frame:
        return keys[0].value
    if frame >= keys[-1].frame:
        return keys[-1].value
    frames = [k.frame for k in keys]
    i = bisect.bisect_right(frames, frame) - 1
    k0, k1 = keys[i], keys[i + 1]
    dt = k1.frame - k0.frame
    if dt <= 1e-12:
        return k1.value
    t = (frame - k0.frame) / dt
    if ch.is_bool or k0.interp == "constant":
        return k0.value
    if k0.interp == "smooth":
        prev = keys[i - 1] if i > 0 else None
        nxt = keys[i + 2] if i + 2 < len(keys) else None
        m0 = auto_tangent(prev, k0, k1)
        m1 = auto_tangent(k0, k1, nxt)
        return hermite(k0.value, k1.value, m0, m1, dt, t)
    return k0.value + (k1.value - k0.value) * segment_t(k0, t)


def _quat_rotation(anim, oid, frame):
    """Shortest-path (slerp) rotation for an object whose rotation is keyed on X, Y and Z."""
    chans = [anim.channels.get(f"object:{oid}:rotation:{i}") for i in range(3)]
    if any(c is None or not c.keys for c in chans):
        return None
    frames = sorted({k.frame for c in chans for k in c.keys})
    if frame <= frames[0] or frame >= frames[-1] or len(frames) < 2:
        return np.array([eval_channel(c, frame) for c in chans])
    i = bisect.bisect_right(frames, frame) - 1
    fa, fb = frames[i], frames[i + 1]
    ea = np.array([eval_channel(c, fa) for c in chans])
    eb = np.array([eval_channel(c, fb) for c in chans])
    lead = next((c.key_at(fa) for c in chans if c.key_at(fa) is not None), None)
    t = (frame - fa) / (fb - fa)
    t = segment_t(lead, t) if lead is not None and lead.interp != "smooth" else t
    if lead is not None and lead.interp == "constant":
        return ea
    qa = mu.quat_from_matrix3(mu.euler_to_matrix3(ea))
    qb = mu.quat_from_matrix3(mu.euler_to_matrix3(eb))
    r = mu.quat_to_matrix3(mu.quat_slerp(qa, qb, t))
    return mu.euler_closest(mu.matrix3_to_euler(r), ea + (eb - ea) * t)


def evaluate(anim, frame):
    """{cid: value} for every unmuted channel at `frame`."""
    out = {}
    for cid, ch in anim.channels.items():
        if ch.muted or not ch.keys:
            continue
        out[cid] = eval_channel(ch, frame)
    for oid in anim.quat_rotation:
        rot = _quat_rotation(anim, oid, frame)
        if rot is not None:
            for i in range(3):
                cid = f"object:{oid}:rotation:{i}"
                if cid in out:
                    out[cid] = float(rot[i])
    return out


def apply(scene, anim, frame):
    """Write the animated values for `frame` into the scene. Returns the set of touched targets."""
    touched = set()
    if anim is None:
        return touched
    for cid, v in evaluate(anim, frame).items():
        kind, tid, _, _ = parse_channel_id(cid)
        if v is None or not target_exists(scene, kind, tid):
            continue
        if set_value(scene, cid, v):
            touched.add((kind, tid))
    return touched
