"""Small models shared by tests (M2 task 22)."""

from rigidforge.core.geometry import Pose
from rigidforge.core.joint_origins import refresh_linked_joints
from rigidforge.core.model import (
    Density,
    Joint,
    JointLimits,
    JointOrigin,
    JointType,
    Link,
    MeasuredGroup,
    Part,
    PartSource,
    RobotModel,
    SourceKind,
)

__all__ = ["two_mount_leg"]

LIMITS = JointLimits(lower=-1.0, upper=1.0, effort=1.0, velocity=1.0)


def two_mount_leg() -> RobotModel:
    """A body with two leg mounts, and one two-link leg on the first mount."""
    mount1 = JointOrigin(name="mount1", snapped=Pose(xyz=(0.05, 0.0, 0.0)))
    mount2 = JointOrigin(name="mount2", snapped=Pose(xyz=(-0.05, 0.0, 0.0)))
    knee = JointOrigin(name="l1_knee", snapped=Pose(xyz=(0.03, 0.0, 0.0)))
    body = Link(name="body", joint_origins=[mount1, mount2])
    coxa = Link(name="l1_coxa", joint_origins=[knee])
    femur = Link(name="l1_femur")
    hip = Joint(
        name="l1_hip",
        type=JointType.REVOLUTE,
        parent=body.id,
        child=coxa.id,
        parent_origin=mount1.id,
        limits=LIMITS,
    )
    knee_joint = Joint(
        name="l1_knee_joint",
        type=JointType.REVOLUTE,
        parent=coxa.id,
        child=femur.id,
        parent_origin=knee.id,
        limits=LIMITS,
    )
    source = PartSource(kind=SourceKind.STEP, asset="leg.step", sha256="0" * 64)
    parts = [
        Part(name="frame", source=source, link=coxa.id, mass=Density(density=1270.0)),
        Part(name="servo", source=source, link=femur.id),
        Part(name="horn", source=source, link=femur.id),
        Part(name="plate", source=source, link=body.id),
    ]
    group = MeasuredGroup(name="servo", parts=[parts[1].id, parts[2].id], mass=0.018)
    model = RobotModel(
        name="hexapod",
        links=[body, coxa, femur],
        joints=[hip, knee_joint],
        parts=parts,
        mass_groups=[group],
    )
    refresh_linked_joints(model)
    return model
