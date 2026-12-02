"""Scene operations invoked by menus, toolbars, shortcuts and the command palette.

Each function performs one undoable action on a Document. Problems that the
user should hear about are raised as OpError with a friendly message.
"""
from __future__ import annotations

import numpy as np

from ..core import mathutil as mu
from ..core.material import Material, make_preset, preset_library
from ..core.mesh import Mesh
from ..core.scene import SceneObject, LightData, CameraData, LIGHT_TYPES, Collection
from ..modeling import editops
from ..modeling.booleans import boolean as mesh_boolean
from ..modeling.editops import EditError
from ..modeling.primitives import PRIMITIVES, make_primitive
from ..terrain.generator import settings_for_preset, generate_mesh, PRESETS as TERRAIN_PRESETS


class OpError(Exception):
    pass


def _err(exc):
    raise OpError(str(exc)) from exc


# ------------------------------------------------------------------ helpers
def _active_collection(doc) -> str:
    name = getattr(doc, "active_collection", None)
    names = [c.name for c in doc.scene.collections]
    if name in names:
        return name
    return names[0] if names else "Collection"


def _add_object(doc, obj: SceneObject, label: str):
    obj.collection = _active_collection(doc)
    doc.scene.add(obj)
    if doc.mode == "edit":
        doc.exit_edit()
    doc.select([obj.id])
    doc.commit(label)
    return obj


def find_or_create_material(doc, preset_name: str) -> str:
    for m in doc.scene.materials.values():
        if m.name == preset_name:
            return m.id
    m = make_preset(preset_name)
    doc.scene.materials[m.id] = m
    return m.id


# ----------------------------------------------------------------- creation
def add_primitive(doc, kind: str, at=(0.0, 0.0, 0.0)):
    label, _ = PRIMITIVES[kind]
    mesh = make_primitive(kind)
    o = SceneObject(doc.scene.unique_name(label), "mesh", mesh)
    o.primitive = kind
    lo, _ = mesh.bounds()
    at = np.asarray(at, dtype=float)
    o.position = at + np.array([0.0, -lo[1] if kind not in ("plane", "circle") else 0.0, 0.0])
    return _add_object(doc, o, f"Add {label}")


def add_terrain(doc, preset: str = "mountains", seed: int | None = None):
    if seed is None:
        seed = int(np.random.default_rng().integers(1, 9999))
    s = settings_for_preset(preset, seed)
    mesh = generate_mesh(s)
    o = SceneObject(doc.scene.unique_name(TERRAIN_PRESETS.get(preset, "Terrain")), "terrain", mesh)
    o.terrain = s
    o.shading = "smooth"
    if preset == "craters":
        mat = "Terrain - Desert"
    elif preset == "island":
        mat = "Terrain - Alpine"
    else:
        mat = "Terrain - Alpine"
    o.material = find_or_create_material(doc, mat)
    return _add_object(doc, o, f"Add Terrain ({TERRAIN_PRESETS.get(preset, preset)})")


def add_water(doc, height: float = 0.3, size: float = 5000.0):
    from ..modeling.primitives import plane
    o = SceneObject(doc.scene.unique_name("Water"), "mesh", plane(size, 1))
    o.primitive = "plane"
    o.position = np.array([0.0, height, 0.0])
    o.cast_shadows = False
    o.material = find_or_create_material(doc, "Ocean")
    return _add_object(doc, o, "Add Water Plane")


