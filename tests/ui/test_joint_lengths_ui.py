"""View > Show Joint Lengths (issue 17), headless: what the view is given to draw, following
edits, the pose and hiding, and kept in the workspace. The drawing itself is the user's GUI
check."""

import math

import pytest

pytest.importorskip("PySide6")

from pytestqt.qtbot import QtBot

from rigidforge.core.geometry import Pose
from rigidforge.core.model import Joint, JointLimits, JointType, Link, RobotModel
from rigidforge.ui.main_window import MainWindow

pytestmark = pytest.mark.gui


def test_joint_lengths_are_drawn_when_asked(qtbot: QtBot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    links = [Link(name=n) for n in ("body", "coxa", "femur")]
    limits = JointLimits(lower=-1.0, upper=1.0, effort=1.0, velocity=1.0)
    hip = Joint(
        name="hip",
        type=JointType.REVOLUTE,
        parent=links[0].id,
        child=links[1].id,
        origin=Pose(xyz=(0.1, 0.0, 0.0)),
        limits=limits,
    )
    knee = Joint(
        name="knee",
        type=JointType.REVOLUTE,
        parent=links[1].id,
        child=links[2].id,
        origin=Pose(xyz=(0.04, 0.03, 0.0)),
        limits=limits,
    )
    doc = window.document
    doc.replace_model("leg", RobotModel(name="leg", links=links, joints=[hip, knee]))
    assert window.lengths_action.shortcut().toString() == "L"
    assert not window.lengths_action.isChecked() and window.viewport.length_labels == []
    window.lengths_action.trigger()
    assert window.viewport.length_labels == ["50.0 mm"]
    assert len(window.viewport.length_actors) == 2  # the line and its label
    doc.set_joint_position(hip.id, math.pi / 3)  # follows the pose; the length stays
    assert window.viewport.length_labels == ["50.0 mm"]
    window.view_state.hide({knee.id})
    assert window.viewport.length_labels == []
    window.view_state.show_all()
    assert window.capture_workspace().show_joint_lengths
    window.lengths_action.trigger()
    assert window.viewport.length_labels == [] and window.viewport.length_actors == []
    workspace = window.capture_workspace()
    assert not workspace.show_joint_lengths
    window.apply_workspace(workspace.model_copy(update={"show_joint_lengths": True}))
    assert window.lengths_action.isChecked() and window.viewport.length_labels == ["50.0 mm"]
