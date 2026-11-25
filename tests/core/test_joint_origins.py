"""Joint origins and joints linked to them (M2 task 10)."""

import math

import numpy as np
import pytest

from rigidforge.core import edits
from rigidforge.core.edits import EditError
from rigidforge.core.geometry import Pose
from rigidforge.core.joint_origins import find_joint_origin, joint_origin_frame
from rigidforge.core.kinematics import link_world_transforms
from rigidforge.core.model import JointOrigin, JointType, Link, RobotModel
from rigidforge.core.transforms import matrix_from_pose, pose_from_matrix
from rigidforge.core.validation import IssueCode, validate


def _frame(xyz: tuple[float, float, float], angle: float = 0.0, axis: int = 2) -> np.ndarray:
    c, s = math.cos(angle), math.sin(angle)
    m = np.eye(4)
    i, j = [k for k in range(3) if k != axis]
    m[i, i], m[i, j], m[j, i], m[j, j] = c, -s, s, c
    m[:3, 3] = xyz
    return m


def _two_links() -> tuple[RobotModel, Link, Link]:
    model = RobotModel(name="m")
    a = edits.add_link(model, "servo")
    b = edits.add_link(model, "horn")
    edits.set_fields(model, b.id, placement=pose_from_matrix(_frame((0.2, 0.1, 0.0), 0.4)))
    return model, a, b


def _adjust(xyz: tuple[float, float, float], angle: float = 0.0, axis: int = 2) -> Pose:
    return pose_from_matrix(_frame(xyz, angle, axis))


def test_frame_is_snapped_then_adjusted_in_the_snapped_frame() -> None:
    snapped = _frame((0.01, 0.02, 0.03), 0.3, axis=0)
    origin = JointOrigin(name="o", snapped=pose_from_matrix(snapped))
    assert np.allclose(joint_origin_frame(origin), snapped)
    moved = origin.model_copy(update={"adjust": _adjust((0.0, 0.0, 0.005), math.pi / 2)})
    frame = joint_origin_frame(moved)
    assert np.allclose(frame[:3, 3], snapped[:3, 3] + 0.005 * snapped[:3, 2])  # along snapped z
    assert np.allclose(frame[:3, 0], snapped[:3, 1])  # x turned onto y about z
    flipped = joint_origin_frame(
        origin.model_copy(update={"adjust": _adjust((0, 0, 0), math.pi, 0)})
    )
    assert np.allclose(flipped[:3, 2], -snapped[:3, 2]) and np.allclose(
        flipped[:3, 0], snapped[:3, 0]
    )


def test_add_edit_and_name_joint_origins() -> None:
    model, a, _ = _two_links()
    first = edits.add_joint_origin(model, a.id, np.eye(4))
    second = edits.add_joint_origin(model, a.id, np.eye(4))
    assert (first.name, second.name) == ("servo_origin", "servo_origin_2")
    edits.edit_joint_origin(model, first.id, name="shaft", adjust=_adjust((0, 0, 0), 0.5))
    found = find_joint_origin(model, first.id)
    assert found is not None and found[1].name == "shaft"
    assert np.allclose(matrix_from_pose(found[1].adjust), _frame((0, 0, 0), 0.5))
    with pytest.raises(EditError, match="already used"):
        edits.edit_joint_origin(model, second.id, name="shaft")
    with pytest.raises(EditError, match="no field"):
        edits.edit_joint_origin(model, second.id, colour="red")
    with pytest.raises(EditError):
        edits.edit_joint_origin(model, second.id, adjust="far")
    with pytest.raises(EditError, match="no field"):
        edits.edit_joint_origin(model, second.id, angle=0.5)  # the Fusion fields are gone