def add_light(doc, ltype: str, at=(0.0, 0.0, 0.0)):
    at = np.asarray(at, dtype=float)
    o = SceneObject(doc.scene.unique_name(LIGHT_TYPES[ltype]), "light")
    o.light = LightData(type=ltype)
    if ltype == "sun":
        o.light.intensity = 2.0
        o.light.color = (1.0, 0.97, 0.9)
        o.position = at + np.array([0.0, 12.0, 0.0])
        o.rotation = np.array([-55.0, 35.0, 0.0])
    elif ltype == "point":
        o.position = at + np.array([0.0, 4.0, 0.0])
        o.light.intensity = 40.0
    elif ltype == "spot":
        pos = at + np.array([5.0, 7.0, 5.0])
        o.position = pos
        o.rotation = mu.matrix3_to_euler(mu.rotation_looking(at - pos))
        o.light.intensity = 120.0
    elif ltype == "area":
        o.position = at + np.array([0.0, 5.0, 0.0])
        o.rotation = np.array([-90.0, 0.0, 0.0])
        o.light.intensity = 60.0
        o.light.size = 2.0
    o.cast_shadows = False
    return _add_object(doc, o, f"Add {LIGHT_TYPES[ltype]}")


def add_camera(doc, eye=None, target=None, fov=None):
    o = SceneObject(doc.scene.unique_name("Camera"), "camera")
    o.camera = CameraData()
    eye = np.array([0.0, 4.0, 14.0]) if eye is None else np.asarray(eye, dtype=float)
    target = np.zeros(3) if target is None else np.asarray(target, dtype=float)
    o.position = eye
    o.rotation = mu.matrix3_to_euler(mu.rotation_looking(target - eye))
    o.camera.focus_distance = float(np.linalg.norm(target - eye))
    if fov is not None:
        o.camera.focal_length = CameraData.focal_from_hfov(fov)
    o.cast_shadows = False
    obj = _add_object(doc, o, "Add Camera")
    if doc.scene.active_camera is None:
        doc.scene.active_camera = obj.id
    return obj


def add_group(doc, at=(0.0, 0.0, 0.0)):
    o = SceneObject(doc.scene.unique_name("Group"), "group")
    o.position = np.asarray(at, dtype=float)
    return _add_object(doc, o, "Add Empty Group")


def add_imported(doc, items, path_name="Import"):
    ids = []
    for name, mesh, color in items:
        o = SceneObject(doc.scene.unique_name(name or "Imported"), "mesh", mesh)
        o.collection = _active_collection(doc)
        if color is not None:
            m = Material(name=doc.scene.unique_material_name(f"{o.name} Material"), base_color=color)
            doc.scene.materials[m.id] = m
            o.material = m.id
        doc.scene.add(o)
        ids.append(o.id)
    doc.select(ids)
    doc.commit(f"Import {path_name}")


# ------------------------------------------------------------ manipulation
def _top_level(doc, ids):
    """Selected ids whose ancestors are not also selected."""
    s = set(ids)
    return [i for i in ids if not any(a.id in s for a in doc.scene.ancestors(i))]


def delete_selected(doc):
    ids = list(doc.selection)
    if not ids:
        raise OpError("Nothing is selected.")
    locked = [i for i in ids if doc.scene.is_locked(i)]
    ids = [i for i in ids if i not in locked]
    if not ids:
        raise OpError("The selected objects are locked.")
    allids = set()
    for i in ids:
        allids.add(i)
        allids.update(d.id for d in doc.scene.descendants(i))
    for i in list(allids):
        if i in doc.scene.objects:
            doc.scene.objects.pop(i)
            doc.scene.order.remove(i)
    if doc.scene.active_camera in allids:
        cams = [o.id for o in doc.scene.objects.values() if o.kind == "camera"]
        doc.scene.active_camera = cams[0] if cams else None
    doc.selection = []
    doc.selectionChanged.emit()
    doc.commit(f"Delete {len(allids)} object(s)")


