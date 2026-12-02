"""The Document owns the scene, the selection, the edit-mode state and undo history.

All UI components observe it through Qt signals. Mutations follow the pattern::

    ...change doc.scene...
    doc.commit("Move")          # snapshot for undo, emits sceneChanged

Interactive previews (dragging) call ``doc.notify()`` while dragging and
``doc.commit()`` once on release.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, Signal

from ..core.scene import Scene

MAX_HISTORY = 150


@dataclass
class HistoryEntry:
    label: str
    state: dict
    selection: list
    edit: tuple                    # (mode, edit_id, elem_mode, frozenset(elem_sel))
    merge_key: str | None = None
    stamp: float = field(default_factory=time.monotonic)


class Document(QObject):
    sceneChanged = Signal()
    selectionChanged = Signal()
    modeChanged = Signal()
    historyChanged = Signal()
    fileChanged = Signal()
    toolChanged = Signal()
    message = Signal(str, int)
    restored = Signal()          # scene replaced from history / file (animation re-evaluates)

    def __init__(self):
        super().__init__()
        self.scene = Scene()
        self.path: str | None = None
        self.dirty = False
        self.selection: list[str] = []
        self.mode = "object"
        self.edit_id: str | None = None
        self.elem_mode = "face"
        self.elem_sel: set[int] = set()
        self.tool = "select"
        from .snapping import SnapSettings
        self.snap = SnapSettings()
        self.history: list[HistoryEntry] = []
        self.hindex = -1
        self.last_op = None   # (label, fn, params, param_spec)
        self.pre_commit_hooks = []   # callables(label) run before a snapshot is taken (e.g. Auto-Key)
        self.reset_history("New Scene")

    # ------------------------------------------------------------- history
    def _edit_state(self):
        return (self.mode, self.edit_id, self.elem_mode, frozenset(self.elem_sel))

    def reset_history(self, label="Initial"):
        self.history = [HistoryEntry(label, self.scene.snapshot(), list(self.selection), self._edit_state())]
        self.hindex = 0
        self.last_op = None
        self.historyChanged.emit()

    def commit(self, label: str, merge_key: str | None = None, adjustable=None):
        for hook in list(self.pre_commit_hooks):
            hook(label)
        entry = HistoryEntry(label, self.scene.snapshot(), list(self.selection), self._edit_state(), merge_key)
        del self.history[self.hindex + 1:]
        top = self.history[self.hindex] if self.history else None
        if (merge_key and top is not None and top.merge_key == merge_key and self.hindex > 0
                and entry.stamp - top.stamp < 2.5):
            self.history[self.hindex] = entry
        else:
            self.history.append(entry)
            self.hindex += 1
            if len(self.history) > MAX_HISTORY:
                self.history.pop(0)
                self.hindex -= 1
        self.last_op = adjustable
        self._set_dirty(True)
        self.sceneChanged.emit()
        self.historyChanged.emit()

    def notify(self):
        """Scene changed visually but not committed (live preview)."""
        self.sceneChanged.emit()

    def can_undo(self):
        return self.hindex > 0

    def can_redo(self):
        return self.hindex < len(self.history) - 1

    def undo(self):
        if self.can_undo():
            label = self.history[self.hindex].label
            self.jump(self.hindex - 1)
            self.message.emit(f"Undo: {label}", 2500)

    def redo(self):
        if self.can_redo():
            self.jump(self.hindex + 1)
            self.message.emit(f"Redo: {self.history[self.hindex].label}", 2500)

    def jump(self, index: int):
        if not (0 <= index < len(self.history)):
            return
        self.hindex = index
        self._restore(self.history[index])
        self.last_op = None
        self._set_dirty(True)
        self.historyChanged.emit()

    def _restore(self, entry: HistoryEntry):
        self.scene.restore(entry.state)
        self.selection = [s for s in entry.selection if s in self.scene.objects]
        old_mode = (self.mode, self.edit_id, self.elem_mode)
        self._apply_edit_state(entry.edit)
        self.restored.emit()
        self.sceneChanged.emit()
        self.selectionChanged.emit()
        if old_mode != (self.mode, self.edit_id, self.elem_mode):
            self.modeChanged.emit()

    def _apply_edit_state(self, edit):
        """Keep the user's current mode across undo/redo when possible."""
        _, edit_id, elem_mode, elem_sel = edit
        cur = self.scene.objects.get(self.edit_id) if self.mode == "edit" else None
        if cur is not None and cur.mesh is not None and cur.kind == "mesh":
            if edit_id == self.edit_id and elem_mode == self.elem_mode:
                self.elem_sel = set(elem_sel)
            else:
                self.elem_sel = set()
            self._clamp_elem_sel()
        else:
            self.mode, self.edit_id = "object", None
            self.elem_sel = set()
        if self.mode == "edit":
            self.selection = [self.edit_id]

    # adjustable "last operation" (redo-panel style)
    def run_adjustable(self, label, fn, params: dict, spec: list):
        fn(params)
        self.commit(label, adjustable=(label, fn, dict(params), spec))

    def readjust(self, params: dict):
        if not self.last_op or self.hindex < 1:
            return
        label, fn, _, spec = self.last_op
        prev = self.history[self.hindex - 1]
        self.scene.restore(prev.state)
        self.selection = [s for s in prev.selection if s in self.scene.objects]
        self._apply_edit_state(prev.edit)
        try:
            fn(params)
        except Exception:
            # put the previous result back and re-raise for the UI to report
            self._restore(self.history[self.hindex])
            raise
        self.history[self.hindex] = HistoryEntry(label, self.scene.snapshot(), list(self.selection),
                                                 self._edit_state())
        self.last_op = (label, fn, dict(params), spec)
        self._set_dirty(True)
        self.sceneChanged.emit()
        self.selectionChanged.emit()
        self.historyChanged.emit()

    # ---------------------------------------------------------------- file
    def _set_dirty(self, d: bool):
        if self.dirty != d:
            self.dirty = d
            self.fileChanged.emit()

    def mark_saved(self, path: str):
        self.path = path
        self.dirty = False
        self.fileChanged.emit()

    def replace_scene(self, scene: Scene, path: str | None = None, label="Open"):
        self.scene = scene
        self.path = path
        self.selection = []
        self.mode = "object"
        self.edit_id = None
        self.elem_sel = set()
        self.reset_history(label)
        self.dirty = False
        self.fileChanged.emit()
        self.modeChanged.emit()
        self.restored.emit()
        self.sceneChanged.emit()
        self.selectionChanged.emit()

    # ----------------------------------------------------------- selection
    @property
    def active(self):
        if self.selection:
            return self.scene.objects.get(self.selection[-1])
        return None

    def selected_objects(self):
        return [self.scene.objects[i] for i in self.selection if i in self.scene.objects]

    def select(self, ids, add=False, toggle=False):
        ids = [i for i in ids if i in self.scene.objects]
        if toggle:
            sel = list(self.selection)
            for i in ids:
                if i in sel:
                    sel.remove(i)
                else:
                    sel.append(i)
            self.selection = sel
        elif add:
            self.selection = [s for s in self.selection if s not in ids] + ids
        else:
            self.selection = ids
        self.selectionChanged.emit()

    def clear_selection(self):
        if self.selection:
            self.selection = []
            self.selectionChanged.emit()

    # ------------------------------------------------------------ edit mode
    @property
    def edit_obj(self):
        return self.scene.objects.get(self.edit_id) if self.edit_id else None

    def enter_edit(self, oid=None):
        oid = oid or (self.selection[-1] if self.selection else None)
        o = self.scene.objects.get(oid)
        if o is None:
            self.message.emit("Select a mesh object first, then enter Edit Mode.", 4000)
            return False
        if o.kind == "terrain":
            self.message.emit("Terrains are edited in the Terrain Editor. Use Objects > Convert Terrain to Mesh "
                              "for free-form editing.", 6000)
            return False
        if o.kind != "mesh" or o.mesh is None:
            self.message.emit("Only mesh objects have editable geometry.", 4000)
            return False
        if self.scene.is_locked(oid):
            self.message.emit("This object is locked. Unlock it in the Scene panel to edit it.", 4000)
            return False
        self.mode = "edit"
        self.edit_id = oid
        self.selection = [oid]
        self.elem_sel = set()
        self.modeChanged.emit()
        self.selectionChanged.emit()
        self.sceneChanged.emit()
        return True

    def exit_edit(self):
        if self.mode != "edit":
            return
        self.mode = "object"
        self.edit_id = None
        self.elem_sel = set()
        self.modeChanged.emit()
        self.selectionChanged.emit()
        self.sceneChanged.emit()

    def set_elem_mode(self, m: str):
        if m == self.elem_mode:
            return
        obj = self.edit_obj
        if obj is not None and self.elem_sel:
            from ..modeling.editops import selected_vertices, selection_from_vertices
            verts = selected_vertices(obj.mesh, self.elem_mode, self.elem_sel)
            self.elem_mode = m
            self.elem_sel = selection_from_vertices(obj.mesh, verts, m)
        else:
            self.elem_mode = m
        self.modeChanged.emit()
        self.selectionChanged.emit()

    def set_elem_selection(self, sel, add=False, toggle=False):
        sel = set(sel)
        if toggle:
            self.elem_sel ^= sel
        elif add:
            self.elem_sel |= sel
        else:
            self.elem_sel = sel
        self.selectionChanged.emit()

    def _clamp_elem_sel(self):
        o = self.edit_obj
        if o is None or o.mesh is None:
            self.elem_sel = set()
            return
        if self.elem_mode == "vertex":
            n = o.mesh.n_verts
        elif self.elem_mode == "edge":
            n = len(o.mesh.edges()[0])
        else:
            n = o.mesh.n_faces
        self.elem_sel = {i for i in self.elem_sel if i < n}

    def set_tool(self, tool: str):
        if tool != self.tool:
            self.tool = tool
            self.toolChanged.emit()
