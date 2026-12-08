"""Model edits: the operations behind the GUI's undoable commands (M2 task 6).

Headless and pure: each function mutates the ``RobotModel`` it is given. The GUI runs them
on a copy inside an undo command (the GUI's command layer), so undo restores the model
exactly.

Geometry is preserved by the structural edits: assigning parts to a link and adding a
joint keep every part where it is (evaluated with every joint at zero, as the viewport
shows them). Since schema version 3 a joint stores both anchors (``origin`` in the parent,
``child_anchor`` in the child), so joining never rewrites the child's geometry, and
removing a joint simply returns the child to its own ``placement``. The edits that move
geometry on purpose are ``add_joint_frames`` (a mate) and setting a link's ``placement``.

Errors are ``EditError`` (unknown ids, a joint that would make a cycle or give a link a
second parent, names already taken), so the GUI can refuse an edit with a message.
"""

import math
import re
from collections.abc import Iterable, Mapping, Sequence
from pathlib import PurePath
from typing import Any
from uuid import UUID

import numpy as np
from numpy.typing import NDArray
from pydantic import ValidationError

from rigidforge.core.geometry import Pose
from rigidforge.core.joint_origins import (
    find_joint_origin,
    joint_origin_frame,
    refresh_linked_joints,
)
from rigidforge.core.kinematics import link_world_transforms, part_world_transform
from rigidforge.core.model import (
    Density,
    Joint,
    JointLimits,
    JointOrigin,
    JointType,
    Link,
    LinkGroup,
    LoopConstraint,
    LoopConstraintType,
    MassShare,
    Material,
    MeasuredGroup,
    Part,
    RobotModel,
    SnapHint,
)
from rigidforge.core.transforms import matrix_from_pose, pose_from_matrix


class EditError(ValueError):
    """The edit cannot be applied to this model."""


# --- helpers -------------------------------------------------------------------------------


def unique_name(taken: Iterable[str], base: str, separator: str = "_") -> str:
    """``base``, or ``base_2``, ``base_3``, ... whichever is not in ``taken``.

    Exported names (links, joints, loop constraints) keep ``_``: USD prim names cannot
    hold ``:`` and SDF reserves ``::``. Joint origins, which are never exported, use ``:``
    (``servo_origin:2``, like the tree's numbered part instances; user request, 2026-11-29).
    """
    names = set(taken)
    if base not in names:
        return base
    n = 2
    while f"{base}{separator}{n}" in names:
        n += 1
    return f"{base}{separator}{n}"


def _link(model: RobotModel, link_id: UUID) -> Link:
    try:
        return model.link(link_id)
    except KeyError:
        raise EditError(f"no link {link_id}") from None


def _parts(model: RobotModel, part_ids: Iterable[UUID]) -> list[Part]:
    """The parts with these ids, in order: one pass over the model, so an edit of many parts
    stays linear in a large assembly (M4 task 5: a search per part made a 5000-part
    "make links" take seconds)."""
    by_id = {part.id: part for part in model.parts}
    found: list[Part] = []
    for part_id in part_ids:
        part = by_id.get(part_id)
        if part is None:
            raise EditError(f"no part {part_id}")
        found.append(part)
    return found


def _joint(model: RobotModel, joint_id: UUID) -> Joint:
    for joint in model.joints:
        if joint.id == joint_id:
            return joint
    raise EditError(f"no joint {joint_id}")


def find_item(model: RobotModel, item_id: UUID) -> Link | Joint | Part | LinkGroup | LoopConstraint:
    for items in (
        model.links,
        model.joints,
        model.parts,
        model.link_groups,
        model.loop_constraints,
    ):
        for item in items:
            if item.id == item_id:
                return item
    raise EditError(f"no link, joint, part, link group or loop constraint {item_id}")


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

    Links that were jointed to it return to their own placements, as when a joint is
    removed.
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
    for group in model.link_groups:  # the group stays, even if this empties it
        group.links = [lid for lid in group.links if lid != link_id]