def duplicate_selected(doc, offset=None):
    ids = _top_level(doc, doc.selection)
    if not ids:
        raise OpError("Select something to duplicate.")
    sc = doc.scene
    off = np.array([sc.grid_size, 0.0, 0.0]) if offset is None else np.asarray(offset, dtype=float)
    new_sel = []
    for i in ids:
        mapping = {}
        src_list = [sc.objects[i]] + sc.descendants(i)
        for src in src_list:
            c = src.clone(new_identity=True)
            c.name = sc.unique_name(src.name)
            mapping[src.id] = c
        for src_id, c in mapping.items():
            if c.parent in mapping:
                c.parent = mapping[c.parent].id
            sc.objects[c.id] = c
            sc.order.append(c.id)
        root = mapping[i]
        sc.set_world_matrix(root.id, mu.translation(off) @ sc.world_matrix(i))
        new_sel.append(root.id)
    doc.select(new_sel)
    doc.commit("Duplicate")
    return new_sel


def rename(doc, oid, name):
    o = doc.scene.objects.get(oid)
    name = (name or "").strip()
    if o is None or not name or name == o.name:
        return
    o.name = name
    doc.commit("Rename")


def group_selected(doc):
    ids = _top_level(doc, doc.selection)
    if not ids:
        raise OpError("Select the objects you want to group.")
    sc = doc.scene
    parents = {sc.objects[i].parent for i in ids}
    parent = parents.pop() if len(parents) == 1 else None
    center = np.mean([sc.world_position(i) for i in ids], axis=0)
    g = SceneObject(sc.unique_name("Group"), "group")
    g.collection = sc.objects[ids[0]].collection
    sc.add(g)
    g.parent = parent
    sc.set_world_matrix(g.id, mu.translation(center))
    for i in ids:
        sc.reparent(i, g.id)
    # put the group where the first child was in the order
    sc.order.remove(g.id)
    sc.order.insert(sc.order.index(ids[0]), g.id)
    doc.select([g.id])
    doc.commit("Group")


def ungroup_selected(doc):
    sc = doc.scene
    groups = [o for o in doc.selected_objects() if o.kind == "group"]
    if not groups:
        raise OpError("Select a group to ungroup.")
    released = []
    for g in groups:
        for c in sc.children(g.id):
            sc.reparent(c.id, g.parent)
            c.collection = g.collection
            released.append(c.id)
        sc.objects.pop(g.id)
        sc.order.remove(g.id)
    doc.select(released)
    doc.commit("Ungroup")


def parent_to(doc, child_ids, parent_id):
    changed = False
    for c in child_ids:
        if doc.scene.reparent(c, parent_id):
            if parent_id:
                doc.scene.objects[c].collection = doc.scene.objects[parent_id].collection
            changed = True
    if changed:
        doc.commit("Change Parent")
    return changed


def reset_transform(doc, which="all"):
    objs = doc.selected_objects()
    if not objs:
        raise OpError("Select an object first.")
    for o in objs:
        if which in ("all", "position"):
            o.position = np.zeros(3)
        if which in ("all", "rotation"):
            o.rotation = np.zeros(3)
        if which in ("all", "scale"):
            o.scale = np.ones(3)
    doc.commit(f"Reset {which.title()}")


def apply_transform(doc):
    objs = [o for o in doc.selected_objects() if o.kind == "mesh" and o.mesh is not None]
    if not objs:
        raise OpError("Select mesh objects to apply their rotation and scale.")
    for o in objs:
        m = mu.compose(np.zeros(3), o.rotation, o.scale)
        o.mesh = o.mesh.transformed(m)
        o.rotation = np.zeros(3)
        o.scale = np.ones(3)
    doc.commit("Apply Rotation & Scale")


def mirror_selected(doc, axis: int):
    objs = doc.selected_objects()
    if not objs:
        raise OpError("Select an object to mirror.")
    sc = doc.scene
    center = np.mean([sc.world_position(o.id) for o in objs], axis=0)
    for o in objs:
        if o.mesh is not None and o.kind == "mesh":
            o.mesh = editops.mirror_mesh(o.mesh, axis)
        if len(objs) > 1:
            w = sc.world_matrix(o.id)
            p = w[:3, 3].copy()
            p[axis] = 2 * center[axis] - p[axis]
            w[:3, 3] = p
            sc.set_world_matrix(o.id, w)
    doc.commit(f"Mirror {'XYZ'[axis]}")


