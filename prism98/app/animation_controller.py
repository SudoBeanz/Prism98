"""Animation controller: current frame, playback timing, Auto-Key and keyframe editing commands.

The scene holds the animation data (so it's undoable and saved). The controller
owns the transient state: current frame, playback, keyframe selection and clipboard.
"""
from __future__ import annotations

import math
import time

import numpy as np
from PySide6.QtCore import QObject, Signal, QTimer

from ..anim import editing as ed
from ..anim.evaluator import apply as apply_anim, evaluate
from ..anim.model import Animation, PROPS, channel_id, get_value, parse_channel_id, prop_applies
from ..anim.presets import apply_preset

AUTO_PROPS = ["position", "rotation", "scale", "visible", "light.intensity", "light.color", "camera.focal_length"]


class AnimationController(QObject):
    frameChanged = Signal(float)
    playingChanged = Signal(bool)
    animChanged = Signal()          # keys / animation list / settings changed
    selectionChanged = Signal()     # keyframe selection

    def __init__(self, doc):
        super().__init__()
        self.doc = doc
        self.frame = 1.0
        self.playing = False
        self.autokey = False
        self.snap_frames = True
        self.enabled = False            # True while the Animation workspace is active
        self.sel: set = set()           # {(cid, frame)}
        self.clipboard = None
        self._known = {}
        self._warned = False
        self._timer = QTimer(self)
        self._timer.setInterval(5)
        self._timer.timeout.connect(self._tick)
        self._play_t0 = 0.0
        self._play_f0 = 1.0
        doc.pre_commit_hooks.append(self._before_commit)
        doc.restored.connect(self._on_restored)
        self.remember()

    # ------------------------------------------------------------ animations
    @property
    def scene(self):
        return self.doc.scene

    def active(self) -> Animation | None:
        sc = self.scene
        for a in sc.animations:
            if a.id == sc.active_animation:
                return a
        if sc.animations:
            sc.active_animation = sc.animations[0].id
            return sc.animations[0]
        return None

    def ensure_active(self) -> Animation:
        a = self.active()
        if a is None:
            a = Animation(name="Animation")
            self.scene.animations.append(a)
            self.scene.active_animation = a.id
        return a

    def _commit(self, label, merge_key=None, evaluate_after=True):
        self._suspend = True
        try:
            self.doc.commit(label, merge_key=merge_key)
        finally:
            self._suspend = False
        if evaluate_after:
            self.evaluate()
        self.animChanged.emit()

    def new_animation(self, name=None, copy_from=None):
        names = {a.name for a in self.scene.animations}
        base = name or ("Animation" if copy_from is None else copy_from.name + " copy")
        n, i = base, 1
        while n in names:
            n = f"{base} {i}"
            i += 1
        if copy_from is not None:
            a = copy_from.copy()
            import uuid
            a.id = uuid.uuid4().hex[:10]
            a.name = n
        else:
            cur = self.active()
            a = Animation(name=n, fps=cur.fps if cur else 24.0, start=cur.start if cur else 1.0,
                          end=cur.end if cur else 120.0)
        self.scene.animations.append(a)
        self.scene.active_animation = a.id
        self.sel = set()
        self._commit(f"New Animation '{n}'")
        return a

    def set_active(self, anim_id):
        if anim_id == self.scene.active_animation:
            return
        self.stop(rewind=False)
        self.scene.active_animation = anim_id
        self.sel = set()
        self._commit("Switch Animation")
        self.selectionChanged.emit()

    def rename_animation(self, name):
        a = self.active()
        name = (name or "").strip()
        if a and name and name != a.name:
            a.name = name
            self._commit("Rename Animation", evaluate_after=False)

    def delete_animation(self):
        a = self.active()
        if a is None:
            return
        self.scene.animations = [x for x in self.scene.animations if x.id != a.id]
        self.scene.active_animation = self.scene.animations[0].id if self.scene.animations else None
        self.sel = set()
        self._commit(f"Delete Animation '{a.name}'")

    def set_setting(self, field, value, label=None):
        a = self.ensure_active()
        setattr(a, field, value)
        if field in ("start", "end") and a.end < a.start:
            if field == "start":
                a.end = a.start
            else:
                a.start = a.end
        self._commit(label or f"Animation {field}", merge_key=f"anim:{a.id}:{field}", evaluate_after=False)

    # ---------------------------------------------------------------- frames
    def set_frame(self, f, snap=None):
        snap = self.snap_frames if snap is None else snap
        f = float(round(f)) if snap else float(f)
        if abs(f - self.frame) < 1e-9:
            return
        self.frame = f
        self.evaluate()
        self.frameChanged.emit(self.frame)

    def evaluate(self):
        a = self.active()
        if a is not None:
            apply_anim(self.scene, a, self.frame)
        self.remember()
        self.doc.notify()

    def remember(self):
        """Record current property values, so Auto-Key can tell what the user changed."""
        sc = self.scene
        known = {}
        for oid, o in sc.objects.items():
            for p in AUTO_PROPS:
                if prop_applies(p, o):
                    known[("object", oid, p)] = tuple(get_value(sc, channel_id("object", oid, p, c))
                                                      for c in range(PROPS[p][1]))
        for mid in sc.materials:
            for p in ("material.color", "material.opacity"):
                known[("material", mid, p)] = tuple(get_value(sc, channel_id("material", mid, p, c))
                                                    for c in range(PROPS[p][1]))
        self._known = known

    def _on_restored(self):
        if self.playing:
            self.pause()
        a = self.active()
        valid = set(a.channels) if a else set()
        self.sel = {s for s in self.sel if s[0] in valid}
        if a is not None:
            apply_anim(self.scene, a, self.frame)
        self.remember()
        self.animChanged.emit()

    _suspend = False

    def _before_commit(self, label):
        """Auto-Key: key every property the user just changed (only in the Animation workspace)."""
        if self._suspend:
            return
        sc = self.scene
        changed = []
        for (kind, tid, p), old in self._known.items():
            if kind == "object" and tid not in sc.objects or kind == "material" and tid not in sc.materials:
                continue
            new = tuple(get_value(sc, channel_id(kind, tid, p, c)) for c in range(PROPS[p][1]))
            if any(a is None or b is None or abs(a - b) > 1e-7 for a, b in zip(old, new)):
                changed.append((kind, tid, p))
        if changed and self.enabled:
            a = self.active()
            if self.autokey:
                a = self.ensure_active()
                for kind, tid, p in changed:
                    ed.key_property(a, sc, kind, tid, p, self.frame)
                QTimer.singleShot(0, self.animChanged.emit)
            elif a is not None and not self._warned:
                animated = {(k, t, pp) for k, t, pp, _ in (parse_channel_id(c) for c in a.channels)}
                if any(c in animated for c in changed):
                    self._warned = True
                    self.doc.message.emit("That property is animated: the change is discarded when the frame "
                                          "changes unless you insert a keyframe (K) or turn on Auto-Key.", 8000)
        self.remember()

    # -------------------------------------------------------------- playback
    def play(self):
        a = self.ensure_active()
        if self.playing:
            return
        if self.frame >= a.end and not a.loop:
            self.set_frame(a.start)
        self.playing = True
        self._play_t0 = time.perf_counter()
        self._play_f0 = self.frame
        self._timer.start()
        self.playingChanged.emit(True)

    def pause(self):
        if self.playing:
            self.playing = False
            self._timer.stop()
            self.playingChanged.emit(False)

    def toggle_play(self):
        self.pause() if self.playing else self.play()

    def stop(self, rewind=True):
        self.pause()
        a = self.active()
        if rewind and a is not None:
            self.set_frame(a.start)

    def frame_at_time(self, elapsed):
        """Frame to show `elapsed` seconds after play started (elapsed-time based)."""
        a = self.active()
        fps = max(a.fps * a.speed, 1e-6)
        f = self._play_f0 + math.floor(elapsed * fps + 1e-9)
        if f > a.end:
            if a.loop and a.end > a.start:
                span = a.end - a.start + 1
                f = a.start + (f - a.start) % span
            else:
                return a.end, True
        return f, False

    def _tick(self):
        a = self.active()
        if a is None:
            self.pause()
            return
        f, done = self.frame_at_time(time.perf_counter() - self._play_t0)
        if f != self.frame:
            self.frame = float(f)
            self.evaluate()
            self.frameChanged.emit(self.frame)
        if done:
            self.pause()

    def step(self, n):
        self.pause()
        self.set_frame(self.frame + n, snap=True)

    def jump_start(self):
        a = self.ensure_active()
        self.set_frame(a.start)

    def jump_end(self):
        a = self.ensure_active()
        self.set_frame(a.end)

    def jump_key(self, direction):
        a = self.active()
        if a is None:
            return
        f = ed.neighbour_key_frame(a, self.frame, direction)
        if f is not None:
            self.set_frame(f, snap=False)

    # ------------------------------------------------------------ keyframes
    def insert_keys(self, ids=None, props=None, label="Insert Keyframe"):
        sc = self.scene
        ids = [i for i in (ids if ids is not None else self.doc.selection) if i in sc.objects]
        if not ids:
            self.doc.message.emit("Select one or more objects first, then insert a keyframe.", 4000)
            return []
        a = self.ensure_active()
        cids = []
        for oid in ids:
            o = sc.objects[oid]
            use = props or ["position", "rotation", "scale"]
            if props is None and o.kind == "light":
                use = use + ["light.intensity", "light.color"]
            if props is None and o.kind == "camera":
                use = use + ["camera.focal_length"]
            cids += ed.key_object(a, sc, oid, self.frame, use)
        if not cids:
            self.doc.message.emit("Those properties don't apply to the selected object.", 4000)
            return []
        self.sel = {(c, self.frame) for c in cids}
        self._commit(label)
        self.selectionChanged.emit()
        n = len({parse_channel_id(c)[1] for c in cids})
        self.doc.message.emit(f"Keyframe at frame {self.frame:g} for {n} target(s).", 2500)
        return cids

    def remove_keys_here(self, ids=None, props=None):
        a = self.active()
        if a is None:
            return 0
        sc = self.scene
        ids = ids if ids is not None else self.doc.selection
        cids = []
        for cid in a.channels:
            kind, tid, p, _ = parse_channel_id(cid)
            owner_ok = (kind == "object" and tid in ids) or \
                       (kind == "material" and any(sc.objects[i].material == tid for i in ids if i in sc.objects))
            if owner_ok and (props is None or p in props):
                cids.append(cid)
        n = ed.delete_keys_at(a, cids, self.frame)
        if n:
            self.sel = {s for s in self.sel if s[0] in a.channels}
            self._commit("Delete Keyframe")
        else:
            self.doc.message.emit("No keyframe on the current frame for the selection.", 3000)
        return n

    def key_state(self, kind, tid, prop):
        """'key' if keyed on this frame, 'anim' if animated elsewhere, '' otherwise."""
        a = self.active()
        if a is None:
            return ""
        chans = a.channels_of(kind, tid, prop)
        if not chans:
            return ""
        return "key" if any(c.key_at(self.frame) for c in chans) else "anim"

    def edit(self, label, fn, merge_key=None):
        """Run fn(anim) -> new selection (or None) as one undoable keyframe edit."""
        a = self.active()
        if a is None:
            return
        res = fn(a)
        if isinstance(res, set):
            self.sel = res
        self.sel = {s for s in self.sel if s and s[0] in a.channels and a.channels[s[0]].key_at(s[1])}
        self._commit(label, merge_key=merge_key)
        self.selectionChanged.emit()

    def select(self, items, add=False, toggle=False):
        items = set(items)
        if toggle:
            self.sel ^= items
        elif add:
            self.sel |= items
        else:
            self.sel = items
        self.selectionChanged.emit()

    def delete_selected(self):
        if self.sel:
            self.edit("Delete Keyframes", lambda a: ed.delete_keys(a, self.sel) and set())

    def copy(self):
        a = self.active()
        if a is not None and self.sel:
            self.clipboard = ed.copy_keys(a, self.sel)
            self.doc.message.emit(f"Copied {len(self.clipboard)} keyframe(s).", 2000)

    def paste(self):
        if not self.clipboard:
            self.doc.message.emit("Nothing to paste: copy some keyframes first.", 3000)
            return
        self.ensure_active()
        self.edit("Paste Keyframes", lambda a: ed.paste_keys(a, self.clipboard, self.frame, self.snap_frames))

    def duplicate(self):
        if self.sel:
            self.edit("Duplicate Keyframes",
                      lambda a: ed.duplicate_keys(a, self.sel, self.frame, self.snap_frames))

    def set_interpolation(self, mode, bezier=None):
        if not self.sel:
            self.doc.message.emit("Select keyframes first (click them in the timeline).", 3000)
            return
        self.edit("Set Interpolation", lambda a: ed.set_interp(a, self.sel, mode, bezier) and None)

    def apply_preset(self, name, duration=None, amount=None):
        sc = self.scene
        ids = [i for i in self.doc.selection if i in sc.objects]
        if not ids:
            self.doc.message.emit("Select an object to apply the preset to.", 4000)
            return
        a = self.ensure_active()

        def ensure_mat(oid):
            def make():
                from ..core.material import Material
                m = Material(name=sc.unique_material_name(sc.objects[oid].name + " Material"))
                sc.materials[m.id] = m
                sc.objects[oid].material = m.id
                return m.id
            return make
        allc = set()
        for oid in ids:
            allc |= apply_preset(a, sc, oid, name, self.frame, duration, amount, ensure_mat(oid))
        end = max((k.frame for c in allc for k in a.channels[c].keys), default=a.end)
        if end > a.end:
            a.end = end
        self.sel = ed.all_keys(a, allc)
        self._commit(f"Preset: {name}")
        self.selectionChanged.emit()
