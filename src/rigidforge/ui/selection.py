"""The selection for the Qt views: ``app.selection.Selection`` with a Qt ``changed`` signal.

Widgets connect to ``changed`` (so a connection goes when its widget is deleted); headless
code connects to ``on_changed``. Both fire on every change.
"""

from PySide6.QtCore import QObject, Signal

from rigidforge.app.selection import Selection


class _Signals(QObject):
    changed = Signal(object)


class SelectionModel(Selection):
    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__()
        self._signals = _Signals(parent)
        self.changed = self._signals.changed
        """The new selection, a ``frozenset[UUID]``. Emitted only when it actually changes."""
        self.on_changed.connect(self.changed.emit)