def align_selected(doc, axis: int, mode: str):
    objs = doc.selected_objects()
    if len(objs) < 2:
        raise OpError("Select two or more objects. They align to the last one you selected (the active object).")
    sc = doc.scene
    ref = sc.world_bounds(objs[-1].id)
    rv = {"min": ref[0][axis], "max": ref[1][axis], "center": (ref[0][axis] + ref[1][axis]) / 2}[mode]
    for o in objs[:-1]:
        if sc.is_locked(o.id):
            continue
        b = sc.world_bounds(o.id)
        cur = {"min": b[0][axis], "max": b[1][axis], "center": (b[0][axis] + b[1][axis]) / 2}[mode]
        w = sc.world_matrix(o.id)
        w[axis, 3] += rv - cur
        sc.set_world_matrix(o.id, w)
    doc.commit(f"Align {'XYZ'[axis]} {mode}")


def _world_triangles(sc, oid):
    o = sc.objects[oid]
    tris, _ = o.mesh.triangles()
    v = mu.transform_points(sc.world_matrix(oid), o.mesh.vertices)
    return v[tris[:, 0]], v[tris[:, 1]], v[tris[:, 2]]


def drop_to_ground(doc):
    objs = [o for o in doc.selected_objects() if not doc.scene.is_locked(o.id)]
    if not objs:
        raise OpError("Select an unlocked object to land.")
    sc = doc.scene
    ids = {o.id for o in objs}
    for o in objs:
        excl = ids | {d.id for d in sc.descendants(o.id)}
        lo, hi = sc.world_bounds(o.id)
        if o.is_renderable_mesh:
            # lowest vertices
            v = mu.transform_points(sc.world_matrix(o.id), o.mesh.vertices)
            bottom = v[:, 1].min()
            samples = v[v[:, 1] < bottom + max(1e-3, (hi[1] - lo[1]) * 0.02)]
            if len(samples) > 64:
                samples = samples[np.linspace(0, len(samples) - 1, 64).astype(int)]
        else:
            bottom = sc.world_position(o.id)[1]
            samples = np.array([sc.world_position(o.id)])
        best = None
        down = np.array([0.0, -1.0, 0.0])
        for other in sc.objects.values():
            if other.id in excl or not other.is_renderable_mesh or not sc.is_visible(other.id):
                continue
            ob = sc.world_bounds(other.id)
            if ob[0][0] > hi[0] or ob[1][0] < lo[0] or ob[0][2] > hi[2] or ob[1][2] < lo[2]:
                continue
            v0, v1, v2 = _world_triangles(sc, other.id)
            for s in samples:
                origin = np.array([s[0], 1e5, s[2]])
                d = mu.ray_triangles(origin, down, v0, v1, v2)
                d = d[np.isfinite(d)]
                if len(d):
                    # surfaces below the sample's start height
                    ys = 1e5 - d
                    ys = ys[ys <= s[1] + 1e-4 + (bottom - s[1]) + max(hi[1] - lo[1], 0.01) * 0.5]
                    if len(ys):
                        y = ys.max() + (s[1] - bottom)
                        best = y if best is None else max(best, y)
        target = best if best is not None else 0.0
        w = sc.world_matrix(o.id)
        w[1, 3] += target - bottom
        sc.set_world_matrix(o.id, w)
    doc.commit("Land on Surface")


def snap_selected_to_grid(doc):
    objs = doc.selected_objects()
    if not objs:
        raise OpError("Select objects to snap.")
    g = doc.scene.grid_size
    for o in objs:
        o.position = np.round(o.position / g) * g
    doc.commit("Snap to Grid")


def set_visibility(doc, ids, visible: bool):
    for i in ids:
        if i in doc.scene.objects:
            doc.scene.objects[i].visible = visible
    doc.commit("Show" if visible else "Hide")


