"""Joint origins: named frames on links, and joints linked to them (M2 task 10).

A ``JointOrigin`` stores its inputs: ``snapped`` (the frame where it was snapped, in its
link) adjusted by ``offset`` (along the snapped axes), ``angle`` (about the snapped z) and
``flip`` (z reversed, by a half turn about x):

    frame = snapped @ T(offset) @ Rz(angle) @ (Rx(pi) if flip)

A joint may reference a joint origin on either side (``parent_origin``, ``child_origin``).
Its numeric ``origin`` and ``child_anchor`` stay authoritative (exporters and kinematics use
only them); ``refresh_linked_joints`` re-derives them from the referenced origins after any
edit to an origin, so a linked joint follows its origins:

    origin       = frame(parent_origin)
    child_anchor = frame(child_origin) @ inv(child_origin_adjust)

Deleting a referenced origin clears the reference and leaves the numbers as they were.
"""

import math
from uuid import UUID

import numpy as np
from numpy.typing import NDArray

from rigidforge.core.model import JointOrigin, Link, RobotModel
from rigidforge.core.transforms import matrix_from_pose, pose_from_matrix


def joint_origin_frame(origin: JointOrigin) -> NDArray[np.float64]:
    """The joint origin's frame in its link (4x4)."""
    adjust = np.eye(4)
    adjust[:3, 3] = origin.offset
    c, s = math.cos(origin.angle), math.sin(origin.angle)
    turn = np.eye(4)
    turn[:2, :2] = [[c, -s], [s, c]]
    flip = np.diag([1.0, -1.0, -1.0, 1.0]) if origin.flip else np.eye(4)
    return matrix_from_pose(origin.snapped) @ adjust @ turn @ flip


def find_joint_origin(model: RobotModel, origin_id: UUID) -> tuple[Link, JointOrigin] | None:
    for link in model.links:
        for origin in link.joint_origins:
            if origin.id == origin_id:
                return link, origin
    return None


def refresh_linked_joints(model: RobotModel) -> None:
    """Re-derive every linked joint's ``origin`` and ``child_anchor`` from its origins.

    A reference to a missing origin, or to one on the wrong link, is left alone (validation
    reports it) and the joint keeps its numbers.
    """
    for joint in model.joints:
        if joint.parent_origin is not None:
            found = find_joint_origin(model, joint.parent_origin)
            if found is not None and found[0].id == joint.parent:
                joint.origin = pose_from_matrix(joint_origin_frame(found[1]))
        if joint.child_origin is not None:
            found = find_joint_origin(model, joint.child_origin)
            if found is not None and found[0].id == joint.child:
                frame = joint_origin_frame(found[1])
                adjust = matrix_from_pose(joint.child_origin_adjust)
                joint.child_anchor = pose_from_matrix(frame @ np.linalg.inv(adjust))
