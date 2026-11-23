"""Model edits: the operations behind the GUI's undoable commands (M2 task 6).

Headless and pure: each function mutates the ``RobotModel`` it is given. The GUI runs them
on a copy inside an undo command (the GUI's command layer), so undo restores the model
exactly.

Geometry is preserved: assigning parts to a link, adding a joint or moving a link's frame
re-expresses the affected placements and joint origins, so no part moves in the world
(evaluated with every joint at zero, as the viewport shows them). Parts change where they
are stored, never where they are.

Errors are ``EditError`` (unknown ids, a joint that would make a cycle or give a link a
second parent, names already taken), so the GUI can refuse an edit with a message.
"""

import re
from collections.abc import Iterable, Sequence
from pathlib import PurePath
from typing import Any
from uuid import UUID

import numpy as np
from numpy.typing import NDArray
from pydantic import ValidationError

from rigidforge.core.geometry import Pose
from rigidforge.core.kinematics import link_world_transforms, part_world_transform
from rigidforge.core.model import (
    Joint,
    JointLimits,
    JointType,
    Link,
    Part,
    RobotModel,
)
from rigidforge.core.transforms import matrix_from_pose, pose_from_matrix


class EditError(ValueError):
    """The edit cannot be applied to this model."""


# --- helpers -------------------------------------------------------------------------------


def unique_name(taken: Iterable[str], base: str) -> str:
    """``base``, or ``base_2``, ``base_3``, ... whichever is not in ``taken``."""
    names = set(taken)
    if base not in names:
        return base
    n = 2
    while f"{base}_{n}" in names:
        n += 1
    return f"{base}_{n}"


def _link(model: RobotModel, link_id: UUID) -> Link:
    try:
        return model.link(link_id)
    except KeyError:
        raise EditError(f"no link {link_id}") from None


def _part(model: RobotModel, part_id: UUID) -> Part:
    for part in model.parts:
        if part.id == part_id:
            return part
    raise EditError(f"no part {part_id}")


def _joint(model: RobotModel, joint_id: UUID) -> Joint:
    for joint in model.joints:
        if joint.id == joint_id:
            return joint
    raise EditError(f"no joint {joint_id}")


def find_item(model: RobotModel, item_id: UUID) -> Link | Joint | Part:
    for items in (model.links, model.joints, model.parts):
        for item in items:
            if item.id == item_id:
                return item
    raise EditError(f"no link, joint or part {item_id}")


def _pose(matrix: NDArray[np.float64]) -> Pose:
    return pose_from_matrix(matrix)


# --- links ---------------------------------------------------------------------------------


def add_link(model: RobotModel, name: str = "link") -> Link:
    """A new root link with an identity frame and no parts."""
    link = Link(name=unique_name((lk.name for lk in model.links), name))
    model.links.append(link)
    return link


def remove_link(model: RobotModel, link_id: UUID) -> None:
    """Remove a link and every joint touching it; its parts become unassigned, in place.

    Child links of a removed joint become roots at their current world frame, so nothing
    moves.
    """
    _link(model, link_id)
    world = link_world_transforms(model)
    for part in model.parts:
        if part.link == link_id:
            part.placement = _pose(part_world_transform(part, world))
            part.link = None
    model.joints = [j for j in model.joints if link_id not in (j.parent, j.child)]
    model.links = [lk for lk in model.links if lk.id != link_id]
    model.loop_constraints = [
        c for c in model.loop_constraints if link_id not in (c.link_a, c.link_b)
    ]
    _rebase_orphans(model, world)


def set_link_frame(model: RobotModel, link_id: UUID, world: NDArray[np.float64]) -> None:
    """Move a root link's frame to ``world`` without moving its parts or child links."""
    if any(j.child == link_id for j in model.joints):
        raise EditError("only a root link's frame can be set; edit its joint instead")
    _link(model, link_id)
    before = link_world_transforms(model)[link_id]
    _rebase(model, link_id, before, np.asarray(world, dtype=np.float64))


def _rebase(
    model: RobotModel, link_id: UUID, old: NDArray[np.float64], new: NDArray[np.float64]
) -> None:
    """Re-express a link's parts and child-joint origins after its frame moves old -> new."""
    change = np.linalg.inv(new) @ old
    if np.allclose(change, np.eye(4), atol=1e-15):
        return
    for part in model.parts:
        if part.link == link_id:
            part.placement = _pose(change @ matrix_from_pose(part.placement))
    for joint in model.joints:
        if joint.parent == link_id:
            joint.origin = _pose(change @ matrix_from_pose(joint.origin))


def _rebase_orphans(model: RobotModel, world_before: dict[UUID, NDArray[np.float64]]) -> None:
    """After joints were removed, keep every link where it was.

    Only links that are now roots can have moved (to the identity); re-expressing their
    parts and child-joint origins puts them, and every descendant, back in place.
    """
    children = {j.child for j in model.joints}
    for link in model.links:
        old = world_before.get(link.id)
        if link.id not in children and old is not None:
            _rebase(model, link.id, old, np.eye(4))


# --- parts ---------------------------------------------------------------------------------


def assign_parts(model: RobotModel, part_ids: Iterable[UUID], link_id: UUID | None) -> None:
    """Move parts into a link (or back to unassigned with ``None``), keeping them in place."""
    ids = list(dict.fromkeys(part_ids))
    world = link_world_transforms(model)
    target = np.eye(4)
    if link_id is not None:
        _link(model, link_id)
        target = world[link_id]
    inverse = np.linalg.inv(target)
    for part_id in ids:
        part = _part(model, part_id)
        placed = part_world_transform(part, world)
        part.link = link_id
        part.placement = _pose(inverse @ placed)


