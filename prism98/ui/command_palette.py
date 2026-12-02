"""Searchable command palette (F3 / Ctrl+Shift+P)."""
from __future__ import annotations

from PySide6.QtCore import Qt, QSize
from PySide6.QtWidgets import QDialog, QVBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QLabel


class CommandPalette(QDialog):
    def __init__(self, app):
        super().__init__(app, Qt.Popup | Qt.FramelessWindowHint)
        self.app = app
        self.setMinimumSize(560, 420)
        self.setStyleSheet("QDialog { background: #2b2e33; border: 2px solid #3fb8b0; border-radius: 6px; }")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        title = QLabel("Command Palette: type to search every tool and command")
        title.setProperty("heading", True)
        lay.addWidget(title)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("e.g. sphere, extrude, render, fog, save…")
        self.edit.textChanged.connect(self._filter)
        self.edit.installEventFilter(self)
        lay.addWidget(self.edit)
        self.list = QListWidget()
        self.list.setIconSize(QSize(22, 22))
        self.list.itemActivated.connect(self._run_item)
        self.list.currentItemChanged.connect(self._preview)
        lay.addWidget(self.list, 1)
        self.desc = QLabel()
        self.desc.setWordWrap(True)
        self.desc.setProperty("hint", True)
        self.desc.setMinimumHeight(34)
        lay.addWidget(self.desc)

    def open(self):
        self.app.cmds.refresh()
        self.edit.clear()
        self._filter("")
        g = self.app.geometry()
        self.move(g.x() + (g.width() - self.width()) // 2, g.y() + 90)
        self.show()
        self.edit.setFocus()

    def _score(self, cmd, words):
        hay = f"{cmd.label} {cmd.category} {cmd.tip} {cmd.id}".lower()
        if not all(w in hay for w in words):
            return None
        label = cmd.label.lower()
        s = 0
        if words and label.startswith(words[0]):
            s -= 10
        if words and words[0] in label:
            s -= 5
        return s

    def _filter(self, text):
        words = [w for w in text.lower().split() if w]
        self.list.clear()
        rows = []
        for cmd in self.app.cmds.commands.values():
            sc = self._score(cmd, words)
            if sc is not None:
                rows.append((sc, cmd.category, cmd.label, cmd))
        rows.sort(key=lambda r: (r[0], r[1], r[2]))
        for _, cat, label, cmd in rows:
            sc = cmd.shortcut_text()
            it = QListWidgetItem(cmd.action.icon(), f"{label}    ·  {cat}" + (f"    [{sc}]" if sc else ""))
            it.setData(Qt.UserRole, cmd.id)
            if not cmd.action.isEnabled():
                it.setForeground(Qt.gray)
            self.list.addItem(it)
        if self.list.count():
            self.list.setCurrentRow(0)

    def _preview(self, cur, prev):
        if cur is None:
            self.desc.setText("")
            return
        cmd = self.app.cmds[cur.data(Qt.UserRole)]
        extra = "" if cmd.action.isEnabled() else "  (not available right now)"
        self.desc.setText(cmd.tip + extra)

    def _run_item(self, it):
        cmd = self.app.cmds[it.data(Qt.UserRole)]
        if not cmd.action.isEnabled():
            self.desc.setText(cmd.tip + "  This command isn't available in the current situation.")
            return
        self.hide()
        cmd.action.trigger()

    def eventFilter(self, obj, e):
        if obj is self.edit and e.type() == e.Type.KeyPress:
            k = e.key()
            if k in (Qt.Key_Down, Qt.Key_Up, Qt.Key_PageDown, Qt.Key_PageUp):
                self.list.keyPressEvent(e)
                return True
            if k in (Qt.Key_Return, Qt.Key_Enter):
                it = self.list.currentItem()
                if it:
                    self._run_item(it)
                return True
            if k == Qt.Key_Escape:
                self.hide()
                return True
        return super().eventFilter(obj, e)
