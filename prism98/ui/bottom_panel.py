"""Bottom area: tool options + 'adjust last operation', contextual help, and undo history."""
from __future__ import annotations

from PySide6.QtCore import Qt, QSize, QTimer
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QVBoxLayout, QSplitter, QLabel, QListWidget, QListWidgetItem,
                               QTextBrowser, QCheckBox, QComboBox, QDoubleSpinBox, QSpinBox, QFormLayout, QGroupBox,
                               QToolButton, QFrame)

from .icons import icon, pixmap
from .widgets import heading, hint

TOOL_INFO = {
    "select": ("select", "Select Tool", "Click an object to select it. Shift-click adds or removes objects. "
               "Drag across empty space to box-select. Right-click an object for more options."),
    "move": ("move", "Move Tool", "Drag a coloured arrow to move along that axis (red X, green Y, blue Z), a "
             "small square to move on a plane, or the white centre box to move freely. You can also drag an "
             "object directly. Turn on SNAP (toolbar or Shift+Tab) to lock onto vertices, edges, faces, centres, "
             "surfaces or the grid; hold Ctrl for a quick grid snap."),
    "rotate": ("rotate", "Rotate Tool", "Drag a coloured ring to rotate around that axis, or the outer white "
               "ring to spin around your view direction. Hold Ctrl to snap to 15° steps."),
    "scale": ("scale", "Scale Tool", "Drag an axis handle to stretch along it, or the centre box to scale "
              "evenly. Hold Ctrl to snap to 0.1 steps."),
    "loopcut": ("loopcut", "Loop Cut Tool", "Hover over an edge: a yellow line previews where the cut goes. "
                "Click to add an edge loop. Change the number of cuts in 'Adjust Last Operation'."),
}

WELCOME_HELP = """
<h3 style="color:#45c4bb">Getting started</h3>
<ol style="margin-left:-20px">
<li><b>Create</b> something with the palette on the left (try <i>Cube</i> or <i>Terrain</i>).</li>
<li><b>Select</b> it by clicking; its settings appear on the right.</li>
<li><b>Move/Rotate/Scale</b> with the tools at the top of the left palette (G, R, S).</li>
<li><b>Edit shape</b>: press <b>Tab</b> for Edit Mode, then extrude, bevel or loop cut.</li>
<li><b>Materials</b>: open the Materials tab on the right and apply a preset.</li>
<li><b>Sky</b>: pick a sky preset in the Sky &amp; Atmosphere tab.</li>
<li><b>Render</b>: add a camera, then press <b>F12</b>.</li>
</ol>
<p><b>Navigate</b>: hold the right mouse button to look around and use W A S D / Q E to fly (Shift faster, Ctrl slower). Middle-drag orbits, the wheel zooms.</p>
<p>Hover over any button to learn what it does. Press <b>F3</b> to search all commands.</p>
"""


