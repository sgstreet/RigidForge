"""The selection, shared by every view of the project (tree, viewport, panels).

Holds model item UUIDs (links, joints, parts, joint origins, link groups). Views call
``set``/``toggle``/``clear``; every view listens to ``on_changed`` and must not echo the
change back (each guards against re-entry), so updates never loop.
"""

from collections.abc import Iterable
from uuid import UUID

from rigidforge.app.events import Event


class Selection:
    def __init__(self) -> None:
        self._ids: frozenset[UUID] = frozenset()
        self.on_changed = Event[frozenset[UUID]]()
        """The new selection. Emitted only when it actually changes."""

    @property
    def ids(self) -> frozenset[UUID]:
        return self._ids

    def set(self, ids: Iterable[UUID]) -> None:
        new = frozenset(ids)
        if new != self._ids:
            self._ids = new
            self.on_changed.emit(new)

    def toggle(self, item_id: UUID) -> None:
        self.set(self._ids ^ {item_id})

    def clear(self) -> None:
        self.set(())

    def prune(self, valid: Iterable[UUID]) -> None:
        """Drop ids that no longer exist (after an edit removed items)."""
        self.set(self._ids & frozenset(valid))