def unhide_all(doc):
    for o in doc.scene.objects.values():
        o.visible = True
    for c in doc.scene.collections:
        c.visible = True
    doc.commit("Unhide All")


def set_locked(doc, ids, locked: bool):
    for i in ids:
        if i in doc.scene.objects:
            doc.scene.objects[i].locked = locked
    doc.commit("Lock" if locked else "Unlock")


def unlock_all(doc):
    for o in doc.scene.objects.values():
        o.locked = False
    doc.commit("Unlock All")


def set_shading(doc, mode: str):
    objs = [o for o in doc.selected_objects() if o.mesh is not None]
    if not objs:
        raise OpError("Select mesh objects first.")
    for o in objs:
        o.shading = mode
    doc.commit(f"Shade {mode.title()}")


def set_active_camera(doc, oid=None):
    o = doc.scene.objects.get(oid) if oid else doc.active
    if o is None or o.kind != "camera":
        raise OpError("Select a camera to make it the active (render) camera.")
    doc.scene.active_camera = o.id
    doc.commit("Set Active Camera")


def convert_terrain_to_mesh(doc):
    objs = [o for o in doc.selected_objects() if o.kind == "terrain"]
    if not objs:
        raise OpError("Select a terrain object.")
    for o in objs:
        o.kind = "mesh"
        o.terrain = None
    doc.commit("Convert Terrain to Mesh")


def new_collection(doc, name=None):
    sc = doc.scene
    names = [c.name for c in sc.collections]
    base = name or "Collection"
    n = base
    i = 1
    while n in names:
        n = f"{base} {i}"
        i += 1
    sc.collections.append(Collection(n))
    doc.active_collection = n
    doc.commit("New Collection")
    return n


def move_to_collection(doc, ids, collection):
    for i in _top_level(doc, ids):
        o = doc.scene.objects[i]
        if o.parent:
            doc.scene.reparent(i, None)
        o.collection = collection
        for d in doc.scene.descendants(i):
            d.collection = collection
    doc.commit(f"Move to {collection}")


def rename_collection(doc, old, new):
    new = (new or "").strip()
    if not new or new == old or new in [c.name for c in doc.scene.collections]:
        return
    for c in doc.scene.collections:
        if c.name == old:
            c.name = new
    for o in doc.scene.objects.values():
        if o.collection == old:
            o.collection = new
    if getattr(doc, "active_collection", None) == old:
        doc.active_collection = new
    doc.commit("Rename Collection")


def delete_collection(doc, name):
    sc = doc.scene
    if len(sc.collections) <= 1:
        raise OpError("A scene needs at least one collection.")
    remaining = [c for c in sc.collections if c.name != name]
    target = remaining[0].name
    for o in sc.objects.values():
        if o.collection == name:
            o.collection = target
    sc.collections = remaining
    doc.commit("Delete Collection")


def toggle_collection_visibility(doc, name):
    for c in doc.scene.collections:
        if c.name == name:
            c.visible = not c.visible
    doc.commit("Toggle Collection")


# ---------------------------------------------------------------- materials
def new_material(doc, preset: str | None = None, assign=True) -> str:
    if preset and preset in preset_library():
        m = make_preset(preset)
        m.name = doc.scene.unique_material_name(preset)
    else:
        m = Material(name=doc.scene.unique_material_name("Material"))
    doc.scene.materials[m.id] = m
    targets = [o for o in doc.selected_objects() if o.is_renderable_mesh] if assign else []
    for o in targets:
        o.material = m.id
    doc.commit("New Material" + (" (assigned)" if targets else ""))
    return m.id


def assign_material(doc, mat_id, ids=None):
    ids = ids if ids is not None else doc.selection
    objs = [doc.scene.objects[i] for i in ids if i in doc.scene.objects]
    objs = [o for o in objs if o.is_renderable_mesh]
    if not objs:
        raise OpError("Select one or more mesh objects to apply the material to.")
    for o in objs:
        o.material = mat_id
    name = doc.scene.materials[mat_id].name if mat_id else "Default"
    doc.commit(f"Apply Material {name}")


