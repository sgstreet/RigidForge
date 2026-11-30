"""The headless document, undo stack, selection and visibility (M2 task 27): no Qt."""

from pathlib import Path

import pytest

from rigidforge.app.document import Document, ItemKind
from rigidforge.app.selection import Selection
from rigidforge.app.undo import Step, UndoStack
from rigidforge.app.visibility import Visibility
from rigidforge.core import edits
from rigidforge.core.model import RobotModel
from rigidforge.core.store import FolderStore
from rigidforge.testing.models import two_mount_leg


def _named(name: str) -> RobotModel:
    return RobotModel(name=name)


class Recorder:
    def __init__(self, stack: UndoStack) -> None:
        self.applied: list[str] = []
        self.clean: list[bool] = []
        self.changes = 0
        stack.on_clean_changed.connect(self.clean.append)
        stack.on_changed.connect(self._changed)

    def apply(self, model: RobotModel) -> None:
        self.applied.append(model.name)

    def _changed(self) -> None:
        self.changes += 1


def _stack() -> tuple[UndoStack, Recorder]:
    holder: list[Recorder] = []
    stack = UndoStack(lambda m: holder[0].apply(m))
    holder.append(Recorder(stack))
    return stack, holder[0]


def test_undo_redo_and_the_clean_state() -> None:
    stack, rec = _stack()
    assert stack.is_clean() and not stack.can_undo() and stack.undo_text() == ""
    stack.push(Step("a", _named("0"), _named("1")))
    stack.push(Step("b", _named("1"), _named("2")))
    assert rec.applied == ["1", "2"] and rec.clean == [False]
    assert stack.undo_text() == "b" and stack.count() == 2
    stack.set_clean()
    stack.undo()
    assert rec.applied[-1] == "1" and stack.redo_text() == "b" and not stack.is_clean()
    stack.redo()
    assert rec.applied[-1] == "2" and stack.is_clean()
    assert rec.clean == [False, True, False, True]
    stack.undo()
    stack.push(Step("c", _named("1"), _named("3")))  # drops "b", and with it the clean state
    assert stack.count() == 2 and stack.redo_text() == ""
    stack.undo()
    stack.redo()
    assert not stack.is_clean()
    stack.clear()
    assert stack.count() == 0 and stack.is_clean()


def test_steps_with_one_merge_key_merge_except_onto_the_saved_state() -> None:
    stack, _rec = _stack()
    stack.push(Step("type", _named("0"), _named("1"), "field"))
    stack.push(Step("type", _named("1"), _named("2"), "field"))
    assert stack.count() == 1 and stack.step(0).after.name == "2"
    stack.set_clean()
    stack.push(Step("type", _named("2"), _named("3"), "field"))
    assert stack.count() == 2  # undo can still return to the save
    stack.push(Step("other", _named("3"), _named("4")))
    stack.push(Step("type", _named("4"), _named("5"), "field"))
    assert stack.count() == 4


def test_document_edits_notify_and_undo_restores_the_model() -> None:
    doc = Document()
    doc.set_model(two_mount_leg())
    changes: list[None] = []
    doc.on_changed.connect(lambda: changes.append(None))
    before = doc.model.model_copy(deep=True)
    body = doc.model.links[0]
    doc.execute("rename", lambda m: edits.set_fields(m, body.id, name="torso"))
    assert doc.display_name(body.id) == "torso" and len(changes) == 1
    with pytest.raises(edits.EditError):
        doc.execute("bad", lambda m: edits.set_fields(m, body.id, name=m.links[1].name))
    assert doc.undo_stack.count() == 1  # a refused edit leaves no step
    doc.undo_stack.undo()
    assert doc.model == before and len(changes) == 2
    assert doc.kind_of(body.id) == ItemKind.LINK and doc.kind_of(doc.model.parts[0].id) == (
        ItemKind.PART
    )


def test_document_save_marks_clean(tmp_path: Path) -> None:
    doc = Document()
    doc.set_model(two_mount_leg())
    doc.execute("add", lambda m: edits.add_link(m))
    assert not doc.undo_stack.is_clean()
    # the test model's parts name a file nobody imported: saved, and reported
    assert doc.save_to(FolderStore(tmp_path / "leg.rforge")) == [
        "leg.step: no file to copy it from"
    ]
    assert doc.undo_stack.is_clean() and (tmp_path / "leg.rforge" / "project.json").is_file()
    poses: list[None] = []
    doc.on_pose_changed.connect(lambda: poses.append(None))
    joint = doc.model.joints[0]
    doc.set_joint_position(joint.id, 0.5)
    doc.set_joint_position(joint.id, 0.5)  # no change, no event
    assert len(poses) == 1


def test_selection_and_visibility_events() -> None:
    model = two_mount_leg()
    body, coxa, femur = model.links
    selection = Selection()
    seen: list[frozenset[object]] = []
    selection.on_changed.connect(seen.append)
    selection.set({body.id})
    selection.set({body.id})
    selection.toggle(coxa.id)
    selection.prune({coxa.id})
    assert seen == [frozenset({body.id}), frozenset({body.id, coxa.id}), frozenset({coxa.id})]
    view = Visibility()
    hidden: list[None] = []
    view.on_changed.connect(lambda: hidden.append(None))
    view.isolate(model, {femur.id})
    assert body.id in view.hidden and femur.id not in view.hidden
    assert view.visible_parts(model) == {p.id for p in model.parts if p.link == femur.id}
    view.show_all()
    assert len(hidden) == 2 and not view.hidden
