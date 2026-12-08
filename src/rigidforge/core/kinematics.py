"""Forward kinematics over the model's joint tree (M2 task 4; used by the viewport and sliders).

Convention: a joint's ``origin`` is its frame in the parent link's frame and its
``child_anchor`` is its frame in the child link's frame (schema version 3), so

    T_child = T_parent @ origin @ motion(q) @ inv(child_anchor)

where ``motion`` is a rotation by ``q`` about ``axis`` (revolute, continuous), a translation
by ``q`` along ``axis`` (prismatic), or the identity (fixed and other types). With an
identity anchor (every joint before version 3) the child link's frame is the joint frame, as
in URDF. A link without a parent joint sits at its own ``placement``.

This works on models that do not validate yet (the GUI shows models while they are being
built): links that are not reachable from a root, links in a cycle, and links with several
parent joints are placed at their placement or at the first path found, and never raise.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from uuid import UUID

import numpy as np
from numpy.typing import NDArray

from rigidforge.core.model import Joint, JointType, Part, RobotModel
from rigidforge.core.transforms import matrix_from_pose

type Matrix4 = NDArray[np.float64]


def joint_motion(joint: Joint, q: float) -> Matrix4:
    """The 4x4 motion of ``joint`` at position ``q`` (radians or metres), in its own frame."""
    motion = np.eye(4)
    if q == 0.0 or joint.type not in (
        JointType.REVOLUTE,
        JointType.CONTINUOUS,
        JointType.PRISMATIC,
    ):
        return motion
    axis = np.asarray(joint.axis, dtype=np.float64)
    norm = float(np.linalg.norm(axis))
    if not math.isfinite(norm) or norm == 0.0:
        return motion
    axis = axis / norm
    if joint.type == JointType.PRISMATIC:
        motion[:3, 3] = axis * q
        return motion
    x, y, z = axis
    k = np.array([[0.0, -z, y], [z, 0.0, -x], [-y, x, 0.0]])
    motion[:3, :3] = np.eye(3) + math.sin(q) * k + (1.0 - math.cos(q)) * (k @ k)
    return motion


def link_world_transforms(
    model: RobotModel, positions: Mapping[UUID, float] | None = None
) -> dict[UUID, Matrix4]:
    """World (root-frame) transform of every link, with joints at ``positions`` (default 0).

    Roots (links that are no joint's child) sit at their ``placement``. Every link gets an
    entry; links that cannot be reached also sit at their placement.
    """
    positions = positions or {}
    children: dict[UUID, list[Joint]] = {}
    has_parent: set[UUID] = set()
    for joint in model.joints:
        children.setdefault(joint.parent, []).append(joint)
        has_parent.add(joint.child)
    world: dict[UUID, Matrix4] = {}
    placements = {link.id: matrix_from_pose(link.placement) for link in model.links}
    stack = [link.id for link in model.links if link.id not in has_parent]
    for root in stack:
        world[root] = placements[root]
    while stack:
        parent = stack.pop()
        for joint in children.get(parent, []):
            if joint.child in world:  # a cycle or a second parent: keep the first path
                continue
            q = float(positions.get(joint.id, 0.0))
            world[joint.child] = (
                world[parent]
                @ matrix_from_pose(joint.origin)
                @ joint_motion(joint, q)
                @ np.linalg.inv(matrix_from_pose(joint.child_anchor))
            )
            stack.append(joint.child)
    for link in model.links:
        world.setdefault(link.id, placements[link.id])
    return world


def part_world_transform(part: Part, link_world: Mapping[UUID, Matrix4]) -> Matrix4:
    """World transform of a part: its link's frame times its placement.

    An unassigned part's placement is already in the world (import) frame.
    """
    placement = matrix_from_pose(part.placement)
    if part.link is None:
        return placement
    return link_world.get(part.link, np.eye(4)) @ placement


@dataclass(frozen=True)
class JointSegment:
    """A straight line from a link's parent joint to one of its child joints (issue 17).

    ``start`` and ``end`` are the joint frames' origins in the world at the pose given; both
    move with ``link``, so ``length`` (metres) does not change with the pose.
    """

    link: UUID
    parent_joint: UUID
    child_joint: UUID
    start: tuple[float, float, float]
    end: tuple[float, float, float]
    length: float


def joint_segments(
    model: RobotModel, positions: Mapping[UUID, float] | None = None
) -> list[JointSegment]:
    """For each link with a parent joint, a segment to each of its child joints: the link
    lengths (coxa, femur, tibia) that kinematics uses. The root link has no parent joint and
    a leaf link no child joint, so neither gives one; loop constraints are not joints.

    The parent joint's frame is taken on the child's side (``child_anchor``), so it follows
    the joint's motion with the link. A link with several parent joints (a model that does
    not validate) uses the first.
    """
    world = link_world_transforms(model, positions)
    parent_of: dict[UUID, Joint] = {}
    for joint in model.joints:
        parent_of.setdefault(joint.child, joint)
    segments: list[JointSegment] = []
    for joint in model.joints:
        parent = parent_of.get(joint.parent)
        frame = world.get(joint.parent)
        if parent is None or frame is None or parent.id == joint.id:
            continue
        start = (frame @ matrix_from_pose(parent.child_anchor))[:3, 3]
        end = (frame @ matrix_from_pose(joint.origin))[:3, 3]
        segments.append(
            JointSegment(
                joint.parent,
                parent.id,
                joint.id,
                (float(start[0]), float(start[1]), float(start[2])),
                (float(end[0]), float(end[1]), float(end[2])),
                float(np.linalg.norm(end - start)),
            )
        )
    return segments