def _linked_joint() -> tuple[RobotModel, Link, Link, JointOrigin, JointOrigin]:
    model, a, b = _two_links()
    shaft = edits.add_joint_origin(model, a.id, _frame((0.0, 0.0, 0.0115)), "shaft")
    hub = edits.add_joint_origin(model, b.id, _frame((0.0, 0.0, -0.00415), 0.2), "hub")
    # both origins: the hub's z opposes the shaft's (face to face), as the GUI builds it
    adjust = np.diag([1.0, -1.0, -1.0, 1.0])
    anchor = joint_origin_frame(hub) @ np.linalg.inv(adjust)
    edits.add_joint_frames(
        model,
        a.id,
        b.id,
        JointType.REVOLUTE,
        joint_origin_frame(shaft),
        anchor,
        parent_origin=shaft.id,
        child_origin=hub.id,
    )
    return model, a, b, shaft, hub


def _hub_world(model: RobotModel, b: Link, hub_id: object) -> np.ndarray:
    found = find_joint_origin(model, hub_id)  # type: ignore[arg-type]
    assert found is not None
    return link_world_transforms(model)[b.id] @ joint_origin_frame(found[1])


def _shaft_world(model: RobotModel, a: Link, shaft_id: object) -> np.ndarray:
    found = find_joint_origin(model, shaft_id)  # type: ignore[arg-type]
    assert found is not None
    return link_world_transforms(model)[a.id] @ joint_origin_frame(found[1])


def test_a_joint_from_two_origins_brings_them_together() -> None:
    model, a, b, shaft, hub = _linked_joint()
    joint = model.joints[0]
    assert joint.parent_origin == shaft.id and joint.child_origin == hub.id
    shaft_w, hub_w = _shaft_world(model, a, shaft.id), _hub_world(model, b, hub.id)
    assert np.allclose(hub_w[:3, 3], shaft_w[:3, 3])  # the origins meet
    assert np.allclose(hub_w[:3, 2], -shaft_w[:3, 2])  # z axes opposed


def test_linked_joint_follows_edits_to_either_origin() -> None:
    model, a, b, shaft, hub = _linked_joint()
    base_before = link_world_transforms(model)[a.id].copy()
    edits.edit_joint_origin(model, shaft.id, adjust=_adjust((0.0, 0.0, 0.003)))  # raise it
    assert np.allclose(link_world_transforms(model)[a.id], base_before)  # the parent stays
    shaft_w, hub_w = _shaft_world(model, a, shaft.id), _hub_world(model, b, hub.id)
    assert np.allclose(hub_w[:3, 3], shaft_w[:3, 3])  # the child followed
    edits.edit_joint_origin(model, hub.id, adjust=_adjust((0.001, 0.0, 0.0), 0.9))
    shaft_w, hub_w = _shaft_world(model, a, shaft.id), _hub_world(model, b, hub.id)
    assert np.allclose(hub_w[:3, 3], shaft_w[:3, 3])
    assert np.allclose(hub_w[:3, 2], -shaft_w[:3, 2])


def test_removing_an_origin_keeps_the_joint_where_it_is() -> None:
    model, _a, b, shaft, hub = _linked_joint()
    before = link_world_transforms(model)[b.id].copy()
    joint = model.joints[0]
    origin, anchor = joint.origin, joint.child_anchor
    edits.remove_joint_origin(model, shaft.id)
    edits.remove_joint_origin(model, hub.id)
    joint = model.joints[0]
    assert joint.parent_origin is None and joint.child_origin is None
    assert (joint.origin, joint.child_anchor) == (origin, anchor)
    assert np.allclose(link_world_transforms(model)[b.id], before)
    with pytest.raises(EditError):
        edits.remove_joint_origin(model, hub.id)


def test_references_must_be_on_the_joined_links() -> None:
    model, a, b = _two_links()
    on_a = edits.add_joint_origin(model, a.id, np.eye(4))
    with pytest.raises(EditError, match="on the link it joins"):
        edits.add_joint_frames(
            model, a.id, b.id, JointType.FIXED, np.eye(4), np.eye(4), child_origin=on_a.id
        )
    edits.add_joint_frames(model, a.id, b.id, JointType.FIXED, np.eye(4), np.eye(4))
    model.joints[0].child_origin = on_a.id  # e.g. a hand-edited file
    codes = [i.code for i in validate(model).warnings]
    assert IssueCode.BAD_JOINT_ORIGIN_REFERENCE in codes
    assert matrix_from_pose(model.joints[0].child_anchor) == pytest.approx(np.eye(4))