# --- link groups (M2 task 26) --------------------------------------------------------------


def _link_group(model: RobotModel, group_id: UUID) -> LinkGroup:
    for group in model.link_groups:
        if group.id == group_id:
            return group
    raise EditError(f"no link group {group_id}")


def suggest_group_name(model: RobotModel, link_ids: Iterable[UUID]) -> str:
    """A free name for a new group of these links: their names' shared start without a
    trailing ``_``, ``-`` or space (``l1`` for ``l1_coxa`` and ``l1_femur``), else
    ``group``."""
    wanted = set(link_ids)
    names = [lk.name for lk in model.links if lk.id in wanted]
    shared = ""
    if len(names) > 1:
        first, last = min(names), max(names)
        n = 0
        while n < min(len(first), len(last)) and first[n] == last[n]:
            n += 1
        shared = first[:n].rstrip("_- ")
    return unique_name((g.name for g in model.link_groups), shared or "group")


def add_link_group(model: RobotModel, link_ids: Iterable[UUID], name: str = "") -> LinkGroup:
    """Group these links under a new, uniquely named group (``suggest_group_name`` when
    ``name`` is empty). A link is in at most one group, so they leave any group they were
    in. The group lists them in model order."""
    ids = list(dict.fromkeys(link_ids))
    for link_id in ids:
        _link(model, link_id)
    name = name.strip() or suggest_group_name(model, ids)
    if any(g.name == name for g in model.link_groups):
        raise EditError(f"name {name!r} is already used")
    group = LinkGroup(name=name)
    model.link_groups.append(group)
    move_to_link_group(model, ids, group.id)
    return group


def move_to_link_group(model: RobotModel, link_ids: Iterable[UUID], group_id: UUID | None) -> None:
    """Put links in a group (out of any other), or out of every group with ``None``."""
    ids = set(link_ids)
    for link_id in ids:
        _link(model, link_id)
    target = _link_group(model, group_id) if group_id is not None else None
    for group in model.link_groups:
        if group is not target:
            group.links = [lid for lid in group.links if lid not in ids]
    if target is not None:
        members = set(target.links) | ids
        target.links = [lk.id for lk in model.links if lk.id in members]


def remove_link_group(model: RobotModel, group_id: UUID) -> None:
    """Delete a group; its links stay, ungrouped."""
    _link_group(model, group_id)
    model.link_groups = [g for g in model.link_groups if g.id != group_id]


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
    for part in _parts(model, ids):
        placed = part_world_transform(part, world)
        part.link = link_id
        part.placement = _pose(inverse @ placed)


_INSTANCE_SUFFIX = re.compile(r":\d+$")
_ASSET_HASH = re.compile(r"-[0-9a-f]{12}$")
_COPY_SUFFIX = re.compile(r"_\d+$")


def _repeat_key(part: Part) -> tuple[str, ...]:
    """What makes two parts repeats of one another (issue 15): the same name, ignoring a
    ``_2`` copy suffix, and the same geometry, read as the same file content, the same STEP
    product (the last assembly level, ignoring its ``:n`` instance), scale and mirror.

    The geometry has to match because an inertial override is in the part file frame, and
    so is only right for identical geometry; a name alone could join two different parts.
    """
    source = part.source
    product = _INSTANCE_SUFFIX.sub("", source.assembly_path[-1]) if source.assembly_path else ""
    mirror = part.mirror.model_dump_json() if part.mirror is not None else ""
    return (
        _COPY_SUFFIX.sub("", part.name),
        source.sha256,
        product,
        repr(source.scale_to_si),
        mirror,
    )


