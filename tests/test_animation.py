"""Animation core tests: keyframes, interpolation, independent channels, editing ops,
multiple animations, Auto-Key, undo and save/load."""
import math
import os
import sys
import tempfile

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QCoreApplication

app = QCoreApplication.instance() or QCoreApplication([])

from prism98.anim import editing as ed
from prism98.anim.evaluator import eval_channel, evaluate, apply
from prism98.anim.interp import cubic_bezier, ease_in_out
from prism98.anim.model import Animation, channel_id
from prism98.anim.presets import PRESETS, apply_preset
from prism98.app.document import Document
from prism98.app.animation_controller import AnimationController
from prism98.app import operations as ops
from prism98.core.project_io import save_project, load_project


def setup():
    doc = Document()
    ac = AnimationController(doc)
    ac.enabled = True
    ops.add_primitive(doc, "cube", (0, 0, 0))
    return doc, ac, doc.active.id


def pos(doc, oid):
    return doc.scene.objects[oid].position.copy()


def test_position_tween_and_scrub():
    doc, ac, cube = setup()
    ac.set_frame(1)
    ac.insert_keys([cube], ["position"])
    doc.scene.objects[cube].position = np.array([10.0, 1.0, 0.0])
    doc.commit("move")
    ac.set_frame(60)
    doc.scene.objects[cube].position = np.array([10.0, 1.0, 0.0])
    ac.insert_keys([cube], ["position"])
    a = ac.active()
    a.channels[channel_id("object", cube, "position", 0)].keys[0].interp = "linear"
    for f, want in ((1, 0.0), (30.5, 5.0), (60, 10.0), (90, 10.0), (-5, 0.0)):
        ac.set_frame(f, snap=False)
        assert abs(pos(doc, cube)[0] - want) < 1e-9, (f, pos(doc, cube))
    # scrubbing to any frame gives the same answer regardless of order
    ac.set_frame(45)
    p45 = pos(doc, cube).copy()
    ac.set_frame(3)
    ac.set_frame(45)
    assert np.allclose(pos(doc, cube), p45)


def test_rotation_and_scale_independent():
    doc, ac, cube = setup()
    a = ac.ensure_active()
    o = doc.scene.objects[cube]
    o.position = np.array([1.0, 2.0, 3.0])
    ed.insert_value(a, channel_id("object", cube, "rotation", 1), 1, 0)
    ed.insert_value(a, channel_id("object", cube, "rotation", 1), 25, 90)
    ed.insert_value(a, channel_id("object", cube, "scale", 2), 1, 1)
    ed.insert_value(a, channel_id("object", cube, "scale", 2), 25, 3)
    ac.set_frame(25)
    assert np.allclose(o.rotation, [0, 90, 0]) and np.allclose(o.scale, [1, 1, 3])
    assert np.allclose(doc.scene.objects[cube].position, [1, 2, 3]), "position must be untouched"


def test_interpolation_modes():
    a = Animation()
    cid = "object:x:position:0"
    ed.insert_value(a, cid, 0, 0.0, "linear")
    ed.insert_value(a, cid, 10, 10.0)
    ch = a.channels[cid]
    assert abs(eval_channel(ch, 2.5) - 2.5) < 1e-12
    ch.keys[0].interp = "ease_in_out"
    assert eval_channel(ch, 2.5) < 2.5 and abs(eval_channel(ch, 5) - 5) < 1e-9 and eval_channel(ch, 7.5) > 7.5
    ch.keys[0].interp = "ease_in"
    assert eval_channel(ch, 5) < 2.0
    ch.keys[0].interp = "ease_out"
    assert eval_channel(ch, 5) > 8.0
    ch.keys[0].interp = "constant"
    assert eval_channel(ch, 9.99) == 0.0 and eval_channel(ch, 10) == 10.0
    ch.keys[0].interp = "bezier"
    ch.keys[0].bezier = (0.0, 0.0, 1.0, 1.0)
    assert abs(eval_channel(ch, 5) - 5) < 1e-6
    ch.keys[0].bezier = (0.42, 0.0, 0.58, 1.0)
    assert abs(cubic_bezier(0.5, 0.42, 0, 0.58, 1) - 0.5) < 1e-6
    ch.keys[0].bezier = (0.1, 0.9, 0.2, 1.0)          # fast start
    assert eval_channel(ch, 2) > 5
    # smooth spline through 3 keys: continuous velocity, no overshoot at extremes
    ed.insert_value(a, cid, 20, 0.0)
    for k in ch.keys:
        k.interp = "smooth"
    v = [eval_channel(ch, f) for f in np.linspace(0, 20, 401)]
    assert max(v) <= 10.0 + 1e-9 and abs(eval_channel(ch, 10) - 10) < 1e-12
    d = np.diff(v)
    assert np.max(np.abs(np.diff(d))) < 0.01, "velocity should change smoothly"