def duplicate_material(doc, mat_id):
    src = doc.scene.materials.get(mat_id)
    if src is None:
        raise OpError("Choose a material to duplicate.")
    m = src.copy(new_identity=True)
    m.name = doc.scene.unique_material_name(src.name)
    doc.scene.materials[m.id] = m
    doc.commit("Duplicate Material")
    return m.id


def delete_material(doc, mat_id):
    if mat_id not in doc.scene.materials:
        return
    doc.scene.materials.pop(mat_id)
    for o in doc.scene.objects.values():
        if o.material == mat_id:
            o.material = None
    doc.commit("Delete Material")


def purge_unused_materials(doc):
    used = {o.material for o in doc.scene.objects.values()}
    unused = [k for k in doc.scene.materials if k not in used]
    for k in unused:
        doc.scene.materials.pop(k)
    doc.commit(f"Remove {len(unused)} unused material(s)")
    return len(unused)


# ----------------------------------------------------------- booleans
def boolean_op(doc, op: str):
    objs = [o for o in doc.selected_objects()]
    meshes = [o for o in objs if o.kind == "mesh" and o.mesh is not None]
    if len(meshes) != 2 or len(objs) != 2:
        raise OpError("Select exactly two mesh objects: first the main object, then Shift-click the "
                      "tool object. The tool object is consumed by the operation.")
    base, tool = meshes[0], meshes[1]
    sc = doc.scene
    wb = sc.world_matrix(base.id)
    wt = sc.world_matrix(tool.id)
    tool_local = tool.mesh.transformed(np.linalg.inv(wb) @ wt)
    try:
        result = mesh_boolean(base.mesh, tool_local, op)
    except EditError as e:
        _err(e)
    base.mesh = result
    base.primitive = None
    base.shading = "auto"
    sc.objects.pop(tool.id)
    sc.order.remove(tool.id)
    for c in list(sc.objects.values()):
        if c.parent == tool.id:
            c.parent = None
    doc.select([base.id])
    doc.commit(f"Boolean {op.title()}")


# ------------------------------------------------------- geometry editing
def _mesh_targets(doc):
    """Objects affected by whole-mesh operations: edit object, or selected meshes."""
    if doc.mode == "edit" and doc.edit_obj is not None:
        return [doc.edit_obj]
    objs = [o for o in doc.selected_objects() if o.kind == "mesh" and o.mesh is not None
            and not doc.scene.is_locked(o.id)]
    if not objs:
        raise OpError("Select a mesh object (or enter Edit Mode) first.")
    return objs


def _require_edit(doc, need_faces=False):
    if doc.mode != "edit" or doc.edit_obj is None:
        raise OpError("This tool works in Edit Mode. Select a mesh and press Tab (or Modify > Edit Mode).")
    if need_faces and doc.elem_mode != "face":
        raise OpError("Switch to Face selection (key 3) and select faces first.")
    if need_faces and not doc.elem_sel:
        raise OpError("Select one or more faces first (click a face; Shift-click to add more).")


PARAMS_EXTRUDE = [("distance", "Distance", "float", -50.0, 50.0, 0.05)]
PARAMS_INSET = [("amount", "Inset Amount", "float", 0.0, 0.99, 0.02),
                ("depth", "Depth", "float", -10.0, 10.0, 0.05)]
PARAMS_BEVEL_FACES = [("width", "Width", "float", 0.0, 0.95, 0.02),
                      ("height", "Height", "float", -10.0, 10.0, 0.02)]
PARAMS_BEVEL_OBJECT = [("width", "Bevel Width", "float", 0.001, 5.0, 0.01)]
PARAMS_LOOP = [("cuts", "Number of Cuts", "int", 1, 32, 1),
               ("position", "Position (single cut)", "float", 0.02, 0.98, 0.02)]
PARAMS_SUBDIV = [("levels", "Levels", "int", 1, 4, 1)]


