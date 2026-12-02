"""Native project format (.prism98): a zip containing scene.json, meshes.npz and textures."""
from __future__ import annotations

import io
import json
import os
import zipfile
import hashlib
from pathlib import Path

import numpy as np

from .environment import Environment
from .material import Material
from .mesh import Mesh
from .scene import Scene, SceneObject, Collection, LightData, CameraData, RenderSettings

FORMAT_VERSION = 1
EXTENSION = ".prism98"


def _texture_cache_dir() -> Path:
    base = Path(os.environ.get("APPDATA", Path.home())) / "Prism98" / "textures"
    base.mkdir(parents=True, exist_ok=True)
    return base


def save_project(scene: Scene, path: str, extra: dict | None = None):
    from ..terrain.generator import TerrainSettings  # noqa: F401 (type only)

    meshes = {}
    objs = []
    for oid in scene.order:
        o = scene.objects[oid]
        d = {
            "id": o.id, "name": o.name, "kind": o.kind,
            "position": o.position.tolist(), "rotation": o.rotation.tolist(), "scale": o.scale.tolist(),
            "parent": o.parent, "collection": o.collection, "visible": o.visible, "locked": o.locked,
            "expanded": o.expanded, "material": o.material, "shading": o.shading,
            "smooth_angle": o.smooth_angle, "cast_shadows": o.cast_shadows, "primitive": o.primitive,
        }
        if o.mesh is not None:
            key = f"m{len(meshes)}"
            meshes[key] = o.mesh
            d["mesh"] = key
        if o.light:
            d["light"] = o.light.__dict__.copy()
        if o.camera:
            d["camera"] = o.camera.__dict__.copy()
        if o.terrain is not None:
            d["terrain"] = o.terrain.to_dict()
        objs.append(d)

    textures = {}
    mats = []
    for m in scene.materials.values():
        md = m.to_dict()
        for key in ("texture_path", "normal_map_path"):
            p = md.get(key)
            if p and os.path.isfile(p):
                data = Path(p).read_bytes()
                name = hashlib.sha1(data).hexdigest()[:16] + Path(p).suffix.lower()
                textures[name] = data
                md[key + "_embedded"] = name
        mats.append(md)

    doc = {
        "format": "prism98", "version": FORMAT_VERSION,
        "objects": objs, "materials": mats,
        "collections": [c.__dict__.copy() for c in scene.collections],
        "environment": scene.environment.to_dict(),
        "render": scene.render.to_dict(),
        "active_camera": scene.active_camera,
        "grid": [scene.grid_size, scene.grid_extent],
        "animations": [a.to_dict() for a in getattr(scene, "animations", [])],
        "active_animation": getattr(scene, "active_animation", None),
        "extra": extra or {},
    }
    arrays = {}
    for key, mesh in meshes.items():
        arrays[f"{key}_v"] = mesh.vertices.astype(np.float64)
        arrays[f"{key}_l"] = mesh.loops.astype(np.int32 if mesh.n_verts < 2 ** 31 else np.int64)
        arrays[f"{key}_s"] = mesh.starts.astype(np.int64)
    buf = io.BytesIO()
    np.savez_compressed(buf, **arrays)

    tmp = path + ".tmp"
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("scene.json", json.dumps(doc, indent=1))
        z.writestr("meshes.npz", buf.getvalue())
        for name, data in textures.items():
            z.writestr(f"textures/{name}", data)
    os.replace(tmp, path)


def load_project(path: str) -> tuple[Scene, dict]:
    from ..terrain.generator import TerrainSettings

    with zipfile.ZipFile(path, "r") as z:
        doc = json.loads(z.read("scene.json").decode("utf-8"))
        if doc.get("format") != "prism98":
            raise ValueError("Not a Prism98 project file.")
        arrays = np.load(io.BytesIO(z.read("meshes.npz")))
        tex_dir = _texture_cache_dir()
        for name in z.namelist():
            if name.startswith("textures/") and not name.endswith("/"):
                target = tex_dir / Path(name).name
                if not target.exists():
                    target.write_bytes(z.read(name))

    scene = Scene()
    scene.collections = [Collection(**c) for c in doc.get("collections", [])] or [Collection("Collection")]
    for md in doc.get("materials", []):
        for key in ("texture_path", "normal_map_path"):
            emb = md.get(key + "_embedded")
            if emb and not (md.get(key) and os.path.isfile(md[key])):
                md[key] = str(_texture_cache_dir() / emb)
        m = Material.from_dict(md)
        scene.materials[m.id] = m
    for d in doc.get("objects", []):
        mesh = None
        if "mesh" in d:
            k = d["mesh"]
            mesh = Mesh(arrays[f"{k}_v"], loops=arrays[f"{k}_l"].astype(np.int64), starts=arrays[f"{k}_s"])
        o = SceneObject(d["name"], d["kind"], mesh)
        o.id = d["id"]
        o.position = np.array(d["position"], dtype=float)
        o.rotation = np.array(d["rotation"], dtype=float)
        o.scale = np.array(d["scale"], dtype=float)
        o.parent = d.get("parent")
        o.collection = d.get("collection", "Collection")
        o.visible = d.get("visible", True)
        o.locked = d.get("locked", False)
        o.expanded = d.get("expanded", True)
        o.material = d.get("material")
        o.shading = d.get("shading", "auto")
        o.smooth_angle = d.get("smooth_angle", 40.0)
        o.cast_shadows = d.get("cast_shadows", True)
        o.primitive = d.get("primitive")
        if "light" in d:
            o.light = LightData(**d["light"])
        if "camera" in d:
            o.camera = CameraData(**d["camera"])
        if "terrain" in d:
            o.terrain = TerrainSettings.from_dict(d["terrain"])
        scene.objects[o.id] = o
        scene.order.append(o.id)
        if o.collection not in [c.name for c in scene.collections]:
            scene.collections.append(Collection(o.collection))
    scene.environment = Environment.from_dict(doc.get("environment"))
    scene.render = RenderSettings.from_dict(doc.get("render"))
    scene.active_camera = doc.get("active_camera")
    g = doc.get("grid", [1.0, 40])
    scene.grid_size, scene.grid_extent = float(g[0]), int(g[1])
    from ..anim.model import Animation
    scene.animations = [Animation.from_dict(a) for a in doc.get("animations", [])]
    scene.active_animation = doc.get("active_animation")
    return scene, doc.get("extra", {})
