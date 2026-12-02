"""Left-hand tool palette: big, labelled icon buttons grouped by purpose."""
from __future__ import annotations

from PySide6.QtCore import Qt, QSize
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QGridLayout, QLabel, QToolButton, QScrollArea, QSizePolicy,
                               QMenu)


class HoverToolButton(QToolButton):
    """Tool button that reports hovering so the Help panel can explain it."""

    short_text = None

    def enterEvent(self, e):
        a = self.defaultAction()
        if a is not None:
            a.hover()
        super().enterEvent(e)

    def actionEvent(self, e):
        super().actionEvent(e)
        if self.short_text:
            self.setText(self.short_text)


def palette_button(action, menu: QMenu | None = None, text=None):
    b = HoverToolButton()
    b.setDefaultAction(action)
    if text:
        b.short_text = text
        b.setText(text)
    b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
    b.setIconSize(QSize(30, 30))
    b.setFixedSize(QSize(74, 58))
    b.setStyleSheet("QToolButton { font-size: 7.5pt; padding: 2px; }")
    if menu is not None:
        b.setMenu(menu)
        b.setPopupMode(QToolButton.MenuButtonPopup)
    return b


SECTIONS = [
    ("Tools", ["tool_select", "tool_move", "tool_rotate", "tool_scale"]),
    ("Create", ["create_cube", "create_sphere", "create_uvsphere", "create_icosphere", "create_cylinder",
                "create_cone", "create_torus", "create_plane", "create_circle", "create_pyramid",
                "create_capsule", "create_group"]),
    ("Landscape", ["create_terrain", "create_water", "sky_panel", "terrain_editor"]),
    ("Lights & Camera", ["create_light_sun", "create_light_point", "create_light_spot", "create_light_area",
                         "create_camera", "camera_view"]),
    ("Arrange", ["duplicate", "delete", "group", "ungroup", "mirror", "align", "land", "reset_all"]),
    ("Model", ["toggle_edit", "elem_vertex", "elem_edge", "elem_face", "extrude", "inset", "bevel", "loopcut",
               "subdivide", "union", "difference", "intersection"]),
    ("Render", ["render_image", "render_settings"]),
]

SHORT_LABELS = {
    "tool_select": "Select", "tool_move": "Move", "tool_rotate": "Rotate", "tool_scale": "Scale",
    "create_cube": "Cube", "create_sphere": "Sphere", "create_uvsphere": "UV Sphere", "create_icosphere": "Icosphere",
    "create_cylinder": "Cylinder", "create_cone": "Cone", "create_torus": "Torus", "create_plane": "Plane",
    "create_circle": "Circle", "create_pyramid": "Pyramid", "create_capsule": "Capsule", "create_group": "Empty",
    "create_terrain": "Terrain", "create_water": "Water", "sky_panel": "Sky / Fog", "terrain_editor": "Terrain Ed.",
    "create_light_sun": "Sun", "create_light_point": "Point", "create_light_spot": "Spot", "create_light_area": "Area",
    "create_camera": "Camera", "camera_view": "Cam View",
    "duplicate": "Duplicate", "delete": "Delete", "group": "Group", "ungroup": "Ungroup", "mirror": "Mirror",
    "align": "Align", "land": "Land", "reset_all": "Reset",
    "toggle_edit": "Edit Mode", "elem_vertex": "Vertex", "elem_edge": "Edge", "elem_face": "Face",
    "extrude": "Extrude", "inset": "Inset", "bevel": "Bevel", "loopcut": "Loop Cut", "subdivide": "Subdivide",
    "union": "Union", "difference": "Subtract", "intersection": "Intersect",
    "render_image": "Render", "render_settings": "Settings",
}


class ToolPalette(QWidget):
    def __init__(self, app, menus: dict):
        super().__init__()
        self.app = app
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(2)
        for title, ids in SECTIONS:
            lab = QLabel(title.upper())
            lab.setStyleSheet("color: #45c4bb; font-weight: bold; font-size: 7.5pt; padding: 6px 2px 2px 2px;"
                              "border-bottom: 1px solid #44484f;")
            lay.addWidget(lab)
            grid = QGridLayout()
            grid.setSpacing(2)
            for i, cid in enumerate(ids):
                b = palette_button(app.cmds.action(cid), menus.get(cid), SHORT_LABELS.get(cid))
                grid.addWidget(b, i // 2, i % 2)
            lay.addLayout(grid)
        lay.addStretch(1)
        scroll.setWidget(inner)
        self.setMinimumWidth(168)