def test_stepped_and_visibility():
    doc, ac, cube = setup()
    a = ac.ensure_active()
    ed.insert_value(a, channel_id("object", cube, "visible", 0), 1, 1)
    ed.insert_value(a, channel_id("object", cube, "visible", 0), 10, 0)
    ac.set_frame(9)
    assert doc.scene.objects[cube].visible
    ac.set_frame(10)
    assert not doc.scene.objects[cube].visible
    assert a.channels[channel_id("object", cube, "visible", 0)].keys[0].interp == "constant"


def test_multiple_objects_and_other_props():
    doc, ac, cube = setup()
    ops.add_primitive(doc, "sphere", (0, 0, 0))
    sph = doc.active.id
    ops.add_light(doc, "point")
    lamp = doc.active.id
    mid = ops.new_material(doc, "Gold", assign=False)
    doc.scene.objects[sph].material = mid
    a = ac.ensure_active()
    ed.insert_value(a, channel_id("object", cube, "position", 0), 1, 0)
    ed.insert_value(a, channel_id("object", cube, "position", 0), 11, 5)
    ed.insert_value(a, channel_id("object", sph, "position", 2), 1, 0)
    ed.insert_value(a, channel_id("object", sph, "position", 2), 11, -5)
    ed.insert_value(a, channel_id("object", lamp, "light.intensity", 0), 1, 10)
    ed.insert_value(a, channel_id("object", lamp, "light.intensity", 0), 11, 110)
    ed.insert_value(a, channel_id("material", mid, "material.opacity", 0), 1, 1)
    ed.insert_value(a, channel_id("material", mid, "material.opacity", 0), 11, 0)
    for k in (c.keys[0] for c in a.channels.values()):
        k.interp = "linear"
    ac.set_frame(6)
    sc = doc.scene
    assert abs(sc.objects[cube].position[0] - 2.5) < 1e-9 and abs(sc.objects[sph].position[2] + 2.5) < 1e-9
    assert abs(sc.objects[lamp].light.intensity - 60) < 1e-9 and abs(sc.materials[mid].opacity - 0.5) < 1e-9


def test_rotation_shortest_path_and_quaternion():
    doc, ac, cube = setup()
    a = ac.ensure_active()
    cid = channel_id("object", cube, "rotation", 1)
    ed.insert_value(a, cid, 1, 170, "linear")
    ed.insert_value(a, cid, 11, -170)          # stored unwrapped as 190 -> 20 degree turn, not 340
    assert abs(a.channels[cid].keys[1].value - 190) < 1e-9
    ac.set_frame(6)
    assert abs(doc.scene.objects[cube].rotation[1] - 180) < 1e-9
    # quaternion mode: compound rotation follows the shortest arc
    ops.add_primitive(doc, "cube", (0, 0, 0))
    cube = doc.active.id
    for i, (v0, v1) in enumerate(((0, 90), (0, 0), (0, 90))):
        ed.insert_value(a, channel_id("object", cube, "rotation", i), 1, v0, "linear")
        ed.insert_value(a, channel_id("object", cube, "rotation", i), 11, v1)
    a.quat_rotation.add(cube)
    from prism98.core import mathutil as mu
    ra = mu.euler_to_matrix3([0, 0, 0])
    rb = mu.euler_to_matrix3([90, 0, 90])
    angle_total = math.degrees(math.acos((np.trace(ra.T @ rb) - 1) / 2))
    ac.set_frame(6)
    ac.evaluate()
    rm = mu.euler_to_matrix3(doc.scene.objects[cube].rotation)
    ang = math.degrees(math.acos(np.clip((np.trace(ra.T @ rm) - 1) / 2, -1, 1)))
    assert abs(ang - angle_total / 2) < 1e-6, (ang, angle_total)


