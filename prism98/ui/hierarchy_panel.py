"""Scene hierarchy: collections, objects, groups; visibility & lock toggles; drag-and-drop."""
from __future__ import annotations

from PySide6.QtCore import Qt, QSize, QTimer
from PySide6.QtGui import QAction, QFont, QColor
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QTreeWidget, QTreeWidgetItem, QLineEdit,
                               QToolButton, QMenu, QAbstractItemView, QHeaderView, QInputDialog)

from ..app import operations as ops
from .icons import icon

KIND_ICONS = {"mesh": "cube", "terrain": "terrain", "camera": "camera", "group": "group_obj"}
LIGHT_ICONS = {"point": "point_light", "sun": "sun_light", "spot": "spot_light", "area": "area_light"}


class SceneTree(QTreeWidget):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)

    def dropEvent(self, e):
        target = self.itemAt(e.position().toPoint())
        dragged = [it.data(0, Qt.UserRole) for it in self.selectedItems()]
        ids = [d[1] for d in dragged if d and d[0] == "obj"]
        e.ignore()
        if not ids:
            return
        doc = self.panel.doc
        if target is None:
            ops.move_to_collection(doc, ids, doc.scene.collections[0].name)
            return
        kind, key = target.data(0, Qt.UserRole)
        pos = self.dropIndicatorPosition()
        if kind == "col":
            ops.move_to_collection(doc, ids, key)
        elif pos == QAbstractItemView.OnItem:
            if ops.parent_to(doc, ids, key) is False:
                doc.message.emit("Can't parent an object to itself or to one of its children.", 4000)
        else:
            # dropped between items: same parent as target
            tobj = doc.scene.objects.get(key)
            if tobj is not None:
                if tobj.parent:
                    ops.parent_to(doc, ids, tobj.parent)
                else:
                    ops.move_to_collection(doc, ids, tobj.collection)


