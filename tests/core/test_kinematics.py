"""Forward kinematics over the joint tree (M2 task 4)."""

import math
import uuid

import numpy as np
import pytest

from rigidforge.core.geometry import Pose
from rigidforge.core.kinematics import joint_motion, link_world_transforms, part_world_transform
from rigidforge.core.model import (
    Joint,
    JointLimits,
    JointType,
    Link,
    Part,
    PartSource,
    RobotModel,
    SourceKind,
)
from rigidforge.core.transforms import matrix_from_pose


def _chain() -> tuple[RobotModel, list[Link], list[Joint]]:
    links = [Link(name=n) for n in ("base", "upper", "lower")]
    limits = JointLimits(lower=-1, upper=1, effort=1, velocity=1)
    joints = [
        Joint(
            name="shoulder",
            type=JointType.REVOLUTE,
            parent=links[0].id,
            child=links[1].id,
            origin=Pose(xyz=(0.0, 0.0, 0.1)),
            axis=(0.0, 0.0, 1.0),
            limits=limits,
        ),
        Joint(
            name="slide",
            type=JointType.PRISMATIC,
            parent=links[1].id,
            child=links[2].id,
            origin=Pose(xyz=(0.2, 0.0, 0.0)),
            axis=(1.0, 0.0, 0.0),
            limits=limits,
        ),
    ]
    return RobotModel(name="arm", links=links, joints=joints), links, joints


def test_zero_pose_composes_origins() -> None:
    model, links, _ = _chain()
    world = link_world_transforms(model)
    assert np.allclose(world[links[0].id], np.eye(4))
    assert np.allclose(world[links[1].id][:3, 3], (0.0, 0.0, 0.1))
    assert np.allclose(world[links[2].id][:3, 3], (0.2, 0.0, 0.1))


def test_joint_positions_rotate_and_slide() -> None:
    model, links, joints = _chain()
    world = link_world_transforms(model, {joints[0].id: math.pi / 2, joints[1].id: 0.05})
    # the slide's origin (0.2, 0, 0) rotates to (0, 0.2, 0); then it slides 0.05 along x'
    assert np.allclose(world[links[2].id][:3, 3], (0.0, 0.25, 0.1), atol=1e-12)
    assert np.allclose(world[links[2].id][:3, 0], (0.0, 1.0, 0.0), atol=1e-12)


def test_rotation_matches_axis_angle() -> None:
    joint = Joint(
        name="j",
        type=JointType.CONTINUOUS,
        parent=uuid.uuid4(),
        child=uuid.uuid4(),
        axis=(1.0, 1.0, 0.0),
    )
    rot = joint_motion(joint, 0.7)[:3, :3]
    assert np.allclose(rot @ rot.T, np.eye(3))
    assert np.allclose(
        rot @ (np.array([1.0, 1.0, 0.0]) / math.sqrt(2)), [1 / math.sqrt(2)] * 2 + [0]
    )
    assert np.trace(rot) == pytest.approx(1 + 2 * math.cos(0.7))
    fixed = joint.model_copy(update={"type": JointType.FIXED})
    assert np.allclose(joint_motion(fixed, 1.0), np.eye(4))
    zero_axis = joint.model_copy(update={"axis": (0.0, 0.0, 0.0)})
    assert np.allclose(joint_motion(zero_axis, 1.0), np.eye(4))


def test_bad_trees_do_not_raise() -> None:
    a, b = Link(name="a"), Link(name="b")
    cycle = [
        Joint(name="ab", type=JointType.FIXED, parent=a.id, child=b.id),
        Joint(name="ba", type=JointType.FIXED, parent=b.id, child=a.id),
    ]
    world = link_world_transforms(RobotModel(name="c", links=[a, b], joints=cycle))
    assert set(world) == {a.id, b.id}
    lone = Link(name="lone")
    orphan_joint = Joint(name="x", type=JointType.FIXED, parent=uuid.uuid4(), child=lone.id)
    world = link_world_transforms(RobotModel(name="o", links=[lone], joints=[orphan_joint]))
    assert np.allclose(world[lone.id], np.eye(4))


def test_part_world_transform() -> None:
    model, links, _ = _chain()
    world = link_world_transforms(model)
    source = PartSource(kind=SourceKind.STEP, asset="a.step", sha256="0" * 64)
    placement = Pose(xyz=(0.01, 0.0, 0.0))
    attached = Part(name="p", source=source, link=links[2].id, placement=placement)
    loose = Part(name="q", source=source, placement=placement)
    assert np.allclose(part_world_transform(attached, world)[:3, 3], (0.21, 0.0, 0.1))
    assert np.allclose(part_world_transform(loose, world), matrix_from_pose(placement))


def test_joint_segments_join_each_link_s_parent_and_child_joints() -> None:
    """Issue 17: one segment per (parent joint, child joint) of a link, at the pose given,
    with a length that the pose does not change."""
    from rigidforge.core.kinematics import joint_segments

    model, links, joints = _chain()
    # A second child joint on the upper link, with a child anchor offset on the lower link's
    # sibling, and the shoulder's child anchor away from the upper link's frame.
    tip = Link(name="tip")
    model.links.append(tip)
    model.joints.append(
        Joint(
            name="wrist",
            type=JointType.FIXED,
            parent=links[1].id,
            child=tip.id,
            origin=Pose(xyz=(0.0, 0.3, 0.0)),
        )
    )
    model.joints[0] = joints[0].model_copy(update={"child_anchor": Pose(xyz=(0.0, 0.0, -0.05))})
    segments = joint_segments(model)
    assert [(s.parent_joint, s.child_joint) for s in segments] == [
        (model.joints[0].id, joints[1].id),
        (model.joints[0].id, model.joints[2].id),
    ]
    assert all(s.link == links[1].id for s in segments)
    assert math.isclose(segments[0].length, math.hypot(0.2, 0.05))
    assert math.isclose(segments[1].length, math.hypot(0.3, 0.05))
    assert np.allclose(segments[0].start, (0.0, 0.0, 0.1))  # the shoulder joint frame
    posed = joint_segments(model, {joints[0].id: math.pi / 2, joints[1].id: 0.04})
    assert [s.length for s in posed] == pytest.approx([s.length for s in segments])
    # turned a quarter about z; the anchor puts the upper link 0.05 above the joint frame
    assert np.allclose(posed[0].end, (0.0, 0.2, 0.15))
    assert joint_segments(RobotModel(name="empty")) == []
