"""The selection, shared by the project tree, the viewport and (later) the property panel.

Holds model item UUIDs (links, joints, parts). Views call ``set``/``toggle``/``clear``; every
view listens to ``changed`` and must not echo the change back (each guards against
re-entry), so updates never loop.
"""

from collections.abc import Iterable
from uuid import UUID

from PySide6.QtCore import QObject, Signal


class SelectionModel(QObject):
    changed = Signal(object)
    """The new selection, a ``frozenset[UUID]``. Emitted only when it actually changes."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._ids: frozenset[UUID] = frozenset()

    @property
    def ids(self) -> frozenset[UUID]:
        return self._ids

    def set(self, ids: Iterable[UUID]) -> None:
        new = frozenset(ids)
        if new != self._ids:
            self._ids = new
            self.changed.emit(new)

    def toggle(self, item_id: UUID) -> None:
        self.set(self._ids ^ {item_id})

    def clear(self) -> None:
        self.set(())

    def prune(self, valid: Iterable[UUID]) -> None:
        """Drop ids that no longer exist (after an edit removed items)."""
        self.set(self._ids & frozenset(valid))
