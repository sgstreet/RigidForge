"""Plain-text summaries of what an edit changed, for the GUI's action log.

``describe_changes(before, after)`` compares two models item by item (by id) and returns one
line per change, with poses as position (mm) and roll/pitch/yaw (deg). Part placement
changes are grouped per link, since orienting a link's geometry moves every part at once.
"""

import math
from collections.abc import Mapping
from typing import Any
from uuid import UUID

from pydantic import BaseModel

from rigidforge.core.geometry import Pose
from rigidforge.core.joint_origins import joint_origin_frame
from rigidforge.core.model import JointOrigin, RobotModel
from rigidforge.core.transforms import matrix_from_pose, pose_from_matrix, rpy_from_rotation


def _number(value: float) -> str:
    """Three decimals, without a "-0.000"."""
    return f"{round(value, 3) + 0.0:.3f}"


def format_pose(pose: Pose) -> str:
    """``xyz (mm) x, y, z; rpy (deg) r, p, y``, three decimals."""
    matrix = matrix_from_pose(pose)
    xyz = ", ".join(_number(float(v) * 1000.0) for v in matrix[:3, 3])
    rpy = ", ".join(_number(math.degrees(a)) for a in rpy_from_rotation(matrix[:3, :3]))
    return f"xyz (mm) {xyz}; rpy (deg) {rpy}"


def _value(value: Any) -> str:
    if isinstance(value, Pose):
        return format_pose(value)
    if isinstance(value, BaseModel):
        return str(value.model_dump(mode="json"))
    return str(value)


def _field_changes(before: BaseModel, after: BaseModel, skip: frozenset[str]) -> list[str]:
    changes: list[str] = []
    for name in type(after).model_fields:
        if name in skip:
            continue
        old, new = getattr(before, name), getattr(after, name)
        if old != new:
            changes.append(f"{name}: {_value(old)} -> {_value(new)}")
    return changes


def _by_id[T: BaseModel](items: list[T]) -> dict[UUID, T]:
    return {item.id: item for item in items}  # type: ignore[attr-defined]


def _names(model: RobotModel) -> Mapping[UUID, str]:
    names: dict[UUID, str] = {}
    for link in model.links:
        names[link.id] = link.name
        for origin in link.joint_origins:
            names[origin.id] = origin.name
    for joint in model.joints:
        names[joint.id] = joint.name
    for part in model.parts:
        names[part.id] = part.name
    return names


def _origin_frame(origin: JointOrigin) -> str:
    return format_pose(pose_from_matrix(joint_origin_frame(origin)))


def describe_changes(before: RobotModel, after: RobotModel) -> list[str]:
    """One line per change from ``before`` to ``after`` (empty if they are equal)."""
    lines: list[str] = []
    names = {**_names(before), **_names(after)}

    def name(item_id: UUID | None) -> str:
        return "none" if item_id is None else names.get(item_id, str(item_id))

    old_links, new_links = _by_id(before.links), _by_id(after.links)
    for link_id in old_links.keys() - new_links.keys():
        lines.append(f"link removed: {name(link_id)}")
    for link_id, link in new_links.items():
        old = old_links.get(link_id)
        if old is None:
            lines.append(f"link added: {link.name}; placement {format_pose(link.placement)}")
            old_origins: dict[UUID, JointOrigin] = {}
        else:
            lines.extend(
                f"link {link.name} {c}"
                for c in _field_changes(old, link, frozenset({"joint_origins"}))
            )
            old_origins = _by_id(old.joint_origins)
        new_origins = _by_id(link.joint_origins)
        for origin_id in old_origins.keys() - new_origins.keys():
            lines.append(f"joint origin removed: {name(origin_id)} (on {link.name})")
        for origin_id, origin in new_origins.items():
            previous = old_origins.get(origin_id)
            if previous is None:
                hint = origin.snap_hint.feature if origin.snap_hint else "no snap"
                lines.append(
                    f"joint origin added: {origin.name} on {link.name} ({hint}); "
                    f"frame in link {_origin_frame(origin)}"
                )
                continue
            changes = _field_changes(previous, origin, frozenset())
            if changes:
                lines.extend(f"joint origin {origin.name} {c}" for c in changes)
                lines.append(
                    f"joint origin {origin.name} frame in link now {_origin_frame(origin)}"
                )

    old_joints, new_joints = _by_id(before.joints), _by_id(after.joints)
    for joint_id in old_joints.keys() - new_joints.keys():
        lines.append(f"joint removed: {name(joint_id)}")
    for joint_id, joint in new_joints.items():
        old = old_joints.get(joint_id)
        if old is None:
            lines.append(
                f"joint added: {joint.name} ({joint.type.value}) {name(joint.parent)} -> "
                f"{name(joint.child)}; parent origin {name(joint.parent_origin)}, child origin "
                f"{name(joint.child_origin)}; axis {joint.axis}"
            )
            lines.append(f"  origin (in parent) {format_pose(joint.origin)}")
            lines.append(f"  child anchor (in child) {format_pose(joint.child_anchor)}")
            continue
        lines.extend(f"joint {joint.name} {c}" for c in _field_changes(old, joint, frozenset()))

    old_parts, new_parts = _by_id(before.parts), _by_id(after.parts)
    removed = old_parts.keys() - new_parts.keys()
    added = new_parts.keys() - old_parts.keys()
    if removed:
        lines.append(f"parts removed: {len(removed)}")
    if added:
        lines.append(f"parts added: {len(added)}")
    moved: dict[str, int] = {}
    relinked: dict[tuple[str, str], int] = {}
    for part_id, part in new_parts.items():
        old = old_parts.get(part_id)
        if old is None:
            continue
        if old.link != part.link:
            key2 = (name(old.link), name(part.link))
            relinked[key2] = relinked.get(key2, 0) + 1
        if old.placement != part.placement:
            key = name(part.link) if part.link is not None else "unassigned"
            moved[key] = moved.get(key, 0) + 1
        lines.extend(
            f"part {part.name} {c}"
            for c in _field_changes(old, part, frozenset({"link", "placement"}))
        )
    for (old_link, new_link), count in relinked.items():
        lines.append(f"parts moved between links: {count} from {old_link} to {new_link}")
    for link_name, count in moved.items():
        lines.append(f"part placements changed: {count} in {link_name}")
    old_groups, new_groups = _by_id(before.link_groups), _by_id(after.link_groups)
    for group_id in old_groups.keys() - new_groups.keys():
        lines.append(f"link group removed: {old_groups[group_id].name}")
    for group_id, group in new_groups.items():
        previous = old_groups.get(group_id)
        if previous is None or previous != group:
            members = ", ".join(name(i) for i in group.links) or "no links"
            verb = "added" if previous is None else "changed"
            lines.append(f"link group {verb}: {group.name} ({members})")
    if before.name != after.name:
        lines.append(f"model name: {before.name} -> {after.name}")
    return lines