class BottomPanel(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.doc = app.doc
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        split = QSplitter(Qt.Horizontal)
        lay.addWidget(split)

        # ---- tool options
        opts = QWidget()
        ol = QVBoxLayout(opts)
        ol.setContentsMargins(4, 0, 4, 0)
        ol.setSpacing(4)
        head = QHBoxLayout()
        self.tool_icon = QLabel()
        self.tool_name = heading("")
        head.addWidget(self.tool_icon)
        head.addWidget(self.tool_name, 1)
        ol.addLayout(head)
        row = QHBoxLayout()
        self.space = QComboBox()
        self.space.addItem("Global axes", "global")
        self.space.addItem("Local (object) axes", "local")
        self.space.setToolTip("Orientation of the move/rotate gizmo")
        self.space.activated.connect(self._space)
        row.addWidget(QLabel("Gizmo:"))
        row.addWidget(self.space)
        ol.addLayout(row)
        self.snap_label = QLabel()
        self.snap_label.setWordWrap(True)
        self.snap_label.setToolTip("Current snapping state. Toggle with the SNAP button on the toolbar "
                                   "(the arrow next to it opens the snap settings) or Shift+Tab.")
        ol.addWidget(self.snap_label)
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Fly speed:"))
        self.fly = QDoubleSpinBox()
        self.fly.setRange(0.05, 2000)
        self.fly.setDecimals(1)
        self.fly.setSuffix(" units/s")
        self.fly.setKeyboardTracking(False)
        self.fly.setToolTip("Camera speed for right-drag + WASD/QE navigation. Shift = 3× faster, Ctrl = slower, "
                            "mouse wheel adjusts it while flying.")
        self.fly.valueChanged.connect(lambda v: self.app.viewport.set_fly_speed(v))
        row2.addWidget(self.fly, 1)
        ol.addLayout(row2)
        self.adjust_box = QGroupBox("Adjust Last Operation")
        self.adjust_form = QFormLayout(self.adjust_box)
        self.adjust_form.setContentsMargins(6, 12, 6, 6)
        ol.addWidget(self.adjust_box)
        ol.addStretch(1)
        from PySide6.QtWidgets import QScrollArea
        opts_scroll = QScrollArea()
        opts_scroll.setWidgetResizable(True)
        opts_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        opts_scroll.setWidget(opts)
        opts_scroll.setMinimumWidth(300)
        split.addWidget(opts_scroll)

        # ---- help
        self.help = QTextBrowser()
        self.help.setOpenExternalLinks(False)
        self.help.setStyleSheet("QTextBrowser { background: #25272b; border: 1px solid #141517; padding: 4px; }")
        split.addWidget(self.help)

        # ---- history
        hw = QWidget()
        hl = QVBoxLayout(hw)
        hl.setContentsMargins(4, 0, 0, 0)
        hl.addWidget(heading("Undo History"))
        self.history = QListWidget()
        self.history.setToolTip("Click a step to jump back (or forward) to it")
        self.history.itemClicked.connect(self._jump)
        hl.addWidget(self.history, 1)
        split.addWidget(hw)
        split.setSizes([330, 520, 240])

        self.doc.toolChanged.connect(self.update_tool)
        self.doc.modeChanged.connect(self.update_tool)
        self.doc.historyChanged.connect(self.update_history)
        self.doc.historyChanged.connect(self.update_adjust)
        self.update_tool()
        self.update_history()
        self.update_adjust()
        self.update_snap()
        self.update_fly_speed()
        self.show_default_help()

    def update_snap(self):
        s = self.doc.snap
        color = "#f0a540" if s.enabled else "#8b929b"
        self.snap_label.setText(f"<span style='color:{color}; font-weight:bold'>{s.summary()}</span>")

    def update_fly_speed(self):
        if not self.fly.hasFocus():
            self.fly.blockSignals(True)
            self.fly.setValue(self.app.viewport.fly_speed)
            self.fly.blockSignals(False)

    # --------------------------------------------------------------- tool
    def _space(self, i):
        self.app.viewport.gizmo_space = self.space.itemData(i)
        self.app.viewport.update()

    def update_tool(self):
        t = self.doc.tool
        ic, name, _ = TOOL_INFO.get(t, ("select", t.title(), ""))
        self.tool_icon.setPixmap(pixmap(ic, 24))
        mode = "Edit Mode" if self.doc.mode == "edit" else "Object Mode"
        self.tool_name.setText(f"{name}   ·   {mode}")
        self.show_tool_help()

    def show_tool_help(self):
        t = self.doc.tool
        ic, name, text = TOOL_INFO.get(t, ("select", t.title(), ""))
        extra = ""
        if self.doc.mode == "edit":
            extra = ("<p><b>Edit Mode</b>: you're changing the shape of <i>%s</i>. Choose Vertex (1), Edge (2) or "
                     "Face (3) selection. Modelling tools: Extrude (E), Inset (I), Bevel (Ctrl+B), Loop Cut "
                     "(Ctrl+R), Subdivide, Delete (X). Press Tab to finish.</p>" %
                     (self.doc.edit_obj.name if self.doc.edit_obj else ""))
        self.help.setHtml(f"<h3 style='color:#45c4bb'>{name}</h3><p>{text}</p>{extra}" + WELCOME_HELP)

    def show_default_help(self):
        self.show_tool_help()

    def show_command_help(self, cmd):
        sc = cmd.shortcut_text()
        sc_html = f"<p><b>Shortcut:</b> {sc}</p>" if sc else ""
        where = f"<p style='color:#8b929b'>Menu: {cmd.category}</p>" if cmd.category else ""
        self.help.setHtml(f"<h3 style='color:#45c4bb'>{cmd.label}</h3><p>{cmd.help}</p>{sc_html}{where}")

    # ------------------------------------------------------------ history
    def update_history(self):
        self.history.blockSignals(True)
        self.history.clear()
        for i, e in enumerate(self.doc.history):
            it = QListWidgetItem(("▶ " if i == self.doc.hindex else "   ") + e.label)
            if i > self.doc.hindex:
                it.setForeground(Qt.gray)
            it.setData(Qt.UserRole, i)
            self.history.addItem(it)
        self.history.scrollToItem(self.history.item(self.doc.hindex))
        self.history.blockSignals(False)

    def _jump(self, it):
        self.doc.jump(it.data(Qt.UserRole))

    # ------------------------------------------------------- adjust panel
    def update_adjust(self):
        while self.adjust_form.rowCount():
            self.adjust_form.removeRow(0)
        op = self.doc.last_op
        if not op:
            self.adjust_box.setTitle("Adjust Last Operation")
            self.adjust_form.addRow(hint("After Extrude, Inset, Bevel, Loop Cut or Subdivide, fine-tune the result "
                                         "here: values update live."))
            return
        label, fn, params, spec = op
        self.adjust_box.setTitle(f"Adjust: {label}")
        for key, text, typ, lo, hi, step in spec:
            if typ == "int":
                w = QSpinBox()
                w.setRange(int(lo), int(hi))
                w.setSingleStep(int(step))
                w.setValue(int(params[key]))
            else:
                w = QDoubleSpinBox()
                w.setRange(lo, hi)
                w.setDecimals(3)
                w.setSingleStep(step)
                w.setValue(float(params[key]))
            w.setKeyboardTracking(False)
            w.valueChanged.connect(lambda v, k=key: self._readjust(k, v))
            self.adjust_form.addRow(text + ":", w)

    def _readjust(self, key, value):
        op = self.doc.last_op
        if not op:
            return
        params = dict(op[2])
        params[key] = value
        from ..app.operations import OpError
        from ..modeling.editops import EditError
        try:
            self.doc.historyChanged.disconnect(self.update_adjust)
            self.doc.readjust(params)
        except (OpError, EditError) as e:
            self.doc.message.emit(str(e), 5000)
        finally:
            self.doc.historyChanged.connect(self.update_adjust)
