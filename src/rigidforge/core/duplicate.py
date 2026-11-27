"""Duplicate a set of links with their joints, joint origins and parts (M2 task 22).

Decided by the user (2026-11-26): the copies are plain and independent (an edit to one
copy does not reach the original; one definition placed several times is enhancement
sgstreet/RigidForge#3), and they are not mirrored (#4).

What is copied, for the selected links (by default only those; the dialog can add every
link below them with ``with_subtrees``):

- the links (placement, inertia override and extensions included) and their joint
  origins and parts; parts keep their names and reuse the same assets;
- every joint between two selected links;
- a joint from a link outside the selection into it (a leg's coxa joint from the body),
  so the copy hangs off the same parent at the same place, still on the same parent joint
  origin; the user then moves it with the joint's Parent origin choice;
- measured groups whose parts are all copied;
- link groups whose links are all copied (M2 task 26): the copy is a new group of the
  copied links, named by the rule; when that name is taken (the rule often renames only
  link prefixes) a number at its end is counted up instead (``leg 1`` to ``leg 2``).

Joints from the selection to links outside it are not copied (those links would get a
second parent), nor are loop constraints. Every id is new, and references inside the copy
(joint parent and child, joint origin references, group members) point at the copies.
Links, joints and joint origins are renamed by a ``RenameRule`` and must come out unique.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID, uuid4

from rigidforge.core.edits import EditError
from rigidforge.core.joint_origins import refresh_linked_joints
from rigidforge.core.model import RobotModel

__all__ = ["DuplicatePlan", "RenameRule", "duplicate_links", "plan_duplicate", "with_subtrees"]


@dataclass(frozen=True)
class RenameRule:
    """Names for the copies: ``find`` replaced by ``replace`` (literal, every occurrence;
    nothing when ``find`` is empty), then ``prefix`` and ``suffix`` added."""

    find: str = ""
    replace: str = ""
    prefix: str = ""
    suffix: str = ""

    def apply(self, name: str) -> str:
        if self.find:
            name = name.replace(self.find, self.replace)
        return f"{self.prefix}{name}{self.suffix}"


@dataclass(frozen=True)
class DuplicatePlan:
    """What ``duplicate_links`` would do: the renames, by kind, and the problems."""

    links: tuple[tuple[str, str], ...]
    joints: tuple[tuple[str, str], ...]
    joint_origins: tuple[tuple[str, str], ...]
    part_count: int
    problems: tuple[str, ...]
    link_groups: tuple[tuple[str, str], ...] = ()

    @property
    def ok(self) -> bool:
        return not self.problems


def with_subtrees(model: RobotModel, link_ids: Iterable[UUID]) -> list[UUID]:
    """These links and every link jointed below them, in model order (the dialog's
    optional "Also copy the links below the selection")."""
    wanted = set(link_ids)
    children: dict[UUID, list[UUID]] = {}
    for joint in model.joints:
        children.setdefault(joint.parent, []).append(joint.child)
    stack = list(wanted)
    while stack:
        for child in children.get(stack.pop(), []):
            if child not in wanted:
                wanted.add(child)
                stack.append(child)
    return [link.id for link in model.links if link.id in wanted]


def _selection(model: RobotModel, link_ids: Iterable[UUID]) -> set[UUID]:
    known = {link.id for link in model.links}
    selected = set(link_ids)
    unknown = selected - known
    if unknown:
        raise EditError(f"no link {sorted(map(str, unknown))[0]}")
    if not selected:
        raise EditError("select at least one link to duplicate")
    return selected


def _copied_joints(model: RobotModel, selected: set[UUID]) -> list[UUID]:
    """Joints between selected links, and joints into the selection from outside."""
    return [j.id for j in model.joints if j.child in selected]


def _free_group_name(name: str, taken: set[str]) -> str:
    """``name`` if free, else its trailing number counted up (``leg 1`` to ``leg 2``), or
    `` 2``, `` 3``, ... added."""
    if name not in taken:
        return name
    match = re.fullmatch(r"(.*?)(\d+)", name)
    stem, n = (match.group(1), int(match.group(2))) if match else (f"{name} ", 1)
    n += 1
    while f"{stem}{n}" in taken:
        n += 1
    return f"{stem}{n}"


def _group_renames(
    model: RobotModel, selected: set[UUID], rule: RenameRule
) -> list[tuple[UUID, str, str]]:
    """(group id, old name, new name) for each link group whose links are all copied."""
    taken = {g.name for g in model.link_groups}
    out: list[tuple[UUID, str, str]] = []
    for group in model.link_groups:
        if group.links and all(lid in selected for lid in group.links):
            new = _free_group_name(rule.apply(group.name).strip() or group.name, taken)
            taken.add(new)
            out.append((group.id, group.name, new))
    return out


def plan_duplicate(model: RobotModel, link_ids: Iterable[UUID], rule: RenameRule) -> DuplicatePlan:
    """The copies' names and any problem (a name that is empty, unchanged and so taken, or
    used twice), without changing the model."""
    selected = _selection(model, link_ids)
    links = [lk for lk in model.links if lk.id in selected]
    joint_ids = set(_copied_joints(model, selected))
    joints = [j for j in model.joints if j.id in joint_ids]
    origins = [o for lk in links for o in lk.joint_origins]
    renames = {
        "link": [(lk.name, rule.apply(lk.name)) for lk in links],
        "joint": [(j.name, rule.apply(j.name)) for j in joints],
        "joint origin": [(o.name, rule.apply(o.name)) for o in origins],
    }
    taken = {
        "link": {lk.name for lk in model.links},
        "joint": {j.name for j in model.joints},
        "joint origin": {o.name for lk in model.links for o in lk.joint_origins},
    }
    problems: list[str] = []
    for kind, pairs in renames.items():
        seen: set[str] = set()
        for _old, new in pairs:
            if not new.strip():
                problems.append(f"a {kind} name would be empty")
            elif new in taken[kind]:
                problems.append(f"{kind} name {new!r} is already used")
            elif new in seen:
                problems.append(f"two copies would both be named {new!r}")
            seen.add(new)
    parts = sum(1 for p in model.parts if p.link in selected)
    return DuplicatePlan(
        tuple(renames["link"]),
        tuple(renames["joint"]),
        tuple(renames["joint origin"]),
        parts,
        tuple(dict.fromkeys(problems)),
        tuple((old, new) for _id, old, new in _group_renames(model, selected, rule)),
    )


def duplicate_links(
    model: RobotModel, link_ids: Iterable[UUID], rule: RenameRule
) -> dict[UUID, UUID]:
    """Copy the links (see the module docstring) and return old id to new id for every
    link, joint, joint origin, part, measured group and link group copied. Raises ``EditError`` (and
    changes nothing) if the plan has problems."""
    selected = _selection(model, link_ids)
    plan = plan_duplicate(model, selected, rule)
    if not plan.ok:
        raise EditError("; ".join(plan.problems))
    ids: dict[UUID, UUID] = {}

    def new_id(old: UUID) -> UUID:
        ids[old] = uuid4()
        return ids[old]

    links = [lk for lk in model.links if lk.id in selected]
    for link in links:
        new_id(link.id)
        for origin in link.joint_origins:
            new_id(origin.id)
    for link in links:
        copy = link.model_copy(deep=True)
        copy.id = ids[link.id]
        copy.name = rule.apply(link.name)
        for origin in copy.joint_origins:
            origin.id = ids[origin.id]
            origin.name = rule.apply(origin.name)
        model.links.append(copy)
    for joint_id in _copied_joints(model, selected):
        joint = model.joint(joint_id)
        copy = joint.model_copy(deep=True)
        copy.id = new_id(joint.id)
        copy.name = rule.apply(joint.name)
        copy.child = ids[joint.child]
        copy.parent = ids.get(joint.parent, joint.parent)  # outside: the same parent
        if copy.parent_origin is not None:
            copy.parent_origin = ids.get(copy.parent_origin, copy.parent_origin)
        if copy.child_origin is not None:
            copy.child_origin = ids.get(copy.child_origin, copy.child_origin)
        model.joints.append(copy)
    for part in [p for p in model.parts if p.link in selected]:
        copy = part.model_copy(deep=True)
        copy.id = new_id(part.id)
        copy.link = ids[part.link] if part.link is not None else None
        model.parts.append(copy)
    for group in list(model.mass_groups):
        if group.parts and all(pid in ids for pid in group.parts):
            copy = group.model_copy(deep=True)
            copy.id = new_id(group.id)
            copy.name = rule.apply(group.name)
            copy.parts = [ids[pid] for pid in group.parts]
            model.mass_groups.append(copy)
    for group_id, _old, new in _group_renames(model, selected, rule):
        group = model.link_group(group_id)
        copy = group.model_copy(deep=True)
        copy.id = new_id(group.id)
        copy.name = new
        copy.links = [ids[lid] for lid in group.links]
        model.link_groups.append(copy)
    refresh_linked_joints(model)
    return ids
