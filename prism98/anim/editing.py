"""Keyframe editing operations. Selections are sets of (channel_id, frame)."""
from __future__ import annotations

import numpy as np

from .model import (Keyframe, Animation, PROPS, BOOL_PROPS, channel_id, get_value, parse_channel_id,
                    prop_applies, DEFAULT_BEZIER)

TOL = 1e-4


def _round(f, snap):
    return float(round(f)) if snap else float(f)


def insert_value(anim: Animation, cid, frame, value, interp=None):
    """Create or update a key. Rotation keys are unwrapped (+-360) to the nearest neighbour so
    interpolation always takes the short way round."""
    ch = anim.channel(cid, create=True)
    kind, tid, prop, comp = parse_channel_id(cid)
    if prop == "rotation" and ch.keys:
        ref = None
        before = [k for k in ch.keys if k.frame < frame - TOL]
        after = [k for k in ch.keys if k.frame > frame + TOL]
        if before:
            ref = before[-1].value
        elif after:
            ref = after[0].value
        if ref is not None:
            value = ref + ((value - ref + 180.0) % 360.0) - 180.0
    if prop in BOOL_PROPS:
        value = 1.0 if value >= 0.5 else 0.0
    k = ch.key_at(frame)
    if k is not None:
        k.value = float(value)
        if interp:
            k.interp = interp
        return k
    if interp is None:
        prev = [k for k in ch.keys if k.frame < frame]
        interp = prev[-1].interp if prev else anim.default_interp
    k = Keyframe(float(frame), float(value), "constant" if prop in BOOL_PROPS else interp)
    ch.keys.append(k)
    ch.sort()
    return k


def key_property(anim, scene, kind, tid, prop, frame, comps=None):
    """Key the current value of a property (all components unless `comps`)."""
    n = PROPS[prop][1]
    cids = []
    for c in (range(n) if comps is None else comps):
        cid = channel_id(kind, tid, prop, c)
        v = get_value(scene, cid)
        if v is None:
            continue
        insert_value(anim, cid, frame, v)
        cids.append(cid)
    return cids


def object_props(obj, include_material=False):
    props = [p for p in ("position", "rotation", "scale", "visible", "light.intensity", "light.color",
                         "camera.focal_length") if prop_applies(p, obj)]
    return props


def key_object(anim, scene, oid, frame, props=None):
    obj = scene.objects[oid]
    props = props or ["position", "rotation", "scale"]
    out = []
    for p in props:
        if p.startswith("material."):
            if obj.material and obj.material in scene.materials:
                out += key_property(anim, scene, "material", obj.material, p, frame)
        elif prop_applies(p, obj):
            out += key_property(anim, scene, "object", oid, p, frame)
    return out


def delete_keys_at(anim, cids, frame):
    n = 0
    for cid in cids:
        ch = anim.channels.get(cid)
        if ch is None:
            continue
        before = len(ch.keys)
        ch.keys = [k for k in ch.keys if abs(k.frame - frame) > TOL]
        n += before - len(ch.keys)
    _drop_empty(anim)
    return n


def _drop_empty(anim):
    for cid in [c for c, ch in anim.channels.items() if not ch.keys]:
        anim.channels.pop(cid)


def selected_keys(anim, sel):
    out = []
    for cid, f in sel:
        ch = anim.channels.get(cid)
        if ch is None:
            continue
        k = ch.key_at(f)
        if k is not None:
            out.append((cid, k))
    return out


def delete_keys(anim, sel):
    by = {}
    for cid, f in sel:
        by.setdefault(cid, []).append(f)
    n = 0
    for cid, frames in by.items():
        ch = anim.channels.get(cid)
        if ch is None:
            continue
        keep = [k for k in ch.keys if not any(abs(k.frame - f) <= TOL for f in frames)]
        n += len(ch.keys) - len(keep)
        ch.keys = keep
    _drop_empty(anim)
    return n


def _place(anim, moved, snap):
    """Insert (cid, Keyframe) items, overwriting existing keys on the same frame."""
    new_sel = set()
    for cid, k in moved:
        ch = anim.channel(cid, create=True)
        k.frame = _round(k.frame, snap)
        ch.keys = [x for x in ch.keys if abs(x.frame - k.frame) > TOL]
        ch.keys.append(k)
        ch.sort()
        new_sel.add((cid, k.frame))
    return new_sel


def move_keys(anim, sel, dframe, snap=True):
    items = selected_keys(anim, sel)
    for cid, k in items:
        anim.channels[cid].keys.remove(k)
    moved = []
    for cid, k in items:
        k.frame = k.frame + dframe
        moved.append((cid, k))
    return _place(anim, moved, snap)


def set_key_frame_value(anim, cid, frame, new_frame=None, new_value=None, snap=True):
    ch = anim.channels.get(cid)
    k = ch.key_at(frame) if ch else None
    if k is None:
        return None
    if new_value is not None:
        k.value = 1.0 if (ch.is_bool and new_value >= 0.5) else (0.0 if ch.is_bool else float(new_value))
    if new_frame is not None:
        ch.keys.remove(k)
        k.frame = new_frame
        _place(anim, [(cid, k)], snap)
    return (cid, k.frame)


