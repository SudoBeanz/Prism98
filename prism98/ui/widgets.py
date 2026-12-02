"""Reusable form widgets: colour swatches, slider+spinbox fields, XYZ fields."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QPushButton, QColorDialog, QSlider, QDoubleSpinBox,
                               QSpinBox, QLabel, QGroupBox, QFormLayout, QSizePolicy, QToolButton,
                               QVBoxLayout, QFrame)


def to_qcolor(c):
    return QColor.fromRgbF(float(np.clip(c[0], 0, 1)), float(np.clip(c[1], 0, 1)), float(np.clip(c[2], 0, 1)))


class ColorButton(QPushButton):
    colorChanged = Signal(tuple)

    def __init__(self, color=(1, 1, 1), parent=None, tip="Click to choose a colour"):
        super().__init__(parent)
        self._color = tuple(color)
        self.setFixedHeight(24)
        self.setMinimumWidth(60)
        self.setToolTip(tip)
        self.clicked.connect(self._pick)
        self._apply()

    def color(self):
        return self._color

    def setColor(self, c):
        c = tuple(float(x) for x in c)
        if c != self._color:
            self._color = c
            self._apply()

    def _apply(self):
        q = to_qcolor(self._color)
        txt = "#222" if q.lightnessF() > 0.55 else "#eee"
        self.setText(q.name().upper())
        self.setStyleSheet(f"QPushButton {{ background: {q.name()}; color: {txt}; border: 1px solid #111;"
                           f" border-radius: 3px; font-size: 8pt; padding: 2px; }}"
                           f"QPushButton:hover {{ border: 1px solid #45c4bb; }}")

    def _pick(self):
        start = to_qcolor(self._color)
        dlg = QColorDialog(start, self.window())
        dlg.setOption(QColorDialog.DontUseNativeDialog, True)
        dlg.currentColorChanged.connect(lambda q: self._live(q))
        if dlg.exec():
            self._live(dlg.selectedColor())
        else:
            self._live(start)

    def _live(self, q: QColor):
        c = (q.redF(), q.greenF(), q.blueF())
        if c != self._color:
            self._color = c
            self._apply()
            self.colorChanged.emit(c)


class SliderField(QWidget):
    """A slider paired with a spin box. Emits valueChanged(float) while dragging."""
    valueChanged = Signal(float)

    def __init__(self, lo, hi, value=0.0, decimals=2, step=None, integer=False, suffix="", parent=None,
                 soft_max=None):
        super().__init__(parent)
        self.lo, self.hi = lo, hi
        self.integer = integer
        self.slider_hi = soft_max if soft_max is not None else hi
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 1000)
        self.slider.setMinimumWidth(70)
        if integer:
            self.spin = QSpinBox()
            self.spin.setRange(int(lo), int(hi))
            self.spin.setSingleStep(int(step or 1))
        else:
            self.spin = QDoubleSpinBox()
            self.spin.setRange(lo, hi)
            self.spin.setDecimals(decimals)
            self.spin.setSingleStep(step or (hi - lo) / 100.0)
        if suffix:
            self.spin.setSuffix(suffix)
        self.spin.setFixedWidth(78)
        self.spin.setKeyboardTracking(False)
        lay.addWidget(self.slider, 1)
        lay.addWidget(self.spin)
        self.slider.valueChanged.connect(self._from_slider)
        self.spin.valueChanged.connect(self._from_spin)
        self.setValue(value)

    def _to_slider(self, v):
        return int(round((v - self.lo) / max(self.slider_hi - self.lo, 1e-9) * 1000))

    def _from_slider(self, s):
        v = self.lo + (self.slider_hi - self.lo) * s / 1000.0
        if self.integer:
            v = int(round(v))
        self.spin.blockSignals(True)
        self.spin.setValue(v)
        self.spin.blockSignals(False)
        self.valueChanged.emit(float(v))

    def _from_spin(self, v):
        self.slider.blockSignals(True)
        self.slider.setValue(max(0, min(1000, self._to_slider(v))))
        self.slider.blockSignals(False)
        self.valueChanged.emit(float(v))

    def value(self):
        return float(self.spin.value())

    def setValue(self, v):
        if self.slider.isSliderDown() or self.spin.hasFocus():
            return
        self.spin.blockSignals(True)
        self.slider.blockSignals(True)
        self.spin.setValue(int(round(v)) if self.integer else float(v))
        self.slider.setValue(max(0, min(1000, self._to_slider(v))))
        self.spin.blockSignals(False)
        self.slider.blockSignals(False)

    def setToolTip(self, t):
        super().setToolTip(t)
        self.slider.setToolTip(t)
        self.spin.setToolTip(t)


class Vec3Field(QWidget):
    valueChanged = Signal(object)

    COLORS = ("#e8574a", "#7bd34f", "#4f8ff0")

    def __init__(self, decimals=3, step=0.1, lo=-1e6, hi=1e6, suffix="", parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        self.spins = []
        for i, name in enumerate("XYZ"):
            lab = QLabel(name)
            lab.setStyleSheet(f"color: {self.COLORS[i]}; font-weight: bold;")
            lab.setFixedWidth(10)
            sp = QDoubleSpinBox()
            sp.setRange(lo, hi)
            sp.setDecimals(decimals)
            sp.setSingleStep(step)
            sp.setKeyboardTracking(False)
            sp.setSuffix(suffix)
            sp.setMinimumWidth(56)
            sp.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            sp.valueChanged.connect(self._changed)
            lay.addWidget(lab)
            lay.addWidget(sp, 1)
            self.spins.append(sp)

    def _changed(self, _):
        self.valueChanged.emit(self.value())

    def value(self):
        return np.array([s.value() for s in self.spins])

    def setValue(self, v):
        for s, x in zip(self.spins, v):
            if s.hasFocus():
                continue
            s.blockSignals(True)
            s.setValue(float(x))
            s.blockSignals(False)


def section(title, parent=None):
    box = QGroupBox(title, parent)
    form = QFormLayout(box)
    form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
    form.setHorizontalSpacing(8)
    form.setVerticalSpacing(5)
    form.setContentsMargins(8, 12, 8, 8)
    return box, form


def hint(text):
    lab = QLabel(text)
    lab.setWordWrap(True)
    lab.setProperty("hint", True)
    return lab


def heading(text):
    lab = QLabel(text)
    lab.setProperty("heading", True)
    return lab


def action_button(action, text_beside=True, size=22):
    from .tool_palette import HoverToolButton
    b = HoverToolButton()
    b.setDefaultAction(action)
    b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon if text_beside else Qt.ToolButtonIconOnly)
    from PySide6.QtCore import QSize
    b.setIconSize(QSize(size, size))
    b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    if text_beside:
        b.setProperty("textual", True)
    return b


def hline():
    f = QFrame()
    f.setFrameShape(QFrame.HLine)
    f.setStyleSheet("color: #44484f;")
    return f
