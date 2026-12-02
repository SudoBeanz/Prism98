"""Scene graph: objects, collections, materials, environment and render settings."""
from __future__ import annotations

import copy
import math
import uuid
from dataclasses import dataclass, field, asdict, fields

import numpy as np

from . import mathutil as mu
from .environment import Environment
from .material import Material
from .mesh import Mesh

OBJECT_KINDS = ("mesh", "terrain", "light", "camera", "group")
LIGHT_TYPES = {"point": "Point Light", "sun": "Sun Light", "spot": "Spotlight", "area": "Area Light"}


def new_id() -> str:
    return uuid.uuid4().hex[:12]


@dataclass
class LightData:
    type: str = "point"
    color: tuple = (1.0, 0.95, 0.85)
    intensity: float = 40.0
    range: float = 0.0              # 0 = unlimited
    spot_angle: float = 40.0        # full cone angle in degrees
    spot_blend: float = 0.2
    size: float = 1.0               # area light size / soft shadow radius
    shadows: bool = True
    softness: float = 1.0

    def copy(self):
        return LightData(**asdict(self))


@dataclass
class CameraData:
    focal_length: float = 35.0      # mm, 36mm sensor width
    sensor_width: float = 36.0
    dof: bool = False
    fstop: float = 2.8
    focus_distance: float = 10.0
    res_x: int = 1280
    res_y: int = 720
    near: float = 0.05
    far: float = 2000.0

    def copy(self):
        return CameraData(**asdict(self))

    def hfov(self) -> float:
        return math.degrees(2 * math.atan(self.sensor_width / (2 * self.focal_length)))

    def vfov(self, aspect: float | None = None) -> float:
        aspect = aspect or (self.res_x / max(self.res_y, 1))
        return math.degrees(2 * math.atan(math.tan(math.radians(self.hfov()) / 2) / aspect))

    @staticmethod
    def focal_from_hfov(hfov_deg: float, sensor: float = 36.0) -> float:
        return sensor / (2 * math.tan(math.radians(hfov_deg) / 2))


@dataclass
class RenderSettings:
    width: int = 1280
    height: int = 720
    use_camera_resolution: bool = True
    quality: str = "good"           # draft | good | high | ultra
    antialiasing: int = 8           # samples (passes)
    shadows: bool = True
    ambient_occlusion: bool = True
    ao_strength: float = 0.8
    ao_radius: float = 0.6
    reflections: bool = True
    fog: bool = True
    clouds: bool = True

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        r = cls()
        names = {f.name for f in fields(cls)}
        for k, v in (d or {}).items():
            if k in names:
                setattr(r, k, type(getattr(r, k))(v))
        return r


@dataclass
class Collection:
    name: str
    visible: bool = True
    expanded: bool = True


class SceneObject:
    def __init__(self, name: str, kind: str = "mesh", mesh: Mesh | None = None):
        self.id = new_id()
        self.name = name
        self.kind = kind
        self.position = np.zeros(3)
        self.rotation = np.zeros(3)     # degrees XYZ
        self.scale = np.ones(3)
        self.parent: str | None = None
        self.collection = "Collection"
        self.visible = True
        self.locked = False
        self.expanded = True
        self.material: str | None = None
        self.mesh = mesh
        self.shading = "auto"            # flat | smooth | auto
        self.smooth_angle = 40.0
        self.cast_shadows = True
        self.light: LightData | None = None
        self.camera: CameraData | None = None
        self.terrain = None              # TerrainSettings
        self.primitive = None            # source primitive type for info

    # -------------------------------------------------------------- copying
    def clone(self, new_identity: bool = False) -> "SceneObject":
        o = SceneObject.__new__(SceneObject)
        o.__dict__.update(self.__dict__)
        o.position = self.position.copy()
        o.rotation = self.rotation.copy()
        o.scale = self.scale.copy()
        o.light = self.light.copy() if self.light else None
        o.camera = self.camera.copy() if self.camera else None
        o.terrain = self.terrain.copy() if self.terrain is not None else None
        if new_identity:
            o.id = new_id()
        return o

    def local_matrix(self) -> np.ndarray:
        return mu.compose(self.position, self.rotation, self.scale)

    def set_from_matrix(self, m: np.ndarray):
        p, r, s = mu.decompose(m)
        self.position, self.rotation, self.scale = p, r, s

    @property
    def is_renderable_mesh(self) -> bool:
        return self.kind in ("mesh", "terrain") and self.mesh is not None


