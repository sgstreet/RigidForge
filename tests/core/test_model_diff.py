"""Change summaries for the action log."""

import math

import numpy as np

from rigidforge.core import edits
from rigidforge.core.model import JointType, RobotModel
from rigidforge.core.model_diff import describe_changes, format_pose
from rigidforge.core.transforms import pose_from_matrix


def test_format_pose_in_mm_and_degrees() -> None:
    m = np.eye(4)
    m[:3, 3] = (0.001, 0.0, -0.0025)
    m[:3, :3] = [[1, 0, 0], [0, 0, -1], [0, 1, 0]]  # +90 deg about x
    assert format_pose(pose_from_matrix(m)) == (
        "xyz (mm) 1.000, 0.000, -2.500; rpy (deg) 90.000, 0.000, 0.000"
    )


def test_describe_each_kind_of_change() -> None:
    model = RobotModel(name="m")
    a = edits.add_link(model, "servo")
    b = edits.add_link(model, "horn")
    before = model.model_copy(deep=True)
    shaft = edits.add_joint_origin(model, a.id, np.eye(4), "shaft")
    lines = describe_changes(before, model)
    assert lines == [
        "joint origin added: shaft on servo (no snap); frame in link "
        "xyz (mm) 0.000, 0.000, 0.000; rpy (deg) 0.000, 0.000, 0.000"
    ]
    before = model.model_copy(deep=True)
    turn = np.eye(4)
    turn[:3, :3] = [[1, 0, 0], [0, 0, -1], [0, 1, 0]]
    edits.edit_joint_origin(model, shaft.id, adjust=pose_from_matrix(turn))
    lines = describe_changes(before, model)
    assert lines[0].startswith("joint origin shaft adjust: xyz (mm) 0.000")
    assert lines[-1].endswith("rpy (deg) 90.000, 0.000, 0.000")
    before = model.model_copy(deep=True)
    edits.add_joint_frames(
        model, a.id, b.id, JointType.FIXED, np.eye(4), np.eye(4), parent_origin=shaft.id
    )
    lines = describe_changes(before, model)
    assert lines[0].startswith("joint added: ") and "servo -> horn" in lines[0]
    assert "parent origin shaft, child origin none" in lines[0]
    assert lines[1].startswith("  origin (in parent) xyz (mm)")
    before = model.model_copy(deep=True)
    edits.set_fields(model, b.id, name="arm")
    assert describe_changes(before, model) == ["link arm name: horn -> arm"]
    assert describe_changes(model, model) == []
    assert math.isfinite(0.0)
