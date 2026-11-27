"""The open project for the Qt GUI: ``app.document.Document`` with Qt signals.

All the behaviour is in ``rigidforge.app.document``. This adds ``changed`` and
``pose_changed`` as Qt signals, fired with the document's own ``on_changed`` and
``on_pose_changed``, so a widget's connection goes when the widget is deleted.
"""

from pathlib import Path

from PySide6.QtCore import QObject, Signal

from rigidforge.app.document import Document, ItemKind

__all__ = ["ItemKind", "ProjectDocument"]


class _Signals(QObject):
    changed = Signal()
    pose_changed = Signal()


class ProjectDocument(Document):
    def __init__(self, project_dir: Path | None = None, parent: QObject | None = None) -> None:
        super().__init__(project_dir)
        self._signals = _Signals(parent)
        self.changed = self._signals.changed
        self.pose_changed = self._signals.pose_changed
        """The joint preview positions changed (not a model edit; task 12)."""
        self.on_changed.connect(self.changed.emit)
        self.on_pose_changed.connect(self.pose_changed.emit)
