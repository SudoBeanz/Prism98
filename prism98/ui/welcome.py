"""Beginner-friendly welcome screen."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt, QSize, QRectF, QPointF
from PySide6.QtGui import QPainter, QLinearGradient, QColor, QFont, QPainterPath, QRadialGradient, QBrush, QPen
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, QListWidget,
                               QListWidgetItem, QCheckBox, QWidget, QFrame)

from .. import __version__
from .icons import icon


class Banner(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(150)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        g = QLinearGradient(0, 0, 0, h)
        g.setColorAt(0, QColor("#1f3f78"))
        g.setColorAt(0.65, QColor("#e9965a"))
        g.setColorAt(1, QColor("#f6c98a"))
        p.fillRect(self.rect(), g)
        sun = QRadialGradient(QPointF(w * 0.72, h * 0.62), 60)
        sun.setColorAt(0, QColor(255, 250, 220, 255))
        sun.setColorAt(0.3, QColor(255, 220, 150, 200))
        sun.setColorAt(1, QColor(255, 200, 120, 0))
        p.setBrush(QBrush(sun))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(w * 0.72, h * 0.62), 60, 60)
        for layer, (col, base, amp, seed) in enumerate([("#6b4a6e", 0.62, 0.38, 1.3), ("#3d2c4a", 0.75, 0.3, 2.7),
                                                        ("#1d1826", 0.88, 0.22, 4.1)]):
            path = QPainterPath()
            path.moveTo(0, h)
            import math
            for i in range(0, w + 8, 8):
                x = i / max(w, 1)
                y = base - amp * (0.5 * abs(math.sin(x * 7 + seed)) + 0.3 * abs(math.sin(x * 17 + seed * 2))
                                  + 0.2 * abs(math.sin(x * 37 + seed * 3)))
                path.lineTo(i, h * y)
            path.lineTo(w, h)
            path.closeSubpath()
            p.setBrush(QColor(col))
            p.drawPath(path)
        f = QFont("Segoe UI", 34)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(0, 0, 0, 120))
        p.drawText(QRectF(32, 22, w, 60), Qt.AlignLeft, "Prism98")
        p.setPen(QColor("#ffffff"))
        p.drawText(QRectF(30, 20, w, 60), Qt.AlignLeft, "Prism98")
        f2 = QFont("Segoe UI", 11)
        p.setFont(f2)
        p.setPen(QColor("#fff3dc"))
        p.drawText(QRectF(34, 78, w, 30), Qt.AlignLeft, f"3D modelling & landscape studio   ·   v{__version__}")


class WelcomeDialog(QDialog):
    def __init__(self, parent, recent: list[str], has_recovery: bool, show_on_start: bool):
        super().__init__(parent)
        self.setWindowTitle("Welcome to Prism98")
        self.setWindowIcon(icon("terrain"))
        self.setMinimumSize(720, 520)
        self.choice = ("close", None)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 10)
        lay.addWidget(Banner())
        body = QHBoxLayout()
        body.setContentsMargins(16, 10, 16, 0)
        lay.addLayout(body, 1)

        left = QVBoxLayout()
        title = QLabel("Start something")
        title.setProperty("heading", True)
        left.addWidget(title)

        def big(icon_name, text, sub, cb, accent=False):
            b = QPushButton(icon(icon_name), f"  {text}")
            b.setIconSize(QSize(32, 32))
            b.setMinimumHeight(46)
            b.setStyleSheet("text-align: left; padding-left: 12px; font-size: 10pt;")
            if accent:
                b.setProperty("accent", True)
            b.setToolTip(sub)
            b.clicked.connect(cb)
            left.addWidget(b)
            s = QLabel(sub)
            s.setProperty("hint", True)
            s.setWordWrap(True)
            left.addWidget(s)

        big("terrain", "New Landscape Scene", "Starts with mountains, water, a sky and a camera, ready to render.",
            lambda: self._done(("landscape", None)), accent=True)
        big("new", "New Empty Scene", "A blank scene with a grid: build your own models from scratch.",
            lambda: self._done(("new", None)))
        big("open", "Open Project…", "Open a .prism98 project file from disk.",
            lambda: self._done(("open", None)))
        if has_recovery:
            big("history", "Recover Unsaved Work", "Prism98 closed unexpectedly last time. Restore the automatic backup.",
                lambda: self._done(("recover", None)))
        left.addStretch(1)
        body.addLayout(left, 3)

        right = QVBoxLayout()
        t2 = QLabel("Recent projects")
        t2.setProperty("heading", True)
        right.addWidget(t2)
        self.recent = QListWidget()
        self.recent.setIconSize(QSize(20, 20))
        for path in recent:
            if os.path.isfile(path):
                it = QListWidgetItem(icon("open"), os.path.basename(path))
                it.setToolTip(path)
                it.setData(Qt.UserRole, path)
                self.recent.addItem(it)
        if self.recent.count() == 0:
            it = QListWidgetItem("No recent projects yet")
            it.setFlags(Qt.NoItemFlags)
            self.recent.addItem(it)
        self.recent.itemActivated.connect(lambda it: it.data(Qt.UserRole) and self._done(("open", it.data(Qt.UserRole))))
        self.recent.itemClicked.connect(lambda it: it.data(Qt.UserRole) and self._done(("open", it.data(Qt.UserRole))))
        right.addWidget(self.recent, 1)
        tips = QLabel("<b>Tips</b><br>• Hover any button to see what it does.<br>• Press <b>F3</b> to search all "
                      "commands.<br>• Middle-drag or Alt+drag to orbit, wheel to zoom.<br>• The Help panel at the "
                      "bottom explains the current tool.")
        tips.setWordWrap(True)
        tips.setStyleSheet("background:#33363a; border:1px solid #1c1d20; border-radius:4px; padding:8px;")
        right.addWidget(tips)
        body.addLayout(right, 2)

        foot = QHBoxLayout()
        foot.setContentsMargins(16, 6, 16, 0)
        self.show_chk = QCheckBox("Show this screen when Prism98 starts")
        self.show_chk.setChecked(show_on_start)
        foot.addWidget(self.show_chk)
        foot.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(lambda: self._done(("close", None)))
        foot.addWidget(close)
        lay.addLayout(foot)

    def _done(self, choice):
        self.choice = choice
        self.accept()