def copy_matching_mass(model: RobotModel, part_ids: Iterable[UUID]) -> list[UUID]:
    """Give these parts the mass settings of their repeats elsewhere in the model (issue 15).

    A part gets a setting only if it has none of its own (no mass source, no inertial
    override, not in a measured group), and only from repeats (``_repeat_key``) whose
    settings all agree: its mass source (with its material) and its inertial override.
    Measured groups are not joined, since a group is weighed as one. Returns the ids of the
    parts that changed, in model order.
    """
    targets = set(part_ids)
    grouped = {pid for group in model.mass_groups for pid in group.parts}
    settings: dict[tuple[str, ...], set[str]] = {}
    examples: dict[tuple[str, ...], Part] = {}
    for part in model.parts:
        if part.mass is None and part.inertial_override is None:
            continue
        key = _repeat_key(part)
        mass = part.mass.model_dump_json() if part.mass is not None else ""
        override = (
            part.inertial_override.model_dump_json() if part.inertial_override is not None else ""
        )
        settings.setdefault(key, set()).add(mass + "|" + override)
        examples.setdefault(key, part)
    changed: list[UUID] = []
    for part in model.parts:
        if part.id not in targets or part.id in grouped:
            continue
        if part.mass is not None or part.inertial_override is not None:
            continue
        key = _repeat_key(part)
        if len(settings.get(key, ())) != 1:
            continue  # no repeat with a setting, or repeats that disagree
        source = examples[key]
        part.mass = source.mass.model_copy(deep=True) if source.mass is not None else None
        part.inertial_override = (
            source.inertial_override.model_copy(deep=True)
            if source.inertial_override is not None
            else None
        )
        changed.append(part.id)
    return changed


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
    parts = _parts(model, ids)
    link = add_link(model, name or suggest_link_name(parts))
    assign_parts(model, ids, link.id)
    return link


def reorient_link_geometry(
    model: RobotModel, link_id: UUID, transform: NDArray[np.float64]
) -> None:
    """Move all of a link's parts by one rigid ``transform`` given in the link frame.

    The link frame stays where it is (so do its placement, its axes and the joints attached
    to it); only the geometry turns or shifts inside it. The parts move together, so their
    positions relative to each other (from CAD) are kept.
    """
    _link(model, link_id)
    change = np.asarray(transform, dtype=np.float64)
    for part in model.parts:
        if part.link == link_id:
            part.placement = _pose(change @ matrix_from_pose(part.placement))


def set_part_placements(model: RobotModel, placements: Mapping[UUID, NDArray[np.float64]]) -> None:
    """Set parts' placements (4x4 in their link frames), for example back to their CAD ones."""
    for part, matrix in zip(_parts(model, placements), placements.values(), strict=True):
        part.placement = _pose(np.asarray(matrix, dtype=np.float64))


def remove_parts(model: RobotModel, part_ids: Iterable[UUID]) -> None:
    ids = set(part_ids)
    _parts(model, ids)  # every one must exist
    model.parts = [p for p in model.parts if p.id not in ids]
    leave_mass_groups(model, ids)


# --- measured groups (parts weighed together) -----------------------------------------------


def leave_mass_groups(model: RobotModel, part_ids: Iterable[UUID]) -> None:
    """Take these parts out of their measured groups; a group left empty is removed."""
    ids = set(part_ids)
    for group in model.mass_groups:
        group.parts = [pid for pid in group.parts if pid not in ids]
    model.mass_groups = [g for g in model.mass_groups if g.parts]


def set_mass_group(
    model: RobotModel,
    part_ids: Iterable[UUID],
    mass: float,
    share: MassShare = MassShare.SAME_DENSITY,
    name: str = "",
) -> MeasuredGroup:
    """Record that these parts weigh ``mass`` (kg) together, shared as ``share``.

    If the parts are exactly one existing group, that group is updated (so typing a new
    mass or changing the share keeps its id and name); otherwise they leave their groups
    and form a new one, named ``name`` or after the parts.
    """
    ids = list(dict.fromkeys(part_ids))
    if len(ids) < 2:
        raise EditError("a measured group needs at least two parts")
    parts = _parts(model, ids)
    if not (math.isfinite(mass) and mass > 0.0):
        raise EditError(f"measured mass must be positive, not {mass}")
    group = model.mass_group_of(ids[0])
    if group is not None and set(group.parts) == set(ids):
        group.mass, group.share = mass, share
        if name:
            group.name = name
        return group
    leave_mass_groups(model, ids)
    taken = [g.name for g in model.mass_groups]
    group = MeasuredGroup(
        name=unique_name(taken, name or suggest_link_name(parts)),
        parts=ids,
        mass=mass,
        share=share,
    )
    model.mass_groups.append(group)
    return group