class Scene:
    def __init__(self):
        self.objects: dict[str, SceneObject] = {}
        self.order: list[str] = []
        self.collections: list[Collection] = [Collection("Collection")]
        self.materials: dict[str, Material] = {}
        self.environment = Environment()
        self.render = RenderSettings()
        self.active_camera: str | None = None
        self.grid_size = 1.0
        self.grid_extent = 40
        self.animations = []            # list[prism98.anim.model.Animation]
        self.active_animation = None    # id of the animation shown in the timeline

    # ------------------------------------------------------------ objects
    def add(self, obj: SceneObject, parent: str | None = None):
        if parent is not None:
            obj.parent = parent
        if obj.collection not in [c.name for c in self.collections]:
            self.collections.append(Collection(obj.collection))
        self.objects[obj.id] = obj
        self.order.append(obj.id)
        if obj.kind == "camera" and self.active_camera is None:
            self.active_camera = obj.id
        return obj

    def remove(self, oid: str):
        obj = self.objects.pop(oid, None)
        if obj is None:
            return
        self.order.remove(oid)
        for child in self.children(oid):
            # keep children alive: reparent to grandparent keeping world transform
            w = self.world_matrix(child.id, ignore_parent=oid, parent_obj=obj)
            child.parent = obj.parent
            self.set_world_matrix(child.id, w)
        if self.active_camera == oid:
            cams = [o.id for o in self.objects.values() if o.kind == "camera"]
            self.active_camera = cams[0] if cams else None

    def get(self, oid):
        return self.objects.get(oid)

    def children(self, oid):
        return [self.objects[i] for i in self.order if self.objects[i].parent == oid]

    def roots(self, collection: str | None = None):
        out = []
        for i in self.order:
            o = self.objects[i]
            if o.parent is None or o.parent not in self.objects:
                if collection is None or o.collection == collection:
                    out.append(o)
        return out

    def descendants(self, oid):
        out = []
        stack = [oid]
        while stack:
            cur = stack.pop()
            for c in self.children(cur):
                out.append(c)
                stack.append(c.id)
        return out

    def ancestors(self, oid):
        out = []
        o = self.objects.get(oid)
        seen = set()
        while o is not None and o.parent and o.parent in self.objects and o.parent not in seen:
            seen.add(o.parent)
            o = self.objects[o.parent]
            out.append(o)
        return out

    def world_matrix(self, oid, ignore_parent=None, parent_obj=None) -> np.ndarray:
        o = self.objects.get(oid)
        if o is None:
            return np.eye(4)
        m = o.local_matrix()
        pid = o.parent
        guard = 0
        while pid and guard < 256:
            guard += 1
            p = self.objects.get(pid)
            if p is None and pid == ignore_parent:
                p = parent_obj
            if p is None:
                break
            m = p.local_matrix() @ m
            pid = p.parent
        return m

    def parent_world(self, oid) -> np.ndarray:
        o = self.objects.get(oid)
        if o is None or not o.parent or o.parent not in self.objects:
            return np.eye(4)
        return self.world_matrix(o.parent)

    def set_world_matrix(self, oid, m):
        o = self.objects[oid]
        pw = self.parent_world(oid)
        ref = o.rotation.copy()
        o.set_from_matrix(np.linalg.inv(pw) @ m)
        o.rotation = mu.euler_closest(o.rotation, ref)

    def world_position(self, oid) -> np.ndarray:
        return self.world_matrix(oid)[:3, 3].copy()

    def is_visible(self, oid) -> bool:
        o = self.objects.get(oid)
        if o is None or not o.visible:
            return False
        for a in self.ancestors(oid):
            if not a.visible:
                return False
        root = (self.ancestors(oid) or [o])[-1]
        for c in self.collections:
            if c.name == root.collection and not c.visible:
                return False
        return True

    def is_locked(self, oid) -> bool:
        o = self.objects.get(oid)
        if o is None:
            return True
        if o.locked:
            return True
        return any(a.locked for a in self.ancestors(oid))

    def reparent(self, oid, new_parent):
        if oid == new_parent:
            return False
        if new_parent and oid in [a.id for a in self.ancestors(new_parent)] + [new_parent]:
            return False
        if new_parent and new_parent in [d.id for d in self.descendants(oid)]:
            return False
        w = self.world_matrix(oid)
        self.objects[oid].parent = new_parent
        self.set_world_matrix(oid, w)
        return True

    def unique_name(self, base: str) -> str:
        names = {o.name for o in self.objects.values()}
        if base not in names:
            return base
        stem = base.rstrip("0123456789 .")
        stem = stem or base
        i = 1
        while True:
            cand = f"{stem} {i}"
            if cand not in names:
                return cand
            i += 1

    def unique_material_name(self, base: str) -> str:
        names = {m.name for m in self.materials.values()}
        if base not in names:
            return base
        i = 1
        while f"{base} {i}" in names:
            i += 1
        return f"{base} {i}"

    def world_bounds(self, oid):
        o = self.objects.get(oid)
        if o is None:
            return None
        w = self.world_matrix(oid)
        if o.is_renderable_mesh and o.mesh.n_verts:
            lo, hi = o.mesh.bounds()
            corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
            pts = mu.transform_points(w, corners)
            return pts.min(axis=0), pts.max(axis=0)
        p = w[:3, 3]
        return p - 0.5, p + 0.5

    def material_of(self, obj: SceneObject) -> Material | None:
        if obj.material and obj.material in self.materials:
            return self.materials[obj.material]
        return None

    # ----------------------------------------------------------- snapshots
    def snapshot(self) -> dict:
        """A cheap copy of the whole scene (meshes are shared, they are immutable)."""
        return {
            "objects": {k: v.clone() for k, v in self.objects.items()},
            "order": list(self.order),
            "collections": [copy.copy(c) for c in self.collections],
            "materials": {k: v.copy() for k, v in self.materials.items()},
            "environment": self.environment.copy(),
            "render": RenderSettings.from_dict(self.render.to_dict()),
            "active_camera": self.active_camera,
            "grid": (self.grid_size, self.grid_extent),
            "animations": [a.copy() for a in self.animations],
            "active_animation": self.active_animation,
        }

    def restore(self, snap: dict):
        self.objects = {k: v.clone() for k, v in snap["objects"].items()}
        self.order = list(snap["order"])
        self.collections = [copy.copy(c) for c in snap["collections"]]
        self.materials = {k: v.copy() for k, v in snap["materials"].items()}
        self.environment = snap["environment"].copy()
        self.render = RenderSettings.from_dict(snap["render"].to_dict())
        self.active_camera = snap["active_camera"]
        self.grid_size, self.grid_extent = snap["grid"]
        self.animations = [a.copy() for a in snap.get("animations", [])]
        self.active_animation = snap.get("active_animation")