def extrude(doc, distance=0.5):
    _require_edit(doc, need_faces=True)
    obj = doc.edit_obj
    sel0 = set(doc.elem_sel)

    def run(p):
        try:
            mesh, sel = editops.extrude_faces(doc.edit_obj.mesh, sel0, p["distance"])
        except EditError as e:
            _err(e)
        doc.edit_obj.mesh = mesh
        doc.elem_sel = sel

    doc.run_adjustable("Extrude Faces", run, {"distance": distance}, PARAMS_EXTRUDE)
    doc.selectionChanged.emit()


def inset(doc, amount=0.25, depth=0.0):
    _require_edit(doc, need_faces=True)
    sel0 = set(doc.elem_sel)

    def run(p):
        try:
            mesh, sel = editops.inset_faces(doc.edit_obj.mesh, sel0, p["amount"], p["depth"])
        except EditError as e:
            _err(e)
        doc.edit_obj.mesh = mesh
        doc.elem_sel = sel

    doc.run_adjustable("Inset Faces", run, {"amount": amount, "depth": depth}, PARAMS_INSET)
    doc.selectionChanged.emit()


def bevel(doc, width=None):
    if doc.mode == "edit":
        if doc.elem_mode != "face":
            raise OpError("In Edit Mode, Bevel works on selected faces (Face mode, key 3). Bevelling "
                          "individual edges is not implemented yet. To bevel every edge of an object, "
                          "use Bevel in Object Mode.")
        _require_edit(doc, need_faces=True)
        sel0 = set(doc.elem_sel)

        def run(p):
            try:
                mesh, sel = editops.bevel_faces(doc.edit_obj.mesh, sel0, p["width"], p["height"])
            except EditError as e:
                _err(e)
            doc.edit_obj.mesh = mesh
            doc.elem_sel = sel

        doc.run_adjustable("Bevel Faces", run, {"width": 0.2, "height": 0.1}, PARAMS_BEVEL_FACES)
        doc.selectionChanged.emit()
        return
    targets = _mesh_targets(doc)
    ids = [o.id for o in targets]
    originals = {o.id: o.mesh for o in targets}
    if width is None:
        size = min(float(np.min(o.mesh.bounds()[1] - o.mesh.bounds()[0] + 1e-9)) for o in targets)
        width = round(max(size * 0.05, 0.01), 3)

    def run(p):
        for i in ids:
            o = doc.scene.objects[i]
            try:
                o.mesh = editops.chamfer_mesh(originals[i], p["width"])
            except EditError as e:
                _err(e)
            o.primitive = None

    doc.run_adjustable("Bevel Object", run, {"width": width}, PARAMS_BEVEL_OBJECT)


def loop_cut(doc, edge_index=None, cuts=1, position=0.5):
    if doc.mode != "edit" or doc.edit_obj is None:
        raise OpError("Loop Cut works in Edit Mode. Select a mesh and press Tab.")
    if edge_index is None:
        if doc.elem_mode == "edge" and len(doc.elem_sel) >= 1:
            edge_index = sorted(doc.elem_sel)[0]
        else:
            raise OpError("Hover over an edge with the Loop Cut tool and click, or select one edge (Edge mode, key 2).")
    mode = doc.elem_mode

    def run(p):
        try:
            mesh, newv = editops.loop_cut(doc.edit_obj.mesh, edge_index, p["cuts"], p["position"])
        except EditError as e:
            _err(e)
        doc.edit_obj.mesh = mesh
        doc.elem_mode = "edge" if mode == "face" else mode
        doc.elem_sel = editops.selection_from_vertices(mesh, newv, doc.elem_mode)

    doc.run_adjustable("Loop Cut", run, {"cuts": cuts, "position": position}, PARAMS_LOOP)
    doc.modeChanged.emit()
    doc.selectionChanged.emit()