# --- joints --------------------------------------------------------------------------------


def _check_new_joint(model: RobotModel, parent: UUID, child: UUID) -> Link:
    _link(model, parent)
    child_link = _link(model, child)
    if parent == child:
        raise EditError("a joint needs two different links")
    if any(j.child == child for j in model.joints):
        raise EditError(f"{child_link.name} already has a parent joint")
    if is_ancestor(model, child, parent):
        raise EditError("that joint would make a loop; use a loop constraint instead")
    return child_link


def add_joint_frames(
    model: RobotModel,
    parent: UUID,
    child: UUID,
    joint_type: JointType,
    origin: NDArray[np.float64],
    child_anchor: NDArray[np.float64],
    axis: tuple[float, float, float] = (0.0, 0.0, 1.0),
    limits: JointLimits | None = None,
    name: str = "",
    parent_origin: UUID | None = None,
    child_origin: UUID | None = None,
) -> Joint:
    """Join ``child`` to ``parent`` with both anchors given (4x4, each in its own link).

    The child then sits at ``T_parent @ origin @ inv(child_anchor)``: when the anchors
    come from a mate, this moves the child onto the parent's feature. Nothing about the
    child's geometry is rewritten. ``parent_origin`` and ``child_origin`` link the joint to
    joint origins on those links (task 10): it then follows edits to them.
    """
    child_link = _check_new_joint(model, parent, child)
    adjust = np.eye(4)
    for origin_id, link_id in ((parent_origin, parent), (child_origin, child)):
        if origin_id is not None:
            found = find_joint_origin(model, origin_id)
            if found is None or found[0].id != link_id:
                raise EditError("a joint origin must be on the link it joins")
    if child_origin is not None:
        found = find_joint_origin(model, child_origin)
        assert found is not None
        adjust = np.linalg.inv(np.asarray(child_anchor, dtype=np.float64)) @ joint_origin_frame(
            found[1]
        )
    joint = Joint(
        name=unique_name((j.name for j in model.joints), name or f"{child_link.name}_joint"),
        type=joint_type,
        parent=parent,
        child=child,
        origin=_pose(np.asarray(origin, dtype=np.float64)),
        child_anchor=_pose(np.asarray(child_anchor, dtype=np.float64)),
        axis=axis,
        limits=limits,
        parent_origin=parent_origin,
        child_origin=child_origin,
        child_origin_adjust=_pose(adjust),
    )
    model.joints.append(joint)
    return joint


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
    """Join ``child`` to ``parent`` where they are now, with the joint at ``origin_world``.

    ``origin_world`` is the joint frame in world coordinates (default: the child's current
    frame). The anchors are chosen so that nothing moves.
    """
    _check_new_joint(model, parent, child)
    world = link_world_transforms(model)
    frame = world[child] if origin_world is None else np.asarray(origin_world, dtype=np.float64)
    return add_joint_frames(
        model,
        parent,
        child,
        joint_type,
        np.linalg.inv(world[parent]) @ frame,
        np.linalg.inv(world[child]) @ frame,
        axis,
        limits,
        name,
    )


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
    """Remove a joint; its child returns to its own ``placement`` (and its subtree with it).

    Nothing about the child was rewritten when it was joined, so this undoes a mate.
    """
    _joint(model, joint_id)
    model.joints = [j for j in model.joints if j.id != joint_id]


# --- joint origins ------------------------------------------------------------------------


