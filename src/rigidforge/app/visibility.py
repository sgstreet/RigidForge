"""View-only state shared by every view of the project: which items are hidden.

Links, parts and joints can be hidden (a hidden joint's triad and axis line are not drawn).

Hiding is not a model edit: it is not undoable and it lives in ``workspace.json`` (user-local),
not in ``project.json``. Hidden ids may be links or parts. A part is shown only if neither it
nor its link is hidden. Hidden parts cannot be picked, so hiding a link that covers another
is how to reach the one behind it.
"""

from collections.abc import Iterable
from uuid import UUID

from rigidforge.app.events import Event
from rigidforge.app.model_index import ModelIndex
from rigidforge.core.model import RobotModel


class Visibility:
    def __init__(self) -> None:
        self._hidden: frozenset[UUID] = frozenset()
        self._index = ModelIndex()
        self.on_changed = Event[()]()

    @property
    def hidden(self) -> frozenset[UUID]:
        return self._hidden

    def set_hidden(self, ids: Iterable[UUID]) -> None:
        new = frozenset(ids)
        if new != self._hidden:
            self._hidden = new
            self.on_changed.emit()

    def hide(self, ids: Iterable[UUID]) -> None:
        self.set_hidden(self._hidden | frozenset(ids))

    def show(self, ids: Iterable[UUID]) -> None:
        self.set_hidden(self._hidden - frozenset(ids))

    def show_all(self) -> None:
        self.set_hidden(())

    def isolate(self, model: RobotModel, keep: Iterable[UUID]) -> None:
        """Hide every link and part except ``keep`` (links keep their parts visible).

        Hidden joints stay hidden unless they are in ``keep``."""
        keep_ids = frozenset(keep)
        keep_links = {lk.id for lk in model.links if lk.id in keep_ids}
        keep_links |= {p.link for p in model.parts if p.id in keep_ids and p.link is not None}
        hidden = {lk.id for lk in model.links if lk.id not in keep_links}
        for part in model.parts:
            in_kept_link = part.link in keep_ids
            if part.id not in keep_ids and not in_kept_link:
                hidden.add(part.id)
        # Joints keep their own visibility (isolating a joint shows it).
        hidden |= {j.id for j in model.joints if j.id in self._hidden and j.id not in keep_ids}
        self.set_hidden(hidden)

    def is_shown(self, model: RobotModel, part_id: UUID) -> bool:
        part = self._index.part(model, part_id)
        if part is None or part_id in self._hidden:
            return False
        return part.link is None or part.link not in self._hidden

    def visible_parts(self, model: RobotModel) -> set[UUID]:
        hidden = self._hidden
        return {
            p.id
            for p in model.parts
            if p.id not in hidden and (p.link is None or p.link not in hidden)
        }

    def prune(self, valid: Iterable[UUID]) -> None:
        self.set_hidden(self._hidden & frozenset(valid))
