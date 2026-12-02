"""SNAP settings popover (opened from the SNAP button's dropdown arrow)."""
from __future__ import annotations

from PySide6.QtCore import Qt, QSize
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QCheckBox, QComboBox, QDoubleSpinBox, QLabel,
                               QListWidget, QListWidgetItem, QToolButton, QGridLayout, QFrame, QWidgetAction, QMenu,
                               QAbstractItemView)

from ..app.snapping import SNAP_TYPES, SNAP_LABELS, SNAP_HELP

GRID_STEPS = ["0.1", "0.25", "0.5", "1", "2", "5"]
ANGLE_STEPS = ["5", "15", "30", "45", "90"]


class SnapPanel(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setMinimumWidth(330)
        self.setStyleSheet("SnapPanel { background: #2e3034; }")
        self._loading = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 10)
        lay.setSpacing(6)
        title = QLabel("Snapping")
        title.setProperty("heading", True)
        lay.addWidget(title)
        self.master = QCheckBox("Snapping enabled  (Shift+Tab)")
        self.master.setStyleSheet("font-weight: bold;")
        self.master.setToolTip("Master switch. When off, moving behaves exactly as without snapping "
                               "(hold Ctrl for a temporary grid snap).")
        self.master.toggled.connect(lambda v: self._set("enabled", v))
        lay.addWidget(self.master)

        lay.addWidget(self._sep("Snap to"))
        grid = QGridLayout()
        grid.setSpacing(4)
        self.type_boxes = {}
        for i, t in enumerate(["vertex", "edge", "face", "center", "surface", "grid"]):
            cb = QCheckBox(SNAP_LABELS[t])
            cb.setToolTip(SNAP_HELP[t])
            cb.toggled.connect(lambda v, k=t: self._set(k, v))
            grid.addWidget(cb, i // 3, i % 3)
            self.type_boxes[t] = cb
        lay.addLayout(grid)
        self.align = QCheckBox("Align rotation to face / surface normal")
        self.align.setToolTip("When snapping onto a face or surface with a free move, turn the object so it "
                              "sits flat (e.g. a cylinder's end face onto a floor).")
        self.align.toggled.connect(lambda v: self._set("align_to_normal", v))
        lay.addWidget(self.align)

        lay.addWidget(self._sep("Grid"))
        row = QHBoxLayout()
        row.addWidget(QLabel("Increment:"))
        self.grid_inc = QComboBox()
        self.grid_inc.setEditable(True)
        self.grid_inc.addItems(GRID_STEPS)
        self.grid_inc.setToolTip("Grid step in world units (studs). Pick a value or type your own.")
        self.grid_inc.lineEdit().editingFinished.connect(self._grid_inc_changed)
        self.grid_inc.activated.connect(lambda _: self._grid_inc_changed())
        row.addWidget(self.grid_inc, 1)
        self.axis_boxes = {}
        for a in "XYZ":
            cb = QCheckBox(a)
            cb.setToolTip(f"Snap the {a} coordinate to the grid")
            cb.toggled.connect(lambda v, k=a: self._set(f"grid_{k.lower()}", v))
            row.addWidget(cb)
            self.axis_boxes[a] = cb
        lay.addLayout(row)

        lay.addWidget(self._sep("Rotate & Scale"))
        row = QHBoxLayout()
        self.rot = QCheckBox("Rotation steps:")
        self.rot.toggled.connect(lambda v: self._set("rotation", v))
        self.rot_inc = QComboBox()
        self.rot_inc.setEditable(True)
        self.rot_inc.addItems(ANGLE_STEPS)
        self.rot_inc.setToolTip("Angle step in degrees")
        self.rot_inc.lineEdit().editingFinished.connect(self._rot_inc_changed)
        self.rot_inc.activated.connect(lambda _: self._rot_inc_changed())
        row.addWidget(self.rot)
        row.addWidget(self.rot_inc, 1)
        row.addWidget(QLabel("°"))
        lay.addLayout(row)
        row = QHBoxLayout()
        self.scl = QCheckBox("Scale steps:")
        self.scl.toggled.connect(lambda v: self._set("scale", v))
        self.scl_inc = QDoubleSpinBox()
        self.scl_inc.setRange(0.001, 10)
        self.scl_inc.setDecimals(3)
        self.scl_inc.setSingleStep(0.05)
        self.scl_inc.setKeyboardTracking(False)
        self.scl_inc.valueChanged.connect(lambda v: self._set("scale_increment", float(v)))
        row.addWidget(self.scl)
        row.addWidget(self.scl_inc, 1)
        lay.addLayout(row)

        lay.addWidget(self._sep("Detection"))
        row = QHBoxLayout()
        row.addWidget(QLabel("Snap distance:"))
        self.dist = QDoubleSpinBox()
        self.dist.setRange(2, 80)
        self.dist.setDecimals(0)
        self.dist.setSuffix(" px")
        self.dist.setToolTip("How close (on screen) geometry must come before it locks on")
        self.dist.setKeyboardTracking(False)
        self.dist.valueChanged.connect(lambda v: self._set("distance_px", float(v)))
        row.addWidget(self.dist)
        row.addWidget(QLabel("Surface offset:"))
        self.offset = QDoubleSpinBox()
        self.offset.setRange(-10, 10)
        self.offset.setDecimals(3)
        self.offset.setSingleStep(0.05)
        self.offset.setToolTip("Gap kept between an object and the surface it follows")
        self.offset.setKeyboardTracking(False)
        self.offset.valueChanged.connect(lambda v: self._set("surface_offset", float(v)))
        row.addWidget(self.offset)
        lay.addLayout(row)

        lay.addWidget(self._sep("Priority (top wins when targets are equally close)"))
        prow = QHBoxLayout()
        self.prio = QListWidget()
        self.prio.setDragDropMode(QAbstractItemView.InternalMove)
        self.prio.setFixedHeight(128)
        self.prio.setToolTip("Drag to reorder, or use the arrows. Nearby targets of higher-priority types "
                             "win over slightly closer lower-priority ones.")
        self.prio.model().rowsMoved.connect(lambda *a: self._prio_changed())
        prow.addWidget(self.prio, 1)
        col = QVBoxLayout()
        for txt, d in (("▲", -1), ("▼", 1)):
            b = QToolButton()
            b.setText(txt)
            b.setToolTip("Move up" if d < 0 else "Move down")
            b.clicked.connect(lambda _=False, dd=d: self._move_prio(dd))
            col.addWidget(b)
        col.addStretch(1)
        prow.addLayout(col)
        lay.addLayout(prow)
        self.load()

    def _sep(self, text):
        lab = QLabel(text.upper())
        lab.setStyleSheet("color:#45c4bb; font-weight:bold; font-size:7.5pt; padding-top:4px;"
                          "border-bottom:1px solid #44484f;")
        return lab

    @property
    def s(self):
        return self.app.doc.snap

    def load(self):
        self._loading = True
        s = self.s
        self.master.setChecked(s.enabled)
        for t, cb in self.type_boxes.items():
            cb.setChecked(s.type_on(t))
        self.align.setChecked(s.align_to_normal)
        self.grid_inc.setEditText(f"{s.grid_increment:g}")
        for a, cb in self.axis_boxes.items():
            cb.setChecked(getattr(s, f"grid_{a.lower()}"))
        self.rot.setChecked(s.rotation)
        self.rot_inc.setEditText(f"{s.rotation_increment:g}")
        self.scl.setChecked(s.scale)
        self.scl_inc.setValue(s.scale_increment)
        self.dist.setValue(s.distance_px)
        self.offset.setValue(s.surface_offset)
        self.prio.clear()
        for t in s.priority:
            it = QListWidgetItem(SNAP_LABELS[t])
            it.setData(Qt.UserRole, t)
            it.setToolTip(SNAP_HELP[t])
            self.prio.addItem(it)
        self._loading = False

    def _set(self, field, value):
        if self._loading:
            return
        setattr(self.s, field, value)
        self.app.snap_settings_changed()

    def _grid_inc_changed(self):
        try:
            v = float(self.grid_inc.currentText().replace(",", "."))
            if v > 0:
                self._set("grid_increment", v)
                return
        except ValueError:
            pass
        self.grid_inc.setEditText(f"{self.s.grid_increment:g}")

    def _rot_inc_changed(self):
        try:
            v = float(self.rot_inc.currentText().replace(",", "."))
            if 0 < v <= 360:
                self._set("rotation_increment", v)
                return
        except ValueError:
            pass
        self.rot_inc.setEditText(f"{self.s.rotation_increment:g}")

    def _prio_changed(self):
        order = [self.prio.item(i).data(Qt.UserRole) for i in range(self.prio.count())]
        if sorted(order) == sorted(SNAP_TYPES):
            self._set("priority", order)

    def _move_prio(self, d):
        r = self.prio.currentRow()
        if r < 0:
            return
        nr = r + d
        if not (0 <= nr < self.prio.count()):
            return
        it = self.prio.takeItem(r)
        self.prio.insertItem(nr, it)
        self.prio.setCurrentRow(nr)
        self._prio_changed()


def snap_menu(app, parent):
    """A dropdown menu hosting the SnapPanel (clicks inside don't close it)."""
    menu = QMenu(parent)
    panel = SnapPanel(app)
    wa = QWidgetAction(menu)
    wa.setDefaultWidget(panel)
    menu.addAction(wa)
    menu.aboutToShow.connect(panel.load)
    return menu, panel