def test_editing_ops():
    a = Animation()
    c1, c2 = "object:a:position:0", "object:a:position:1"
    for f, v in ((1, 0), (11, 10), (21, 0)):
        ed.insert_value(a, c1, f, v, "linear")
        ed.insert_value(a, c2, f, v * 2, "ease_in")
    sel = {(c1, 11.0), (c2, 11.0)}
    sel = ed.move_keys(a, sel, 4)                       # move
    assert sel == {(c1, 15.0), (c2, 15.0)} and a.channels[c1].key_at(15).value == 10
    sel = ed.duplicate_keys(a, sel, at_frame=40)        # duplicate
    assert a.channels[c1].key_at(40).value == 10 and a.channels[c1].key_at(15) is not None
    clip = ed.copy_keys(a, {(c1, 1.0), (c1, 15.0)})     # copy / paste keeps spacing
    ed.paste_keys(a, clip, 100)
    assert a.channels[c1].key_at(100).value == 0 and a.channels[c1].key_at(114).value == 10
    ed.scale_keys(a, {(c1, 100.0), (c1, 114.0)}, 2.0, pivot=100)   # scale timing
    assert a.channels[c1].key_at(128) is not None
    n = ed.delete_keys(a, {(c1, 128.0)})
    assert n == 1 and a.channels[c1].key_at(128) is None
    # reverse: values play backwards, ease-in becomes ease-out
    b = Animation()
    ed.insert_value(b, c2, 0, 0, "ease_in")
    ed.insert_value(b, c2, 10, 5, "linear")
    ed.reverse_keys(b, ed.all_keys(b))
    ch = b.channels[c2]
    assert ch.key_at(0).value == 5 and ch.key_at(10).value == 0 and ch.key_at(0).interp == "ease_out"
    # repeat + loop
    r = Animation()
    ed.insert_value(r, c1, 0, 0, "linear")
    ed.insert_value(r, c1, 10, 1)
    ed.repeat_keys(r, ed.all_keys(r), 2)
    assert r.channels[c1].key_at(30) is not None
    lp = Animation(end=50)
    ed.insert_value(lp, c1, 0, 3, "linear")
    ed.insert_value(lp, c1, 20, 9)
    ed.make_loop(lp, [c1])
    assert lp.channels[c1].key_at(50).value == 3


def test_presets_make_editable_keys():
    doc, ac, cube = setup()
    for name in PRESETS:
        a = Animation()
        doc.scene.animations = [a]
        doc.scene.active_animation = a.id
        doc.select([cube])
        ac.apply_preset(name)
        a = ac.active()
        assert a.channels, name
        assert all(len(c.keys) >= 2 for c in a.channels.values()), name
    # fade created a material and keys its opacity
    assert doc.scene.objects[cube].material in doc.scene.materials


