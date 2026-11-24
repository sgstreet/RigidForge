"""Joint creation by mating two picked faces (M2 task 9), headless."""

import math
import uuid
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("PySide6")

from pytestqt.qtbot import QtBot

from rigidforge.core.kinematics import link_world_transforms
from rigidforge.core.model import JointType
from rigidforge.core.transforms import matrix_from_pose
from rigidforge.importers.faces import SurfaceKind
from rigidforge.ui.joint_dialog import JointDialog, JointSpec, limits_for
from rigidforge.ui.main_window import MainWindow, MatePick
from rigidforge.viewport.widget import Pick

pytestmark = pytest.mark.gui

HEXAPOD = Path(__file__).parent.parent / "data" / "hexapod-leg"


def test_limits_units() -> None:
    revolute = limits_for(JointType.REVOLUTE, -90, 45, 0.5, 2.0)
    assert revolute is not None
    assert (revolute.lower, revolute.upper) == pytest.approx((-math.pi / 2, math.pi / 4))
    assert (revolute.effort, revolute.velocity) == (0.5, 2.0)
    prismatic = limits_for(JointType.PRISMATIC, 0, 10, 5, 0.1)
    assert prismatic is not None and prismatic.upper == pytest.approx(0.01)
    assert limits_for(JointType.FIXED, 0, 1, 1, 1) is None
    assert limits_for(JointType.CONTINUOUS, 0, 1, 1, 1) is None


def test_dialog_spec_and_preview_signal(qtbot: QtBot) -> None:
    a, b = uuid.uuid4(), uuid.uuid4()
    dialog = JointDialog(
        (a, "servo"), (b, "horn"), "plane", "cylinder r=0.002", "face to face", "horn_joint"
    )
    qtbot.addWidget(dialog)
    spec = dialog.spec()
    assert (spec.parent, spec.child, spec.type, spec.name) == (
        a,
        b,
        JointType.REVOLUTE,
        "horn_joint",
    )
    assert (spec.flip, spec.angle, spec.offset, spec.reverse) == (False, 0.0, 0.0, False)
    with qtbot.waitSignal(dialog.preview_changed):
        dialog.angle_spin.setValue(90.0)
    with qtbot.waitSignal(dialog.preview_changed):
        dialog.offset_spin.setValue(1.5)
    with qtbot.waitSignal(dialog.preview_changed):
        dialog.flip_box.setChecked(True)
    spec = dialog.spec()
    assert spec.angle == pytest.approx(math.pi / 2) and spec.offset == pytest.approx(0.0015)
    assert spec.flip
    dialog.type_box.setCurrentIndex(dialog.type_box.findData(JointType.FIXED))
    assert not dialog.lower_spin.isEnabled() and dialog.spec().limits is None
    dialog.name_edit.setText(" ")
    assert not dialog.ok_button.isEnabled()
    dialog.name_edit.setText("horn_joint")
    dialog.type_box.setCurrentIndex(dialog.type_box.findData(JointType.REVOLUTE))
    dialog.axis_box.setCurrentIndex(dialog.axis_box.findData("custom"))
    assert dialog.custom_row.isEnabled()
    for spin in dialog.custom_axis:
        spin.setValue(0.0)
    assert not dialog.ok_button.isEnabled()  # a zero custom axis is refused
    dialog.custom_axis[1].setValue(1.0)
    spec = dialog.spec()
    assert spec.axis_choice == "custom" and spec.custom_axis == (0.0, 1.0, 0.0)


def _window_with_links(qtbot: QtBot) -> MainWindow:
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    window.import_step(HEXAPOD / "xl330-Body.step")
    window.import_step(HEXAPOD / "coxa-frame.step")
    qtbot.waitUntil(lambda: len(window.document.model.parts) == 17, timeout=60_000)
    doc = window.document
    for stem in ("xl330", "coxa"):
        window.selection.set({p.id for p in doc.model.parts if stem in p.source.asset})
        window.edit_actions.do_make_link()
    return window


def _top_face_pick(window: MainWindow, stem: str) -> Pick:
    """A click on the highest upward flat face of the part from ``stem``."""
    doc = window.document
    part = max(
        (p for p in doc.model.parts if stem in p.source.asset),
        key=lambda p: len(doc.faces_world(p.id)),
    )
    faces = doc.faces_world(part.id)
    top = max(
        (
            f
            for f in faces
            if f.kind == SurfaceKind.PLANE and f.direction is not None and f.direction[2] > 0.999
        ),
        key=lambda f: (f.centroid[2], f.area),
    )
    return Pick(part.id, top.index, top.centroid)


