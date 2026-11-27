"""Hidden items for the Qt views: ``app.visibility.Visibility`` with a Qt ``changed`` signal."""

from PySide6.QtCore import QObject, Signal

from rigidforge.app.visibility import Visibility


class _Signals(QObject):
    changed = Signal()


class ViewState(Visibility):
    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__()
        self._signals = _Signals(parent)
        self.changed = self._signals.changed
        self.on_changed.connect(self.changed.emit)