class HierarchyPanel(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.doc = app.doc
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(4)
        bar = QHBoxLayout()
        bar.setSpacing(2)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter objects by name…")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(lambda _: self.rebuild(force=True))
        bar.addWidget(self.filter, 1)
        for cid in ("new_collection", "group", "delete"):
            b = QToolButton()
            b.setDefaultAction(app.cmds.action(cid))
            b.setIconSize(QSize(18, 18))
            bar.addWidget(b)
        lay.addLayout(bar)
        self.tree = SceneTree(self)
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["Name", "", ""])
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.Fixed)
        self.tree.header().setSectionResizeMode(2, QHeaderView.Fixed)
        self.tree.setColumnWidth(1, 26)
        self.tree.setColumnWidth(2, 26)
        self.tree.headerItem().setIcon(1, icon("eye"))
        self.tree.headerItem().setIcon(2, icon("lock"))
        self.tree.headerItem().setToolTip(1, "Visible: click to show or hide")
        self.tree.headerItem().setToolTip(2, "Locked: click to lock (prevents selecting/moving in the viewport)")
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setIconSize(QSize(18, 18))
        self.tree.setAlternatingRowColors(True)
        self.tree.setEditTriggers(QAbstractItemView.EditKeyPressed | QAbstractItemView.SelectedClicked)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context)
        self.tree.itemSelectionChanged.connect(self._tree_selection)
        self.tree.itemClicked.connect(self._clicked)
        self.tree.itemDoubleClicked.connect(self._double_clicked)
        self.tree.itemChanged.connect(self._item_changed)
        self.tree.itemExpanded.connect(lambda it: self._expanded(it, True))
        self.tree.itemCollapsed.connect(lambda it: self._expanded(it, False))
        lay.addWidget(self.tree, 1)
        self._sig = None
        self._syncing = False
        self.doc.sceneChanged.connect(self._schedule)
        self.doc.selectionChanged.connect(self.sync_selection)
        self._pending = False
        self.rebuild(force=True)

    # --------------------------------------------------------------- build
    def _signature(self):
        sc = self.doc.scene
        return (tuple((o.id, o.name, o.parent, o.collection, o.visible, o.locked, o.kind,
                       o.light.type if o.light else None, sc.active_camera == o.id)
                      for o in (sc.objects[i] for i in sc.order)),
                tuple((c.name, c.visible) for c in sc.collections),
                getattr(self.doc, "active_collection", None), self.filter.text())

    def _schedule(self):
        if not self._pending:
            self._pending = True
            QTimer.singleShot(0, self._do)

    def _do(self):
        self._pending = False
        self.rebuild()

    def rebuild(self, force=False):
        sig = self._signature()
        if not force and sig == self._sig:
            return
        self._sig = sig
        sc = self.doc.scene
        flt = self.filter.text().strip().lower()
        self._syncing = True
        self.tree.blockSignals(True)
        scroll = self.tree.verticalScrollBar().value()
        self.tree.clear()
        active_col = getattr(self.doc, "active_collection", None) or (sc.collections[0].name if sc.collections else None)
        bold = QFont()
        bold.setBold(True)

        def add_obj(parent_item, o):
            if flt and flt not in o.name.lower() and not any(flt in d.name.lower() for d in sc.descendants(o.id)):
                return
            it = QTreeWidgetItem(parent_item)
            it.setText(0, o.name)
            name = KIND_ICONS.get(o.kind, "cube")
            if o.kind == "light" and o.light:
                name = LIGHT_ICONS.get(o.light.type, "point_light")
            it.setIcon(0, icon(name))
            tip = o.kind.title()
            if o.kind == "camera" and sc.active_camera == o.id:
                it.setText(0, o.name + "  (render camera)")
                tip = "Active render camera"
            it.setToolTip(0, f"{o.name} - {tip}. Double-click to rename; drag onto another object to parent it.")
            it.setIcon(1, icon("eye" if o.visible else "eye_off"))
            it.setIcon(2, icon("lock" if o.locked else "unlock"))
            it.setToolTip(1, "Click to hide" if o.visible else "Click to show")
            it.setToolTip(2, "Click to unlock" if o.locked else "Click to lock")
            it.setData(0, Qt.UserRole, ("obj", o.id))
            it.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled | Qt.ItemIsEditable | Qt.ItemIsDragEnabled |
                        Qt.ItemIsDropEnabled)
            if not sc.is_visible(o.id):
                it.setForeground(0, QColor("#7b8189"))
            for c in sc.children(o.id):
                add_obj(it, c)
            it.setExpanded(o.expanded or bool(flt))

        for col in sc.collections:
            ci = QTreeWidgetItem(self.tree)
            label = col.name + ("   ◆ new objects go here" if col.name == active_col and len(sc.collections) > 1 else "")
            ci.setText(0, label)
            ci.setIcon(0, icon("collection"))
            ci.setFont(0, bold)
            ci.setIcon(1, icon("eye" if col.visible else "eye_off"))
            ci.setData(0, Qt.UserRole, ("col", col.name))
            ci.setToolTip(0, "Collection: a folder for organising objects. Right-click for options; "
                             "drag objects here to move them.")
            ci.setFlags(Qt.ItemIsEnabled | Qt.ItemIsDropEnabled | Qt.ItemIsSelectable)
            for o in sc.roots(col.name):
                add_obj(ci, o)
            ci.setExpanded(col.expanded or bool(flt))
        self.tree.blockSignals(False)
        self._syncing = False
        self.tree.verticalScrollBar().setValue(scroll)
        self.sync_selection()

    def _items(self):
        out = []

        def walk(it):
            out.append(it)
            for i in range(it.childCount()):
                walk(it.child(i))
        for i in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(i))
        return out

    def sync_selection(self):
        sel = set(self.doc.selection)
        self._syncing = True
        self.tree.blockSignals(True)
        cur = None
        for it in self._items():
            d = it.data(0, Qt.UserRole)
            on = bool(d and d[0] == "obj" and d[1] in sel)
            it.setSelected(on)
            if on and self.doc.selection and d[1] == self.doc.selection[-1]:
                cur = it
        if cur is not None:
            self.tree.scrollToItem(cur)
        self.tree.blockSignals(False)
        self._syncing = False

    # -------------------------------------------------------------- events
    def _tree_selection(self):
        if self._syncing:
            return
        ids = []
        for it in self.tree.selectedItems():
            d = it.data(0, Qt.UserRole)
            if d and d[0] == "obj":
                ids.append(d[1])
        cur = self.tree.currentItem()
        if cur is not None:
            d = cur.data(0, Qt.UserRole)
            if d and d[0] == "obj" and d[1] in ids:
                ids.remove(d[1])
                ids.append(d[1])
        if self.doc.mode == "edit" and ids != [self.doc.edit_id]:
            self.doc.exit_edit()
        self.doc.select(ids)

    def _clicked(self, it, col):
        d = it.data(0, Qt.UserRole)
        if not d:
            return
        kind, key = d
        if kind == "col":
            self.doc.active_collection = key
            if col == 1:
                ops.toggle_collection_visibility(self.doc, key)
            else:
                self.rebuild(force=True)
            return
        o = self.doc.scene.objects.get(key)
        if o is None:
            return
        if col == 1:
            ops.set_visibility(self.doc, [key], not o.visible)
        elif col == 2:
            ops.set_locked(self.doc, [key], not o.locked)

    def _double_clicked(self, it, col):
        d = it.data(0, Qt.UserRole)
        if d and d[0] == "obj" and col == 0:
            o = self.doc.scene.objects.get(d[1])
            if o:
                self.tree.blockSignals(True)
                it.setText(0, o.name)
                self.tree.blockSignals(False)
            self.tree.editItem(it, 0)
        elif d and d[0] == "col":
            self.rename_collection(d[1])

    def _item_changed(self, it, col):
        if self._syncing or col != 0:
            return
        d = it.data(0, Qt.UserRole)
        if d and d[0] == "obj":
            ops.rename(self.doc, d[1], it.text(0))

    def _expanded(self, it, state):
        if self._syncing:
            return
        d = it.data(0, Qt.UserRole)
        if not d:
            return
        if d[0] == "obj" and d[1] in self.doc.scene.objects:
            self.doc.scene.objects[d[1]].expanded = state
        elif d[0] == "col":
            for c in self.doc.scene.collections:
                if c.name == d[1]:
                    c.expanded = state

    def rename_collection(self, name):
        new, ok = QInputDialog.getText(self, "Rename Collection", "New name:", text=name)
        if ok:
            ops.rename_collection(self.doc, name, new)

    def _context(self, pos):
        it = self.tree.itemAt(pos)
        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        cmds = self.app.cmds
        if it is not None:
            d = it.data(0, Qt.UserRole)
            if d and d[0] == "col":
                name = d[1]
                a = menu.addAction(icon("collection"), "Add New Objects Here")
                a.triggered.connect(lambda: (setattr(self.doc, "active_collection", name), self.rebuild(force=True)))
                menu.addAction("Rename Collection…").triggered.connect(lambda: self.rename_collection(name))
                menu.addAction(icon("eye"), "Show / Hide Collection").triggered.connect(
                    lambda: ops.toggle_collection_visibility(self.doc, name))
                menu.addAction(icon("delete"), "Delete Collection (keeps objects)").triggered.connect(
                    lambda: self._safe(lambda: ops.delete_collection(self.doc, name)))
                menu.addSeparator()
                menu.addAction(cmds.action("new_collection"))
                menu.exec(self.tree.viewport().mapToGlobal(pos))
                return
        for cid in ("rename", "duplicate", "delete", None, "group", "ungroup", None, "hide", "unhide_all",
                    "lock", "unlock_all", None, "frame_selected", "set_active_camera"):
            if cid is None:
                menu.addSeparator()
            else:
                menu.addAction(cmds.action(cid))
        sub = menu.addMenu(icon("collection"), "Move to Collection")
        for c in self.doc.scene.collections:
            sub.addAction(c.name).triggered.connect(
                lambda _=False, n=c.name: self._safe(lambda: ops.move_to_collection(self.doc, self.doc.selection, n)))
        sub.addSeparator()
        sub.addAction(cmds.action("new_collection"))
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _safe(self, fn):
        try:
            fn()
        except ops.OpError as e:
            self.doc.message.emit(str(e), 5000)

    def start_rename(self):
        for it in self.tree.selectedItems():
            d = it.data(0, Qt.UserRole)
            if d and d[0] == "obj" and self.doc.selection and d[1] == self.doc.selection[-1]:
                self._double_clicked(it, 0)
                return True
        return False
