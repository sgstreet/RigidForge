"""The Joints dock: previewing poses with sliders (M2 task 12), headless."""

import math
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("PySide6")

from pytestqt.qtbot import QtBot

from rigidforge.core import edits
from rigidforge.core.model import JointLimits, JointType, RobotModel
from rigidforge.ui.joint_sliders import STEPS, joint_range
from rigidforge.ui.main_window import MainWindow

pytestmark = pytest.mark.gui

HEXAPOD = Path(__file__).parent.parent / "data" / "hexapod-leg"


def _arm() -> RobotModel:
    model = RobotModel(name="arm")
    base, upper, lower, slide = (
        edits.add_link(model, n) for n in ("base", "upper", "lower", "slide")
    )
    limits = JointLimits(lower=-math.pi / 2, upper=math.pi / 2, effort=1.0, velocity=1.0)
    edits.add_joint(
        model, base.id, upper.id, JointType.REVOLUTE, None, (0, 0, 1), limits, "shoulder"
    )
    edits.add_joint(model, upper.id, lower.id, JointType.CONTINUOUS, None, (0, 1, 0), None, "elbow")
    travel = JointLimits(lower=0.0, upper=0.05, effort=1.0, velocity=1.0)
    edits.add_joint(
        model, lower.id, slide.id, JointType.PRISMATIC, None, (1, 0, 0), travel, "slide"
    )
    edits.add_joint(model, base.id, edits.add_link(model, "cap").id, JointType.FIXED, name="cap")
    return model


def _window(qtbot: QtBot) -> MainWindow:
    window = MainWindow()
    qtbot.addWidget(window)
    window.document.set_model(_arm())
    return window


def test_one_row_per_moving_joint_with_its_range(qtbot: QtBot) -> None:
    window = _window(qtbot)
    sliders = window.joint_sliders
    names = [j.name for j in sliders.joints()]
    assert names == ["shoulder", "elbow", "slide"]  # the fixed joint has none
    shoulder, elbow, slide = sliders.joints()
    assert joint_range(shoulder) == pytest.approx((-math.pi / 2, math.pi / 2))
    assert joint_range(elbow) == pytest.approx((-math.pi, math.pi))
    assert sliders.spins[slide.id].suffix() == " mm"
    assert sliders.spins[slide.id].maximum() == pytest.approx(50.0)
    assert sliders.spins[shoulder.id].maximum() == pytest.approx(90.0)


def test_a_slider_poses_the_view_without_editing_the_model(qtbot: QtBot) -> None:
    window = _window(qtbot)
    doc = window.document
    shoulder = doc.model.joints[0]
    count = doc.undo_stack.count()
    before = doc.world()[shoulder.child].copy()
    window.joint_sliders.sliders[shoulder.id].setValue(STEPS)  # the upper limit
    assert doc.joint_positions[shoulder.id] == pytest.approx(math.pi / 2)
    turned = doc.world()[shoulder.child]
    assert not np.allclose(turned, before)
    assert turned[:3, 0] == pytest.approx(before[:3, 1])  # x turned onto y about z
    assert doc.undo_stack.count() == count and doc.undo_stack.is_clean()
    # the spin box follows, in degrees; typing moves the slider
    assert window.joint_sliders.spins[shoulder.id].value() == pytest.approx(90.0)
    window.joint_sliders.spins[shoulder.id].setValue(0.0)
    assert window.joint_sliders.sliders[shoulder.id].value() == STEPS // 2
    # zero all, and the joint gizmos follow the pose
    window.joint_sliders.sliders[shoulder.id].setValue(0)
    moved = {d.joint_id: d.frame.copy() for d in doc.joint_displays()}
    assert window.joint_sliders.zero_button is not None
    window.joint_sliders.zero_button.click()
    assert doc.joint_positions == {}
    elbow = doc.model.joints[1]
    assert not np.allclose(
        moved[elbow.id], {d.joint_id: d.frame for d in doc.joint_displays()}[elbow.id]
    )


def test_positions_round_trip_through_the_workspace(qtbot: QtBot) -> None:
    window = _window(qtbot)
    elbow = window.document.model.joints[1]
    window.document.set_joint_position(elbow.id, 0.5)
    saved = window.capture_workspace()
    assert saved.joint_sliders == {elbow.id: 0.5}
    window.document.set_joint_positions({})
    window.apply_workspace(saved)
    assert window.document.joint_positions == {elbow.id: 0.5}
    assert window.joint_sliders.spins[elbow.id].value() == pytest.approx(
        math.degrees(0.5), abs=0.05
    )


def test_picking_follows_the_pose(qtbot: QtBot) -> None:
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
    servo, coxa = (lk.id for lk in doc.model.links)
    joint = doc.execute(
        "Add joint",
        lambda m: edits.add_joint(m, servo, coxa, JointType.REVOLUTE, None, (0, 0, 1), None, "j"),
    )
    frame = next(p for p in doc.model.parts if "coxa" in p.source.asset)
    face = doc.faces_world(frame.id)[0].centroid
    doc.set_joint_position(joint.id, math.pi / 2)
    turned = doc.faces_world(frame.id)[0].centroid
    assert not np.allclose(face, turned)
    # the drawn actor moved with it
    display = next(d for d in doc.part_displays() if d.part_id == frame.id)
    actor = np.asarray(window.viewport.parts[frame.id].actor.user_matrix)
    assert np.allclose(actor, display.transform)
    doc.set_joint_positions({})
    assert not np.allclose(np.asarray(window.viewport.parts[frame.id].actor.user_matrix), actor)