def add_joint_origin(
    model: RobotModel,
    link_id: UUID,
    snapped: NDArray[np.float64],
    name: str = "",
    hint: SnapHint | None = None,
) -> JointOrigin:
    """A new joint origin on a link at ``snapped`` (4x4 in the link frame)."""
    link = _link(model, link_id)
    taken = [o.name for lk in model.links for o in lk.joint_origins]
    origin = JointOrigin(
        name=unique_name(taken, name or f"{link.name}_origin", separator=":"),
        snapped=_pose(np.asarray(snapped, dtype=np.float64)),
        snap_hint=hint,
    )
    link.joint_origins.append(origin)
    return origin


def edit_joint_origin(model: RobotModel, origin_id: UUID, **changes: Any) -> None:
    """Change a joint origin's name, adjust pose (rotation and shift relative to the
    snapped frame) or snapped frame; linked joints follow. Names must stay unique among
    joint origins."""
    found = find_joint_origin(model, origin_id)
    if found is None:
        raise EditError(f"no joint origin {origin_id}")
    origin = found[1]
    allowed = {"name", "adjust", "snapped"}
    if not changes.keys() <= allowed:
        raise EditError(f"joint origins have no field {sorted(changes.keys() - allowed)[0]!r}")
    if "name" in changes:
        name = str(changes["name"])
        others = {o.name for lk in model.links for o in lk.joint_origins if o.id != origin_id}
        if not name.strip():
            raise EditError("names cannot be empty")
        if name in others:
            raise EditError(f"name {name!r} is already used")
    original = origin.model_copy(deep=True)
    try:
        for key, value in changes.items():
            setattr(origin, key, value)
    except ValidationError as exc:
        for key in JointOrigin.model_fields:
            object.__setattr__(origin, key, getattr(original, key))
        raise EditError(str(exc)) from exc
    refresh_linked_joints(model)


def set_joint_parent_origin(model: RobotModel, joint_id: UUID, origin_id: UUID | None) -> None:
    """Link a joint to one of its parent link's joint origins (the joint then sits on it and
    follows it), or unlink it (``None``: the numbers stay). Used to move a duplicated leg
    to another mount on the body (M2 task 22)."""
    joint = _joint(model, joint_id)
    if origin_id is not None:
        found = find_joint_origin(model, origin_id)
        if found is None:
            raise EditError(f"no joint origin {origin_id}")
        if found[0].id != joint.parent:
            raise EditError(f"joint origin {found[1].name!r} is not on the joint's parent link")
    joint.parent_origin = origin_id
    refresh_linked_joints(model)


def add_loop_constraint(
    model: RobotModel,
    origin_a: UUID,
    origin_b: UUID,
    kind: LoopConstraintType = LoopConstraintType.CONNECT,
    name: str = "",
) -> LoopConstraint:
    """Close a loop between two joint origins on different links (M3 task 8): the
    constraint holds each origin's frame in its link (a connect joins their points, a weld
    their whole frames). The frames are copied: later edits to the origins do not move it."""
    found_a, found_b = find_joint_origin(model, origin_a), find_joint_origin(model, origin_b)
    if found_a is None or found_b is None:
        raise EditError("a loop constraint needs two joint origins")
    (link_a, a), (link_b, b) = found_a, found_b
    if link_a.id == link_b.id:
        raise EditError("the two joint origins must be on different links")
    constraint = LoopConstraint(
        name=unique_name(
            (c.name for c in model.loop_constraints), name or f"{link_a.name}_{link_b.name}_loop"
        ),
        type=kind,
        link_a=link_a.id,
        link_b=link_b.id,
        frame_a=pose_from_matrix(joint_origin_frame(a)),
        frame_b=pose_from_matrix(joint_origin_frame(b)),
    )
    model.loop_constraints.append(constraint)
    return constraint


def remove_loop_constraint(model: RobotModel, constraint_id: UUID) -> None:
    if not any(c.id == constraint_id for c in model.loop_constraints):
        raise EditError(f"no loop constraint {constraint_id}")
    model.loop_constraints = [c for c in model.loop_constraints if c.id != constraint_id]


