"""Undoable model commands on a ``QUndoStack`` (M2 task 6).

Every model change goes through ``ProjectDocument.execute(text, edit)``: the edit (a
function from ``rigidforge.core.edits`` or similar) runs on a deep copy of the model, and the
command stores the model before and after. ``undo``/``redo`` swap the stored copies in, so
undo restores the model exactly (equality, not an inverse computation that could drift).
Models are small (hundreds of items), so snapshots are cheap.

Consecutive commands with the same ``merge_key`` (for example typing into one property
field) merge into one undo step.
"""

from typing import TYPE_CHECKING

from PySide6.QtGui import QUndoCommand

from rigidforge.core.model import RobotModel
from rigidforge.ui.action_log import action

if TYPE_CHECKING:
    from rigidforge.ui.document import ProjectDocument

MERGE_ID = 1


class ModelCommand(QUndoCommand):
    def __init__(
        self,
        document: "ProjectDocument",
        text: str,
        before: RobotModel,
        after: RobotModel,
        merge_key: str | None = None,
    ) -> None:
        super().__init__(text)
        self.document = document
        self.before = before
        self.after = after
        self.merge_key = merge_key
        self._pushed = False

    def redo(self) -> None:
        if self._pushed:  # QUndoStack.push calls redo once; execute logged that edit
            action(f"redo: {self.text()}")
        self._pushed = True
        self.document.set_model(self.after.model_copy(deep=True))

    def undo(self) -> None:
        action(f"undo: {self.text()}")
        self.document.set_model(self.before.model_copy(deep=True))

    def id(self) -> int:
        return MERGE_ID if self.merge_key else -1

    def mergeWith(self, other: QUndoCommand) -> bool:
        if not isinstance(other, ModelCommand) or other.merge_key != self.merge_key:
            return False
        self.after = other.after
        return True
