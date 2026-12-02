"""Central registry of every user command.

Each command becomes one QAction that is shared by the menus, toolbars,
context menus, keyboard shortcuts and the command palette, so labels,
tooltips and enabled-states are always consistent.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction, QKeySequence

from .icons import icon as get_icon


class Command:
    def __init__(self, cid, label, callback, *, icon=None, shortcut=None, tip="", help="", category="",
                 checkable=False, checked=None, enabled=None, parent=None):
        self.id = cid
        action_text = label
        label = label.replace("&&", "&")
        self.label = label
        self.callback = callback
        self.icon_name = icon
        self.shortcuts = [shortcut] if isinstance(shortcut, str) else list(shortcut or [])
        self.tip = tip
        self.help = help or tip
        self.category = category
        self.checked_fn = checked
        self.enabled_fn = enabled
        self.action = QAction(action_text, parent)
        if icon:
            self.action.setIcon(get_icon(icon))
        if self.shortcuts:
            self.action.setShortcuts([QKeySequence(s) for s in self.shortcuts])
        self.action.setCheckable(checkable)
        sc = self.shortcut_text()
        self.action.setToolTip(f"<b>{label}</b>{'  <span style=\"color:#555\">(' + sc + ')</span>' if sc else ''}"
                               f"<br>{tip}" if tip else f"<b>{label}</b>" + (f" ({sc})" if sc else ""))
        self.action.setStatusTip(tip)
        self.action.triggered.connect(self._run)

    def shortcut_text(self):
        return ", ".join(QKeySequence(s).toString(QKeySequence.NativeText) for s in self.shortcuts)

    def _run(self, *_):
        self.callback()


class CommandRegistry(QObject):
    hovered = Signal(object)
    failed = Signal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self.parent_widget = parent
        self.commands: dict[str, Command] = {}

    def add(self, cid, label, callback, **kw) -> Command:
        cmd = Command(cid, label, self._wrap(callback), parent=self.parent_widget, **kw)
        self.commands[cid] = cmd
        cmd.action.hovered.connect(lambda c=cmd: self.hovered.emit(c))
        self.parent_widget.addAction(cmd.action)
        return cmd

    def _wrap(self, fn):
        def run():
            from ..app.operations import OpError
            try:
                fn()
            except OpError as e:
                self.failed.emit(str(e))
        return run

    def __getitem__(self, cid) -> Command:
        return self.commands[cid]

    def action(self, cid) -> QAction:
        return self.commands[cid].action

    def refresh(self):
        for c in self.commands.values():
            if c.enabled_fn is not None:
                try:
                    c.action.setEnabled(bool(c.enabled_fn()))
                except Exception:
                    pass
            if c.checked_fn is not None:
                try:
                    v = bool(c.checked_fn())
                    if c.action.isChecked() != v:
                        c.action.blockSignals(True)
                        c.action.setChecked(v)
                        c.action.blockSignals(False)
                except Exception:
                    pass