def copy_keys(anim, sel):
    items = selected_keys(anim, sel)
    if not items:
        return None
    f0 = min(k.frame for _, k in items)
    return [(cid, k.frame - f0, k.copy()) for cid, k in items]


def paste_keys(anim, clip, frame, snap=True):
    moved = []
    for cid, rel, k in clip:
        nk = k.copy()
        nk.frame = frame + rel
        moved.append((cid, nk))
    return _place(anim, moved, snap)


def duplicate_keys(anim, sel, at_frame=None, snap=True):
    clip = copy_keys(anim, sel)
    if not clip:
        return set()
    items = selected_keys(anim, sel)
    lo = min(k.frame for _, k in items)
    hi = max(k.frame for _, k in items)
    if at_frame is None or lo - TOL <= at_frame <= hi + TOL:
        at_frame = hi + max(1.0, (hi - lo) * 0 + 10.0)
    return paste_keys(anim, clip, at_frame, snap)


def scale_keys(anim, sel, factor, pivot=None, snap=True):
    items = selected_keys(anim, sel)
    if not items:
        return set()
    if pivot is None:
        pivot = min(k.frame for _, k in items)
    for cid, k in items:
        anim.channels[cid].keys.remove(k)
    moved = []
    for cid, k in items:
        k.frame = pivot + (k.frame - pivot) * factor
        moved.append((cid, k))
    return _place(anim, moved, snap)


REVERSE_INTERP = {"ease_in": "ease_out", "ease_out": "ease_in"}


def reverse_keys(anim, sel, snap=True):
    """Mirror the timing of the selected keys inside their own span (plays the section backwards)."""
    items = selected_keys(anim, sel)
    if not items:
        return set()
    lo = min(k.frame for _, k in items)
    hi = max(k.frame for _, k in items)
    by = {}
    for cid, k in items:
        by.setdefault(cid, []).append(k)
    moved = []
    for cid, ks in by.items():
        ks.sort(key=lambda k: k.frame)
        ch = anim.channels[cid]
        for k in ks:
            ch.keys.remove(k)
        # segment interpolation lives on the segment's first key; after mirroring the segment
        # between old keys j and j+1 starts at the mirrored key j+1
        old_interp = [(k.interp, k.bezier) for k in ks]
        new = []
        for j, k in enumerate(ks):
            nk = k.copy()
            nk.frame = lo + hi - k.frame
            new.append(nk)
        for j in range(len(ks) - 1):
            mode, bz = old_interp[j]
            target = new[j + 1]
            target.interp = REVERSE_INTERP.get(mode, mode)
            x1, y1, x2, y2 = bz
            target.bezier = (1 - x2, 1 - y2, 1 - x1, 1 - y1)
        moved += [(cid, k) for k in new]
    return _place(anim, moved, snap)


def repeat_keys(anim, sel, times=1, snap=True):
    items = selected_keys(anim, sel)
    if not items:
        return set()
    lo = min(k.frame for _, k in items)
    hi = max(k.frame for _, k in items)
    span = max(hi - lo, 1.0)
    out = set(sel)
    for r in range(1, int(times) + 1):
        moved = []
        for cid, k in items:
            nk = k.copy()
            nk.frame = k.frame + span * r
            moved.append((cid, nk))
        out |= _place(anim, moved, snap)
    return out


def make_loop(anim, cids, end_frame=None, start_frame=None):
    """Copy each channel's first key value to the end frame so the motion returns seamlessly."""
    end_frame = anim.end if end_frame is None else end_frame
    out = set()
    for cid in cids:
        ch = anim.channels.get(cid)
        if ch is None or not ch.keys:
            continue
        first = ch.keys[0] if start_frame is None else (ch.key_at(start_frame) or ch.keys[0])
        k = ch.key_at(end_frame)
        if k is None:
            k = first.copy()
            k.frame = float(end_frame)
            ch.keys.append(k)
            ch.sort()
        else:
            k.value = first.value
        out.add((cid, float(end_frame)))
    return out


def set_interp(anim, sel, mode, bezier=None):
    n = 0
    for cid, k in selected_keys(anim, sel):
        if anim.channels[cid].is_bool:
            continue
        k.interp = mode
        if bezier is not None:
            k.bezier = tuple(bezier)
        n += 1
    return n


def all_keys(anim, cids=None):
    out = set()
    for cid, ch in anim.channels.items():
        if cids is not None and cid not in cids:
            continue
        for k in ch.keys:
            out.add((cid, k.frame))
    return out


def neighbour_key_frame(anim, frame, direction, cids=None):
    frames = sorted({k.frame for cid, ch in anim.channels.items() if cids is None or cid in cids
                     for k in ch.keys})
    if direction > 0:
        nxt = [f for f in frames if f > frame + TOL]
        return nxt[0] if nxt else None
    prv = [f for f in frames if f < frame - TOL]
    return prv[-1] if prv else None
