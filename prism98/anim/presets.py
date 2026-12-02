"""Animation presets. Each one writes ordinary, editable keyframes."""
from __future__ import annotations

import numpy as np

from ..core import mathutil as mu
from .editing import insert_value
from .model import channel_id, get_value

PRESETS = {
    "bounce": ("Bounce", "Hops up and lands with a squash-free ease (position Y).", 30, 2.0),
    "shake": ("Shake", "Quick side-to-side jitter (position X/Z).", 20, 0.2),
    "rotate": ("Rotate 360°", "One full turn around Y at constant speed.", 60, 360.0),
    "forward": ("Move Forward", "Slides forward along the object's facing (-Z) direction.", 40, 4.0),
    "backward": ("Move Backward", "Slides backward along the object's +Z direction.", 40, 4.0),
    "scale_up": ("Scale Up", "Grows from the current size by the amount factor.", 24, 1.5),
    "scale_down": ("Scale Down", "Shrinks from the current size to amount × size.", 24, 0.5),
    "fade_in": ("Fade In", "Material opacity 0 → 1 (creates a material if needed).", 24, 1.0),
    "fade_out": ("Fade Out", "Material opacity 1 → 0 (creates a material if needed).", 24, 1.0),
    "pulse": ("Pulse", "Scale up and back down, loop-friendly.", 24, 1.15),
}


def apply_preset(anim, scene, oid, name, frame, duration=None, amount=None, ensure_material=None):
    """Returns the channel ids that received keys."""
    label, _, d_dur, d_amt = PRESETS[name]
    dur = float(duration or d_dur)
    amt = float(d_amt if amount is None else amount)
    o = scene.objects[oid]
    f0 = float(frame)
    f1 = f0 + dur
    cids = set()

    def key(prop, comp, f, v, interp=None, kind="object", tid=oid):
        cid = channel_id(kind, tid, prop, comp)
        insert_value(anim, cid, f, v, interp)
        cids.add(cid)

    pos = o.position.copy()
    scl = o.scale.copy()
    rot = o.rotation.copy()
    if name == "bounce":
        key("position", 1, f0, pos[1], "ease_out")
        key("position", 1, f0 + dur / 2, pos[1] + amt, "ease_in")
        key("position", 1, f1, pos[1], "ease_out")
    elif name == "shake":
        rng = np.random.default_rng(7)
        steps = max(4, int(dur / 2))
        for i in range(steps + 1):
            f = f0 + dur * i / steps
            off = np.zeros(3) if i in (0, steps) else rng.uniform(-amt, amt, 3)
            key("position", 0, f, pos[0] + off[0], "linear")
            key("position", 2, f, pos[2] + off[2], "linear")
    elif name == "rotate":
        key("rotation", 1, f0, rot[1], "linear")
        ch = anim.channels[channel_id("object", oid, "rotation", 1)]
        k = ch.key_at(f1)
        if k is None:
            from .model import Keyframe
            ch.keys.append(Keyframe(f1, rot[1] + amt, "linear"))   # no unwrapping: a real full turn
            ch.sort()
        else:
            k.value = rot[1] + amt
        cids.add(ch.cid)
    elif name in ("forward", "backward"):
        w = mu.compose(pos, rot, np.ones(3))
        d = -w[:3, 2] if name == "forward" else w[:3, 2]
        d = mu.normalize(d) * amt
        for c in range(3):
            key("position", c, f0, pos[c])
            key("position", c, f1, pos[c] + d[c])
    elif name in ("scale_up", "scale_down"):
        for c in range(3):
            key("scale", c, f0, scl[c])
            key("scale", c, f1, scl[c] * amt)
    elif name == "pulse":
        for c in range(3):
            key("scale", c, f0, scl[c])
            key("scale", c, f0 + dur / 2, scl[c] * amt)
            key("scale", c, f1, scl[c])
    elif name in ("fade_in", "fade_out"):
        mid = o.material if (o.material in scene.materials) else (ensure_material() if ensure_material else None)
        if mid is None:
            return set()
        a, b = (0.0, amt) if name == "fade_in" else (amt, 0.0)
        key("material.opacity", 0, f0, a, kind="material", tid=mid)
        key("material.opacity", 0, f1, b, kind="material", tid=mid)
    return cids
