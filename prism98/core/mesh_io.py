"""Import / export of standard 3D formats using trimesh."""
from __future__ import annotations

import os

import numpy as np

from . import mathutil as mu
from .mesh import Mesh

IMPORT_FILTER = "3D Models (*.obj *.stl *.ply *.glb *.gltf *.off);;All Files (*)"
EXPORT_FORMATS = {
    "OBJ": ".obj", "STL": ".stl", "PLY": ".ply", "GLB (binary glTF)": ".glb", "glTF": ".gltf",
}
EXPORT_FILTER = ";;".join(f"{k} (*{v})" for k, v in EXPORT_FORMATS.items())


def import_file(path: str):
    """Return a list of (name, Mesh, color_or_None)."""
    import trimesh

    loaded = trimesh.load(path, process=False, force=None)
    out = []
    base = os.path.splitext(os.path.basename(path))[0]
    if isinstance(loaded, trimesh.Scene):
        for node_name in loaded.graph.nodes_geometry:
            transform, geom_name = loaded.graph[node_name]
            geom = loaded.geometry[geom_name]
            if not isinstance(geom, trimesh.Trimesh) or len(geom.faces) == 0:
                continue
            g = geom.copy()
            g.apply_transform(transform)
            out.append((str(node_name or geom_name), _mesh_from(g), _color_of(g)))
    elif isinstance(loaded, trimesh.Trimesh):
        out.append((base, _mesh_from(loaded), _color_of(loaded)))
    if not out:
        raise ValueError("No polygon geometry found in the file.")
    return out


def _mesh_from(tm) -> Mesh:
    tm = tm.copy()
    tm.merge_vertices()
    return Mesh.from_trimesh(tm)


def _color_of(tm):
    try:
        vis = tm.visual
        if hasattr(vis, "material") and vis.material is not None:
            mat = vis.material
            c = getattr(mat, "baseColorFactor", None)
            if c is None:
                c = getattr(mat, "diffuse", None)
            if c is not None:
                c = np.asarray(c, dtype=float).ravel()[:3]
                if c.max() > 1.0:
                    c = c / 255.0
                return tuple(float(x) for x in c)
        if hasattr(vis, "face_colors") and vis.kind == "face":
            c = np.asarray(vis.face_colors)[:, :3].mean(axis=0) / 255.0
            return tuple(float(x) for x in c)
    except Exception:
        pass
    return None


def export_file(path: str, items):
    """items: list of (name, Mesh, world_matrix, srgb_color_or_None)."""
    import trimesh

    ext = os.path.splitext(path)[1].lower()
    if not items:
        raise ValueError("Nothing to export.")
    if ext in (".stl", ".ply") or len(items) == 1 and ext not in (".glb", ".gltf", ".obj"):
        meshes = [m.transformed(w) for _, m, w, _ in items]
        merged = Mesh.merge(meshes)
        tm = merged.to_trimesh()
        tm.export(path)
        return
    sc = trimesh.Scene()
    for name, mesh, world, color in items:
        tm = mesh.transformed(world).to_trimesh()
        if color is not None:
            rgba = (np.array(list(color) + [1.0]) * 255).astype(np.uint8)
            tm.visual = trimesh.visual.TextureVisuals(
                material=trimesh.visual.material.PBRMaterial(baseColorFactor=rgba, name=name))
        sc.add_geometry(tm, node_name=name, geom_name=name)
    sc.export(path)
