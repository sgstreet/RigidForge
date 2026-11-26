"""Edit > Duplicate and the joint's Parent origin choice (M2 task 22)."""

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QComboBox, QWidget
from pytestqt.qtbot import QtBot

from rigidforge.core.duplicate import RenameRule
from rigidforge.core.kinematics import link_world_transforms
from rigidforge.testing.models import two_mount_leg
from rigidforge.ui.actions import EditActions
from rigidforge.ui.document import ProjectDocument
from rigidforge.ui.duplicate_dialog import (
    DuplicateDialog,
    DuplicateRequest,
    suggested_rule,
)
from rigidforge.ui.property_panel import NO_PARENT_ORIGIN, PropertyPanel
from rigidforge.ui.selection import SelectionModel

pytestmark = pytest.mark.gui


def _setup(qtbot: QtBot) -> tuple[ProjectDocument, SelectionModel, EditActions]:
    doc = ProjectDocument()
    doc.set_model(two_mount_leg())
    selection = SelectionModel()
    host = QWidget()
    qtbot.addWidget(host)
    actions = EditActions(doc, selection, lambda _m: None, host)
    return doc, selection, actions


def test_suggested_rule_replaces_the_shared_prefix() -> None:
    assert suggested_rule(["l1_coxa", "l1_femur"]) == RenameRule("l1_", "l1_copy_")
    assert suggested_rule(["coxa"]) == RenameRule(suffix="_copy")


def test_dialog_previews_names_and_blocks_clashes(qtbot: QtBot) -> None:
    model = two_mount_leg()
    coxa = model.links[1]
    dialog = DuplicateDialog(model, [coxa.id])
    qtbot.addWidget(dialog)
    assert dialog.request().links == (coxa.id,)  # only the selection, not the femur below
    assert dialog.ok.isEnabled()
    dialog.replace_edit.setText("r1_")
    top = dialog.preview.topLevelItem(0)
    assert top is not None and top.text(0) == "Links (1)"
    child = top.child(0)
    assert child is not None and (child.text(0), child.text(1)) == ("l1_coxa", "r1_coxa")
    dialog.replace_edit.setText("l1_")  # unchanged names: taken
    assert not dialog.ok.isEnabled() and "already used" in dialog.problems.text()


def test_duplicate_action_copies_and_selects_in_one_undo_step(qtbot: QtBot) -> None:
    doc, selection, actions = _setup(qtbot)
    _body, coxa, femur = doc.model.links
    assert not actions.duplicate.isEnabled()
    selection.set({coxa.id})
    assert actions.duplicate.isEnabled() and actions.duplicate.shortcut().toString() == "Ctrl+D"
    actions.choose_duplicate = lambda model, links: DuplicateRequest(
        (coxa.id, femur.id), RenameRule("l1_", "r1_")
    )
    copies = actions.do_duplicate()
    assert [doc.display_name(c) for c in copies] == ["r1_coxa", "r1_femur"]
    assert selection.ids == frozenset(copies)
    assert len(doc.model.links) == 5
    doc.undo_stack.undo()
    assert [lk.name for lk in doc.model.links] == ["body", "l1_coxa", "l1_femur"]


def test_parent_origin_choice_moves_the_copy(qtbot: QtBot) -> None:
    doc, selection, actions = _setup(qtbot)
    body, coxa, _femur = doc.model.links
    selection.set({coxa.id})
    actions.choose_duplicate = lambda model, links: DuplicateRequest(
        (coxa.id,), RenameRule("l1_", "r1_")
    )
    (copy,) = actions.do_duplicate()
    hip = next(j for j in doc.model.joints if j.child == copy)
    panel = PropertyPanel(doc, selection, "Select something")
    qtbot.addWidget(panel)
    selection.set({hip.id})
    combo = panel.fields["parent_origin"]
    assert isinstance(combo, QComboBox) and combo.currentText() == "mount1"
    assert [combo.itemText(i) for i in range(combo.count())] == [
        NO_PARENT_ORIGIN,
        "mount1",
        "mount2",
    ]
    combo.setCurrentIndex(combo.findData(str(body.joint_origins[1].id)))
    assert link_world_transforms(doc.model)[copy][0, 3] == pytest.approx(-0.05)
    combo = panel.fields["parent_origin"]
    assert isinstance(combo, QComboBox) and combo.currentText() == "mount2"
    combo.setCurrentIndex(0)  # none: keeps where it is
    joint = doc.joint(hip.id)
    assert joint is not None and joint.parent_origin is None
    assert link_world_transforms(doc.model)[copy][0, 3] == pytest.approx(-0.05)


def test_selecting_the_body_copies_only_the_body(qtbot: QtBot) -> None:
    """User report: selecting one link duplicated every link below it."""
    model = two_mount_leg()
    body = model.links[0]
    dialog = DuplicateDialog(model, [body.id])
    qtbot.addWidget(dialog)
    assert dialog.request().links == (body.id,)
    assert not dialog.below.isChecked()


def test_the_links_below_come_only_when_asked(qtbot: QtBot) -> None:
    model = two_mount_leg()
    _body, coxa, femur = model.links
    dialog = DuplicateDialog(model, [coxa.id])
    qtbot.addWidget(dialog)
    dialog.below.setChecked(True)
    assert dialog.request().links == (coxa.id, femur.id)
    top = dialog.preview.topLevelItem(0)
    assert top is not None and top.text(0) == "Links (2)"
    dialog.below.setChecked(False)
    assert dialog.request().links == (coxa.id,)