def test_autokey_and_undo():
    doc, ac, cube = setup()
    ac.autokey = True
    ac.set_frame(1)
    ac.insert_keys([cube], ["position"])
    ac.set_frame(30)
    o = doc.scene.objects[cube]
    o.position = np.array([4.0, 1.0, 0.0])
    doc.commit("Move")                          # Auto-Key inserts position keys only
    a = ac.active()
    assert a.channels[channel_id("object", cube, "position", 0)].key_at(30).value == 4
    assert channel_id("object", cube, "rotation", 0) not in a.channels
    doc.scene.objects[cube].rotation = np.array([0.0, 45.0, 0.0])
    doc.commit("Rotate")
    assert a.channels[channel_id("object", cube, "rotation", 1)].key_at(30).value == 45
    doc.undo()
    a = ac.active()
    assert channel_id("object", cube, "rotation", 1) not in a.channels
    # Auto-Key off: no silent animation data
    ac.autokey = False
    ac.set_frame(50)
    doc.scene.objects[cube].scale = np.array([2.0, 2.0, 2.0])
    doc.commit("Scale")
    assert channel_id("object", cube, "scale", 0) not in ac.active().channels
    # modelling workspace: Auto-Key inactive
    ac.autokey = True
    ac.enabled = False
    doc.scene.objects[cube].scale = np.array([3.0, 3.0, 3.0])
    doc.commit("Scale")
    assert channel_id("object", cube, "scale", 0) not in ac.active().channels


def test_multiple_animations_and_save_load():
    doc, ac, cube = setup()
    walk = ac.ensure_active()
    walk.name = "Walk"
    ed.insert_value(walk, channel_id("object", cube, "position", 0), 1, 0, "smooth")
    ed.insert_value(walk, channel_id("object", cube, "position", 0), 20, 8)
    k = ed.insert_value(walk, channel_id("object", cube, "position", 0), 40, 2)
    k.interp = "bezier"
    k.bezier = (0.2, 0.7, 0.4, 1.1)
    walk.markers.append(__import__("prism98.anim.model", fromlist=["Marker"]).Marker(20, "Step"))
    walk.fps, walk.end, walk.loop, walk.speed = 30.0, 80.0, False, 0.5
    walk.track_names[f"object:{cube}"] = "Hero box"
    jump = ac.new_animation("Jump")
    ed.insert_value(jump, channel_id("object", cube, "position", 1), 1, 1)
    ed.insert_value(jump, channel_id("object", cube, "position", 1), 10, 5)
    ac.set_active(walk.id)
    ac.set_frame(20)
    assert abs(doc.scene.objects[cube].position[0] - 8) < 1e-9
    ac.set_active(jump.id)
    ac.set_frame(10)
    assert abs(doc.scene.objects[cube].position[1] - 5) < 1e-9
    assert len(doc.scene.animations) == 2
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "anim.prism98")
        save_project(doc.scene, p)
        sc2, _ = load_project(p)
    assert [a.name for a in sc2.animations] == ["Walk", "Jump"] and sc2.active_animation == jump.id
    w2 = sc2.animations[0]
    assert w2.fps == 30 and w2.end == 80 and not w2.loop and w2.speed == 0.5
    assert w2.markers[0].name == "Step" and w2.track_names[f"object:{cube}"] == "Hero box"
    for f in np.linspace(0, 45, 91):
        assert abs(eval_channel(w2.channels[channel_id("object", cube, "position", 0)], f) -
                   eval_channel(walk.channels[channel_id("object", cube, "position", 0)], f)) < 1e-12
    # a project without animations still loads
    doc2 = Document()
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "plain.prism98")
        save_project(doc2.scene, p)
        sc3, _ = load_project(p)
    assert sc3.animations == []


def test_playback_timing_uses_elapsed_time():
    doc, ac, cube = setup()
    a = ac.ensure_active()
    a.fps, a.start, a.end, a.loop = 24.0, 1.0, 48.0, True
    ac._play_f0 = 1.0
    assert ac.frame_at_time(0.0)[0] == 1
    assert ac.frame_at_time(1.0)[0] == 25          # 24 frames per second, not per tick
    assert ac.frame_at_time(2.0)[0] == 1           # loops back after 48 frames
    a.speed = 0.5
    assert ac.frame_at_time(1.0)[0] == 13
    a.loop, a.speed = False, 1.0
    f, done = ac.frame_at_time(10.0)
    assert f == 48 and done


if __name__ == "__main__":
    import traceback
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("PASS", name)
            except Exception:
                fails += 1
                print("FAIL", name)
                traceback.print_exc()
    print("failures:", fails)
    sys.exit(1 if fails else 0)