_INSTANCE_SUFFIX = re.compile(r":\d+$")
_ASSET_HASH = re.compile(r"-[0-9a-f]{12}$")


def suggest_link_name(parts: Sequence[Part]) -> str:
    """A name for a link made from these parts.

    - The deepest STEP sub-assembly they all share, without its ``:n`` instance suffix
      (a servo's 16 parts give ``coxa-servo``; one part gives its own instance name).
    - Otherwise, if they all come from one file, the file's name without extension.
    - Otherwise the first part's name.
    """
    if not parts:
        return "link"
    sources = {(p.source.sha256, p.source.asset) for p in parts}
    if len(sources) == 1:
        paths = [p.source.assembly_path for p in parts]
        common: list[str] = []
        for level in zip(*paths, strict=False):
            if len(set(level)) != 1:
                break
            common.append(level[0])
        if common:
            return _INSTANCE_SUFFIX.sub("", common[-1]) or common[-1]
        source = parts[0].source
        if source.original_path:
            return PurePath(source.original_path).stem
        return _ASSET_HASH.sub("", PurePath(source.asset).stem)
    return parts[0].name or "link"


def make_link_from_parts(model: RobotModel, part_ids: Iterable[UUID], name: str = "") -> Link:
    """A new root link holding these parts (one rigid body).

    Without a ``name`` the link is named by ``suggest_link_name``.
    """
    ids = list(dict.fromkeys(part_ids))
    if not ids:
        raise EditError("select at least one part")
    parts = [_part(model, i) for i in ids]
    link = add_link(model, name or suggest_link_name(parts))
    assign_parts(model, ids, link.id)
    return link


def remove_parts(model: RobotModel, part_ids: Iterable[UUID]) -> None:
    ids = set(part_ids)
    for part_id in ids:
        _part(model, part_id)
    model.parts = [p for p in model.parts if p.id not in ids]


# --- joints --------------------------------------------------------------------------------


def add_joint(
    model: RobotModel,
    parent: UUID,
    child: UUID,
    joint_type: JointType = JointType.FIXED,
    origin_world: NDArray[np.float64] | None = None,
    axis: tuple[float, float, float] = (0.0, 0.0, 1.0),
    limits: JointLimits | None = None,
    name: str = "",
) -> Joint:
    """Join ``child`` to ``parent``. The child link's frame becomes the joint frame.

    ``origin_world`` is the joint frame in world coordinates (default: the child's current
    frame). The child's parts and child joints are re-expressed so nothing moves.
    """
    _link(model, parent)
    child_link = _link(model, child)
    if parent == child:
        raise EditError("a joint needs two different links")
    if any(j.child == child for j in model.joints):
        raise EditError(f"{child_link.name} already has a parent joint")
    if is_ancestor(model, child, parent):
        raise EditError("that joint would make a loop; use a loop constraint instead")
    world = link_world_transforms(model)
    frame = world[child] if origin_world is None else np.asarray(origin_world, dtype=np.float64)
    joint = Joint(
        name=unique_name((j.name for j in model.joints), name or f"{child_link.name}_joint"),
        type=joint_type,
        parent=parent,
        child=child,
        origin=_pose(np.linalg.inv(world[parent]) @ frame),
        axis=axis,
        limits=limits,
    )
    _rebase(model, child, world[child], frame)
    model.joints.append(joint)
    return joint


def is_ancestor(model: RobotModel, ancestor: UUID, link_id: UUID) -> bool:
    parents = {j.child: j.parent for j in model.joints}
    seen: set[UUID] = set()
    current: UUID | None = link_id
    while current is not None and current not in seen:
        if current == ancestor:
            return True
        seen.add(current)
        current = parents.get(current)
    return False


def remove_joint(model: RobotModel, joint_id: UUID) -> None:
    """Remove a joint; its child becomes a root link that stays where it was."""
    _joint(model, joint_id)
    world = link_world_transforms(model)
    model.joints = [j for j in model.joints if j.id != joint_id]
    _rebase_orphans(model, world)


# --- properties ----------------------------------------------------------------------------

_LOCKED = frozenset({"id"})


def set_fields(model: RobotModel, item_id: UUID, **changes: Any) -> None:
    """Set fields on a link, joint or part, validated by the model (``validate_assignment``).

    Link and joint names must stay unique. Fields that hold structure (``id``) cannot be
    set here; use the dedicated edits for links (``assign_parts``) and joints
    (``add_joint``/``remove_joint``) when frames must be preserved.
    """
    item = find_item(model, item_id)
    if _LOCKED & changes.keys():
        raise EditError("ids cannot be changed")
    if "name" in changes:
        name = str(changes["name"])
        if not name.strip():
            raise EditError("names cannot be empty")
        others: set[str] = set()
        if isinstance(item, Link):
            others = {lk.name for lk in model.links if lk.id != item_id}
        elif isinstance(item, Joint):
            others = {j.name for j in model.joints if j.id != item_id}
        if name in others:
            raise EditError(f"name {name!r} is already used")
    original = item.model_copy(deep=True)
    try:
        for key, value in changes.items():
            if key not in type(item).model_fields:
                raise EditError(f"{type(item).__name__} has no field {key!r}")
            setattr(item, key, value)
    except (ValidationError, EditError) as exc:
        for key in type(item).model_fields:
            object.__setattr__(item, key, getattr(original, key))
        raise EditError(str(exc)) from exc
