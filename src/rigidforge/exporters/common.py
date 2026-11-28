"""Helpers shared by the exporters. Each format is still generated directly from the model."""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from uuid import UUID

import numpy as np
from numpy.typing import NDArray

from rigidforge.core.geometry import Pose
from rigidforge.core.model import RobotModel
from rigidforge.core.transforms import matrix_from_pose, pose_from_matrix
from rigidforge.physics.inertia import MassProperties

__all__ = ["MeshRef", "format_number"]


@dataclass(frozen=True, slots=True)
class MeshRef:
    """A mesh file for a link's visual or collision geometry, in metres.

    ``uri`` is written as given (for example ``meshes/coxa.stl`` or ``package://...``).
    ``origin`` places the mesh file's frame in the link frame.
    """

    uri: str
    origin: Pose = field(default_factory=Pose)
    rgba: tuple[float, float, float, float] | None = None
    convex: bool = False
    """The mesh is a convex hull or coacd piece (M3 task 4), so a simulator may use it as is."""


def format_number(x: float) -> str:
    """Deterministic float text: ``repr``, with ``-0.0`` written as ``0.0``.

    Raises ``ValueError`` for NaN and infinity.
    """
    if not math.isfinite(x):
        raise ValueError(f"non-finite number {x!r}")
    return repr(0.0 if x == 0.0 else float(x))


type Meshes = Mapping[UUID, Sequence[MeshRef]]


def to_joint_frames(
    model: RobotModel,
    masses: Mapping[UUID, MassProperties],
    visuals: Meshes,
    collisions: Meshes,
) -> tuple[
    RobotModel, dict[UUID, MassProperties], dict[UUID, list[MeshRef]], dict[UUID, list[MeshRef]]
]:
    """Re-express every jointed link in its joint frame, so each ``child_anchor`` is identity.

    URDF and MJCF put a child link's frame at its joint. Since schema version 3 the model
    allows the joint frame to sit anywhere in the child link (``child_anchor``), so before
    writing, each such link's mass properties, mesh origins, part placements and outgoing
    joint origins are moved into the joint frame (``x_joint = inv(child_anchor) @ x_link``).
    Pure: the inputs are not changed. Root link placements do not appear in either format.
    """
    change: dict[UUID, NDArray[np.float64]] = {}
    for joint in model.joints:
        anchor = matrix_from_pose(joint.child_anchor)
        if not np.allclose(anchor, np.eye(4), atol=0.0):
            change[joint.child] = np.linalg.inv(anchor)
    if not change:
        return model, dict(masses), _lists(visuals), _lists(collisions)

    out = model.model_copy(deep=True)
    for joint in out.joints:
        if joint.child in change:
            joint.child_anchor = Pose()
        if joint.parent in change:
            joint.origin = pose_from_matrix(change[joint.parent] @ matrix_from_pose(joint.origin))
    for part in out.parts:
        c = change.get(part.link) if part.link is not None else None
        if c is not None:
            part.placement = pose_from_matrix(c @ matrix_from_pose(part.placement))

    def moved_mass(link: UUID, props: MassProperties) -> MassProperties:
        c = change.get(link)
        return props if c is None else props.transformed(c[:3, :3], c[:3, 3])

    def moved_meshes(meshes: Meshes) -> dict[UUID, list[MeshRef]]:
        result: dict[UUID, list[MeshRef]] = {}
        for link, refs in meshes.items():
            c = change.get(link)
            result[link] = [
                ref
                if c is None
                else replace(ref, origin=pose_from_matrix(c @ matrix_from_pose(ref.origin)))
                for ref in refs
            ]
        return result

    return (
        out,
        {link: moved_mass(link, props) for link, props in masses.items()},
        moved_meshes(visuals),
        moved_meshes(collisions),
    )


def _lists(meshes: Meshes) -> dict[UUID, list[MeshRef]]:
    return {link: list(refs) for link, refs in meshes.items()}