def test_click_flow_picks_parent_then_child(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    window = _window_with_links(qtbot)
    assert window.add_joint_action.isEnabled()
    calls: list[tuple[MatePick, MatePick]] = []
    monkeypatch.setattr(window, "add_joint_by_mate", lambda p, c, spec=None: calls.append((p, c)))
    servo_pick, coxa_pick = _top_face_pick(window, "xl330"), _top_face_pick(window, "coxa")
    window.start_joint()
    assert window.joint_mode and "parent" in window.statusBar().currentMessage()
    window._on_viewport_clicked(servo_pick, False)
    assert "child" in window.statusBar().currentMessage()
    window._on_viewport_clicked(_top_face_pick(window, "xl330"), False)  # same link: refused
    assert "different link" in window.log_view.toPlainText() and window.joint_mode
    window._on_viewport_clicked(coxa_pick, False)
    assert not window.joint_mode and len(calls) == 1
    parent, child = calls[0]
    assert parent.part == servo_pick.part_id and child.part == coxa_pick.part_id
    window.start_joint()
    window.cancel_joint()
    assert not window.joint_mode and not window.cancel_joint_action.isEnabled()


def test_mate_moves_the_child_and_deleting_the_joint_returns_it(qtbot: QtBot) -> None:
    window = _window_with_links(qtbot)
    doc = window.document
    servo_link, coxa_link = (lk.id for lk in doc.model.links)
    parent = window.mate_pick(_top_face_pick(window, "xl330"))
    child = window.mate_pick(_top_face_pick(window, "coxa"))
    assert parent is not None and child is not None
    assert parent.part is not None and child.part is not None
    imported = {d.part_id: d.transform.copy() for d in doc.part_displays()}
    placements = {p.id: p.placement for p in doc.model.parts}
    spec = JointSpec(
        servo_link,
        coxa_link,
        JointType.REVOLUTE,
        "yaw",
        limits_for(JointType.REVOLUTE, -90, 90, 0.5, 5.0),
        offset=0.001,
    )
    joint_id = window.add_joint_by_mate(parent, child, spec)
    assert joint_id is not None and window.selection.ids == {joint_id}
    joint = doc.joint(joint_id)
    assert joint is not None and joint.axis == (0.0, 0.0, 1.0)
    assert joint.snap_hint is not None and joint.snap_hint.part == parent.part
    assert joint.child_snap_hint is not None and joint.child_snap_hint.part == child.part
    assert {p.id: p.placement for p in doc.model.parts} == placements  # nothing rewritten
    # the child feature now faces the parent feature, 1 mm above it
    moved = doc.faces_world(child.part)[child.target.face_index]
    parent_feature = parent.target.mate_feature()
    assert moved.direction is not None
    assert np.allclose(moved.direction, -np.asarray(parent_feature.axis), atol=1e-9)
    gap = np.dot(np.subtract(moved.centroid, parent_feature.origin), parent_feature.axis)
    assert gap == pytest.approx(0.001, abs=1e-9)
    world = link_world_transforms(doc.model)
    joint_world = world[servo_link] @ matrix_from_pose(joint.origin)
    assert np.allclose(joint_world[:3, 3], parent_feature.origin)
    assert np.allclose(joint_world[:3, 2], parent_feature.axis)
    servo_parts = {p.id for p in doc.parts_of_link(servo_link)}
    now = {d.part_id: d.transform for d in doc.part_displays()}
    assert all(np.allclose(imported[k], now[k]) for k in servo_parts)  # the parent stays
    assert set(window.viewport.joints) == {joint_id}
    window.selection.set({joint_id})
    window.edit_actions.do_remove()  # back to where it was imported, by construction
    back = {d.part_id: d.transform for d in doc.part_displays()}
    assert doc.model.joints == [] and all(np.allclose(imported[k], back[k]) for k in imported)
    window.edit_actions.undo.trigger()
    assert len(doc.model.joints) == 1
    again = {d.part_id: d.transform for d in doc.part_displays()}
    assert all(np.allclose(now[k], again[k]) for k in now)


def test_axis_choice_is_stored_in_the_joint_frame(qtbot: QtBot) -> None:
    window = _window_with_links(qtbot)
    doc = window.document
    servo_link, coxa_link = (lk.id for lk in doc.model.links)
    parent = window.mate_pick(_top_face_pick(window, "xl330"))
    child = window.mate_pick(_top_face_pick(window, "coxa"))
    assert parent is not None and child is not None
    spec = JointSpec(
        servo_link, coxa_link, JointType.CONTINUOUS, "hinge", None, reverse=True, axis_choice="x"
    )
    joint_id = window.add_joint_by_mate(parent, child, spec)
    joint = doc.joint(joint_id)  # type: ignore[arg-type]
    assert joint is not None and joint.axis == pytest.approx((-1.0, 0.0, 0.0))


def test_mate_is_refused_when_it_cannot_work(qtbot: QtBot) -> None:
    window = _window_with_links(qtbot)
    doc = window.document
    servo_link, coxa_link = (lk.id for lk in doc.model.links)
    parent = window.mate_pick(_top_face_pick(window, "xl330"))
    child = window.mate_pick(_top_face_pick(window, "coxa"))
    assert parent is not None and child is not None and child.part is not None
    spec = JointSpec(servo_link, coxa_link, JointType.FIXED, "mount", None)
    assert window.add_joint_by_mate(parent, child, spec) is not None
    assert window.add_joint_by_mate(parent, child, spec) is None
    assert "already has a parent joint" in window.log_view.toPlainText()
    window.selection.set({child.part})
    window.edit_actions.do_unassign()
    assert window.mate_pick(_top_face_pick(window, "coxa")) is None
    assert "not in a link" in window.log_view.toPlainText()