def subdivide(doc, levels=1):
    targets = _mesh_targets(doc)
    total = sum(o.mesh.n_faces for o in targets)
    if total * 4 ** levels > 400_000:
        raise OpError("That would create too many faces. Try fewer levels or a simpler mesh.")
    ids = [o.id for o in targets]
    originals = {o.id: o.mesh for o in targets}

    def run(p):
        lv = int(p["levels"])
        if sum(originals[i].n_faces for i in ids) * 4 ** lv > 400_000:
            raise OpError("Too many faces for that subdivision level.")
        for i in ids:
            o = doc.scene.objects[i]
            o.mesh = editops.catmull_clark(originals[i], lv)
            o.shading = "smooth"
            o.primitive = None
        if doc.mode == "edit":
            doc.elem_sel = set()

    doc.run_adjustable("Subdivision Surface", run, {"levels": levels}, PARAMS_SUBDIV)
    doc.selectionChanged.emit()


def delete_elements(doc):
    _require_edit(doc)
    try:
        doc.edit_obj.mesh = editops.delete_elements(doc.edit_obj.mesh, doc.elem_mode, doc.elem_sel)
    except EditError as e:
        _err(e)
    doc.elem_sel = set()
    doc.commit("Delete Elements")
    doc.selectionChanged.emit()


def merge_vertices(doc):
    _require_edit(doc)
    verts = editops.selected_vertices(doc.edit_obj.mesh, doc.elem_mode, doc.elem_sel)
    try:
        doc.edit_obj.mesh = editops.merge_vertices(doc.edit_obj.mesh, verts)
    except EditError as e:
        _err(e)
    doc.elem_sel = set()
    doc.commit("Merge Vertices")
    doc.selectionChanged.emit()


def make_face(doc):
    _require_edit(doc)
    verts = editops.selected_vertices(doc.edit_obj.mesh, doc.elem_mode, doc.elem_sel)
    try:
        doc.edit_obj.mesh = editops.make_face(doc.edit_obj.mesh, verts)
    except EditError as e:
        _err(e)
    if doc.elem_mode == "face":
        doc.elem_sel = {doc.edit_obj.mesh.n_faces - 1}
    doc.commit("Make Face")
    doc.selectionChanged.emit()


def flip_normals(doc):
    targets = _mesh_targets(doc)
    for o in targets:
        faces = doc.elem_sel if (doc.mode == "edit" and doc.elem_mode == "face" and doc.elem_sel) else None
        o.mesh = editops.flip_normals(o.mesh, faces)
    doc.commit("Flip Normals")


def recalc_normals(doc):
    for o in _mesh_targets(doc):
        o.mesh = editops.recalculate_normals(o.mesh)
    doc.commit("Recalculate Normals")


# ----------------------------------------------------------------- select
def select_all(doc):
    if doc.mode == "edit" and doc.edit_obj is not None:
        m = doc.edit_obj.mesh
        n = {"vertex": m.n_verts, "edge": len(m.edges()[0]), "face": m.n_faces}[doc.elem_mode]
        if len(doc.elem_sel) == n:
            doc.set_elem_selection(set())
        else:
            doc.set_elem_selection(set(range(n)))
        return
    ids = [i for i in doc.scene.order if doc.scene.is_visible(i)]
    if set(ids) == set(doc.selection):
        doc.clear_selection()
    else:
        doc.select(ids)


def deselect_all(doc):
    if doc.mode == "edit":
        doc.set_elem_selection(set())
    else:
        doc.clear_selection()


def invert_selection(doc):
    if doc.mode == "edit" and doc.edit_obj is not None:
        m = doc.edit_obj.mesh
        n = {"vertex": m.n_verts, "edge": len(m.edges()[0]), "face": m.n_faces}[doc.elem_mode]
        doc.set_elem_selection(set(range(n)) - doc.elem_sel)
        return
    ids = [i for i in doc.scene.order if doc.scene.is_visible(i) and i not in doc.selection]
    doc.select(ids)
