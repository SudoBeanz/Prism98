"""Animation data: keyframes, channels (one animated number each), animations.

A channel animates one scalar component of one property of one target, e.g.
``object:<id>:position:0`` (position X) or ``material:<id>:color:2`` (blue).
Channels are identified by that string, so they survive undo snapshots and
saving/loading unchanged.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field

import numpy as np

INTERPOLATIONS = {
    "constant": "Constant (stepped)",
    "linear": "Linear",
    "ease_in": "Ease In",
    "ease_out": "Ease Out",
    "ease_in_out": "Ease In Out",
    "bezier": "Cubic Bezier (custom)",
    "smooth": "Smooth (spline)",
}
DEFAULT_BEZIER = (0.42, 0.0, 0.58, 1.0)

# property id -> (label, number of components, component names, target kind, applies-to predicate)
PROPS = {
    "position": ("Position", 3, "XYZ", "object"),
    "rotation": ("Rotation", 3, "XYZ", "object"),
    "scale": ("Scale", 3, "XYZ", "object"),
    "visible": ("Visibility", 1, ("",), "object"),
    "light.intensity": ("Light Intensity", 1, ("",), "object"),
    "light.color": ("Light Colour", 3, "RGB", "object"),
    "camera.focal_length": ("Focal Length", 1, ("",), "object"),
    "material.color": ("Material Colour", 3, "RGB", "material"),
    "material.opacity": ("Opacity", 1, ("",), "material"),
}
BOOL_PROPS = {"visible"}
PROP_ORDER = list(PROPS)


def prop_applies(prop, obj) -> bool:
    if prop in ("position", "rotation", "scale", "visible"):
        return True
    if prop.startswith("light."):
        return obj.kind == "light" and obj.light is not None
    if prop == "camera.focal_length":
        return obj.kind == "camera" and obj.camera is not None
    return False


def channel_id(kind, tid, prop, comp) -> str:
    return f"{kind}:{tid}:{prop}:{comp}"


def parse_channel_id(cid):
    kind, tid, prop, comp = cid.split(":")
    return kind, tid, prop, int(comp)


def channel_label(prop, comp) -> str:
    label, n, names, _ = PROPS[prop]
    return f"{label} {names[comp]}".strip() if n > 1 else label


# ------------------------------------------------------------ value access
def get_value(scene, cid):
    kind, tid, prop, comp = parse_channel_id(cid)
    if kind == "object":
        o = scene.objects.get(tid)
        if o is None:
            return None
        if prop in ("position", "rotation", "scale"):
            return float(getattr(o, prop)[comp])
        if prop == "visible":
            return 1.0 if o.visible else 0.0
        if prop == "light.intensity" and o.light:
            return float(o.light.intensity)
        if prop == "light.color" and o.light:
            return float(o.light.color[comp])
        if prop == "camera.focal_length" and o.camera:
            return float(o.camera.focal_length)
        return None
    m = scene.materials.get(tid)
    if m is None:
        return None
    if prop == "material.color":
        return float(m.base_color[comp])
    if prop == "material.opacity":
        return float(m.opacity)
    return None


def set_value(scene, cid, v):
    kind, tid, prop, comp = parse_channel_id(cid)
    if kind == "object":
        o = scene.objects.get(tid)
        if o is None:
            return False
        if prop in ("position", "rotation", "scale"):
            arr = getattr(o, prop).copy()      # new array: undo snapshots never share it
            arr[comp] = v
            setattr(o, prop, arr)
        elif prop == "visible":
            o.visible = v >= 0.5
        elif prop == "light.intensity" and o.light:
            o.light.intensity = max(float(v), 0.0)
        elif prop == "light.color" and o.light:
            c = list(o.light.color)
            c[comp] = float(np.clip(v, 0, 1))
            o.light.color = tuple(c)
        elif prop == "camera.focal_length" and o.camera:
            o.camera.focal_length = float(np.clip(v, 1.0, 2000.0))
        else:
            return False
        return True
    m = scene.materials.get(tid)
    if m is None:
        return False
    if prop == "material.color":
        c = list(m.base_color)
        c[comp] = float(np.clip(v, 0, 1))
        m.base_color = tuple(c)
    elif prop == "material.opacity":
        m.opacity = float(np.clip(v, 0, 1))
    else:
        return False
    return True


def target_exists(scene, kind, tid):
    return (tid in scene.objects) if kind == "object" else (tid in scene.materials)


def target_name(scene, kind, tid):
    if kind == "object":
        o = scene.objects.get(tid)
        return o.name if o else "(deleted object)"
    m = scene.materials.get(tid)
    return f"Material: {m.name}" if m else "(deleted material)"


# ------------------------------------------------------------------- data
@dataclass
class Keyframe:
    frame: float
    value: float
    interp: str = "ease_in_out"
    bezier: tuple = DEFAULT_BEZIER

    def copy(self):
        return Keyframe(self.frame, self.value, self.interp, tuple(self.bezier))

    def to_list(self):
        return [self.frame, self.value, self.interp, list(self.bezier)]

    @classmethod
    def from_list(cls, d):
        return cls(float(d[0]), float(d[1]), str(d[2]) if len(d) > 2 else "ease_in_out",
                   tuple(float(x) for x in d[3]) if len(d) > 3 else DEFAULT_BEZIER)


@dataclass
class Channel:
    cid: str
    keys: list = field(default_factory=list)
    muted: bool = False
    hidden: bool = False

    @property
    def parts(self):
        return parse_channel_id(self.cid)

    @property
    def is_bool(self):
        return self.parts[2] in BOOL_PROPS

    def sort(self):
        self.keys.sort(key=lambda k: k.frame)

    def frames(self):
        return [k.frame for k in self.keys]

    def key_at(self, frame, tol=1e-4):
        for k in self.keys:
            if abs(k.frame - frame) <= tol:
                return k
        return None

    def copy(self):
        return Channel(self.cid, [k.copy() for k in self.keys], self.muted, self.hidden)

    def to_dict(self):
        return {"cid": self.cid, "keys": [k.to_list() for k in self.keys], "muted": self.muted,
                "hidden": self.hidden}

    @classmethod
    def from_dict(cls, d):
        c = cls(d["cid"], [Keyframe.from_list(k) for k in d.get("keys", [])], bool(d.get("muted", False)),
                bool(d.get("hidden", False)))
        c.sort()
        return c


@dataclass
class Marker:
    frame: float
    name: str = "Marker"


@dataclass
class Animation:
    name: str = "Animation"
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    fps: float = 24.0
    start: float = 1.0
    end: float = 120.0
    loop: bool = True
    speed: float = 1.0
    default_interp: str = "ease_in_out"
    channels: dict = field(default_factory=dict)       # cid -> Channel
    markers: list = field(default_factory=list)
    track_names: dict = field(default_factory=dict)    # "kind:id" -> custom label
    quat_rotation: set = field(default_factory=set)    # object ids interpolated with slerp

    def copy(self):
        a = Animation(self.name, self.id, self.fps, self.start, self.end, self.loop, self.speed,
                      self.default_interp)
        a.channels = {k: c.copy() for k, c in self.channels.items()}
        a.markers = [Marker(m.frame, m.name) for m in self.markers]
        a.track_names = dict(self.track_names)
        a.quat_rotation = set(self.quat_rotation)
        return a

    def channel(self, cid, create=False):
        c = self.channels.get(cid)
        if c is None and create:
            c = Channel(cid)
            self.channels[cid] = c
        return c

    def targets(self):
        """Ordered unique (kind, id) of animated targets."""
        seen = []
        for cid in self.channels:
            kind, tid, _, _ = parse_channel_id(cid)
            if (kind, tid) not in seen:
                seen.append((kind, tid))
        return seen

    def channels_of(self, kind, tid, prop=None):
        out = []
        for cid, c in self.channels.items():
            k, t, p, _ = parse_channel_id(cid)
            if k == kind and t == tid and (prop is None or p == prop):
                out.append(c)
        out.sort(key=lambda c: (PROP_ORDER.index(c.parts[2]) if c.parts[2] in PROP_ORDER else 99, c.parts[3]))
        return out

    def key_range(self):
        fr = [k.frame for c in self.channels.values() for k in c.keys]
        return (min(fr), max(fr)) if fr else (self.start, self.end)

    def to_dict(self):
        return {"name": self.name, "id": self.id, "fps": self.fps, "start": self.start, "end": self.end,
                "loop": self.loop, "speed": self.speed, "default_interp": self.default_interp,
                "channels": [c.to_dict() for c in self.channels.values()],
                "markers": [[m.frame, m.name] for m in self.markers],
                "track_names": self.track_names, "quat_rotation": sorted(self.quat_rotation)}

    @classmethod
    def from_dict(cls, d):
        a = cls(str(d.get("name", "Animation")), str(d.get("id") or uuid.uuid4().hex[:10]),
                float(d.get("fps", 24)), float(d.get("start", 1)), float(d.get("end", 120)),
                bool(d.get("loop", True)), float(d.get("speed", 1.0)), str(d.get("default_interp", "ease_in_out")))
        for cd in d.get("channels", []):
            c = Channel.from_dict(cd)
            a.channels[c.cid] = c
        a.markers = [Marker(float(m[0]), str(m[1])) for m in d.get("markers", [])]
        a.track_names = dict(d.get("track_names", {}))
        a.quat_rotation = set(d.get("quat_rotation", []))
        return a
