"""The undo stack: whole-model snapshots, no Qt (M2 task 6, headless since task 27).

Every model change goes through ``Document.execute(text, edit)``: the edit runs on a deep
copy of the model and the stack stores the model before and after (a ``Step``). Undo and
redo put the stored copies back, so undo restores the model exactly (equality, not an
inverse computation that could drift). ``snapshot`` makes the copies: about 40 ms for a
5000-part model (M4 task 5), three times faster than pydantic's deep copy.

Consecutive steps with the same ``merge_key`` (for example typing into one property field)
merge into one, except onto the saved (clean) state, so undo can always return to it.
The rules follow ``QUndoStack``, which this replaced: pushing after an undo drops the steps
that could be redone, and a clean state among them can then never be reached again.
"""

from collections.abc import Callable
from dataclasses import dataclass

from pydantic import ValidationError

from rigidforge.app.action_log import action
from rigidforge.app.events import Event
from rigidforge.core.model import RobotModel


def snapshot(model: RobotModel) -> RobotModel:
    """An independent copy of ``model``.

    Validating its dump is three times faster than ``model_copy(deep=True)`` on a large model
    (M4 task 5, 5000 parts: 38 ms against 118 ms) and shares nothing with it. The model has
    no cross-field validators and validates every assignment, so its dump always validates;
    the deep copy stays as a fallback all the same.
    """
    try:
        return RobotModel.model_validate(model.model_dump(round_trip=True))
    except ValidationError:
        return model.model_copy(deep=True)


@dataclass
class Step:
    text: str
    before: RobotModel
    after: RobotModel
    merge_key: str | None = None


class UndoStack:
    """Steps of the model's history. ``apply`` puts a model in place (a copy each time)."""

    def __init__(self, apply: Callable[[RobotModel], None]) -> None:
        self._apply = apply
        self._steps: list[Step] = []
        self._index = 0
        """Steps ``[:index]`` are done; the rest can be redone."""
        self._clean: int | None = 0
        """The index of the saved state, or ``None`` once it cannot be reached."""
        self.on_changed = Event[()]()
        """The index, texts or clean state may have changed (for undo and redo buttons)."""
        self.on_clean_changed = Event[bool]()

    # -- state -----------------------------------------------------------------------------

    def count(self) -> int:
        return len(self._steps)

    def index(self) -> int:
        return self._index

    def step(self, index: int) -> Step:
        return self._steps[index]

    def steps(self) -> list[Step]:
        return list(self._steps)

    def can_undo(self) -> bool:
        return self._index > 0

    def can_redo(self) -> bool:
        return self._index < len(self._steps)

    def undo_text(self) -> str:
        return self._steps[self._index - 1].text if self.can_undo() else ""

    def redo_text(self) -> str:
        return self._steps[self._index].text if self.can_redo() else ""

    def is_clean(self) -> bool:
        return self._clean == self._index

    # -- changes ---------------------------------------------------------------------------

    def push(self, step: Step) -> None:
        """Do ``step`` (apply its ``after``) and record it, merging with the last step if
        both have the same ``merge_key`` and the last one is not the saved state."""
        was_clean = self.is_clean()
        del self._steps[self._index :]
        if self._clean is not None and self._clean > self._index:
            self._clean = None
        self._apply(snapshot(step.after))
        top = self._steps[-1] if self._steps else None
        if (
            top is not None
            and step.merge_key is not None
            and top.merge_key == step.merge_key
            and self._index != self._clean
        ):
            top.after = step.after
        else:
            self._steps.append(step)
            self._index = len(self._steps)
        self._changed(was_clean)

    def undo(self) -> None:
        if not self.can_undo():
            return
        was_clean = self.is_clean()
        self._index -= 1
        step = self._steps[self._index]
        action(f"undo: {step.text}")
        self._apply(snapshot(step.before))
        self._changed(was_clean)

    def redo(self) -> None:
        if not self.can_redo():
            return
        was_clean = self.is_clean()
        step = self._steps[self._index]
        self._index += 1
        action(f"redo: {step.text}")
        self._apply(snapshot(step.after))
        self._changed(was_clean)

    def set_clean(self) -> None:
        was_clean = self.is_clean()
        self._clean = self._index
        self._changed(was_clean)

    def clear(self) -> None:
        """Forget every step; the current state counts as saved."""
        was_clean = self.is_clean()
        self._steps.clear()
        self._index = 0
        self._clean = 0
        self._changed(was_clean)

    def _changed(self, was_clean: bool) -> None:
        self.on_changed.emit()
        if self.is_clean() != was_clean:
            self.on_clean_changed.emit(self.is_clean())