def remove_joint_origin(model: RobotModel, origin_id: UUID) -> None:
    """Remove a joint origin. Joints linked to it keep their numbers and lose the link."""
    found = find_joint_origin(model, origin_id)
    if found is None:
        raise EditError(f"no joint origin {origin_id}")
    link = found[0]
    link.joint_origins = [o for o in link.joint_origins if o.id != origin_id]
    for joint in model.joints:
        if joint.parent_origin == origin_id:
            joint.parent_origin = None
        if joint.child_origin == origin_id:
            joint.child_origin = None


# --- properties ----------------------------------------------------------------------------

_LOCKED = frozenset({"id"})


def same_name_parts(model: RobotModel, part_ids: Iterable[UUID]) -> list[UUID]:
    """These parts plus every other part sharing a name with one of them, in model order.

    A part's mass source applies to all its namesakes (user request, 2026-11-24): in a STEP
    assembly the instances of one product (four identical screws) share its name.
    """
    wanted = set(part_ids)
    names = {p.name for p in model.parts if p.id in wanted}
    return [p.id for p in model.parts if p.id in wanted or p.name in names]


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
        elif isinstance(item, LinkGroup):
            others = {g.name for g in model.link_groups if g.id != item_id}
        elif isinstance(item, LoopConstraint):
            others = {c.name for c in model.loop_constraints if c.id != item_id}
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


# --- Material library (M2 task 20) --------------------------------------------------------


def _material(model: RobotModel, material_id: UUID) -> Material:
    found = next((m for m in model.materials if m.id == material_id), None)
    if found is None:
        raise EditError(f"no material {material_id}")
    return found


def _check_material(model: RobotModel, name: str, density: float, skip: UUID | None) -> None:
    if not name.strip():
        raise EditError("material names cannot be empty")
    if any(m.name == name for m in model.materials if m.id != skip):
        raise EditError(f"material {name!r} already exists")
    if not (math.isfinite(density) and density > 0.0):
        raise EditError(f"a density must be a positive number, not {density}")


def refresh_material_users(model: RobotModel) -> None:
    """Give every part whose density comes from a library material that material's density
    (a reference to a material no longer in the library is dropped, keeping the value)."""
    by_id = {m.id: m for m in model.materials}
    for part in model.parts:
        source = part.mass
        if isinstance(source, Density) and source.material is not None:
            material = by_id.get(source.material)
            if material is None:
                part.mass = Density(density=source.density)
            elif source.density != material.density:
                part.mass = Density(density=material.density, material=material.id)


def add_material(model: RobotModel, name: str, density: float, note: str = "") -> Material:
    """Add a material to the library (names unique, density positive, kg/m³)."""
    name = name.strip()
    _check_material(model, name, density, None)
    material = Material(name=name, density=density, note=note)
    model.materials.append(material)
    return material


def set_material(
    model: RobotModel,
    material_id: UUID,
    *,
    name: str | None = None,
    density: float | None = None,
    note: str | None = None,
) -> None:
    """Change a material; parts using it follow its density."""
    material = _material(model, material_id)
    new_name = material.name if name is None else name.strip()
    new_density = material.density if density is None else density
    _check_material(model, new_name, new_density, material_id)
    material.name = new_name
    material.density = new_density
    if note is not None:
        material.note = note
    refresh_material_users(model)


def remove_material(model: RobotModel, material_id: UUID) -> None:
    """Remove a material. Parts using it keep its density as a typed value."""
    _material(model, material_id)
    model.materials = [m for m in model.materials if m.id != material_id]
    refresh_material_users(model)


def material_users(model: RobotModel, material_id: UUID) -> list[UUID]:
    """The parts whose density comes from this material."""
    return [
        p.id for p in model.parts if isinstance(p.mass, Density) and p.mass.material == material_id
    ]


def use_material(model: RobotModel, part_ids: Iterable[UUID], material_id: UUID) -> None:
    """Give these parts the material's density, linked to it (they leave measured groups,
    as any other mass source change does in the panel)."""
    material = _material(model, material_id)
    ids = list(part_ids)
    leave_mass_groups(model, ids)
    for part in _parts(model, ids):
        part.mass = Density(density=material.density, material=material.id)
