"""Making joints and joint origins by picking (M2 tasks 7, 9 and 10; headless since task 27).

A front end turns clicks into picks (a face of a part, or a joint or link origin) and calls
these functions; the maths is in ``core.mating`` and the edits in ``core.edits``.

- ``pick_face`` / ``pick_origin``: one side of a joint (``MatePick``).
- ``mate_problem``: why two sides cannot be joined, if they cannot.
- ``mate_rule``: how the child will meet the parent, as the joint dialog says it.
- ``mate_edit``: the undoable edit that adds the joint (both anchors; nothing rewritten).
- ``tree_side``: a side picked in the project tree (a link's origin or a joint origin).
- ``face_origin`` / ``between_faces_origin``: where a joint origin goes for a face pick, or
  midway between two parallel flat faces; ``add_joint_origin`` adds it.

Functions that can refuse return a sentence saying why (a ``str``), for the front end to
show, instead of raising.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from uuid import UUID

import numpy as np
from numpy.typing import NDArray

from rigidforge.app.document import Document
from rigidforge.app.joints import JointSpec
from rigidforge.core import edits
from rigidforge.core.joint_origins import joint_origin_frame
from rigidforge.core.mating import face_to_face, joint_axis, joint_frame, mate_motion
from rigidforge.core.model import JointOrigin, RobotModel, SnapHint
from rigidforge.core.transforms import frame_from_axis
from rigidforge.importers.faces import SnapTarget, SurfaceKind, snap_target

type Point = tuple[float, float, float]

NOT_IN_LINK = "that part is not in a link (use Make Link from Selection)"
NO_AXIS = "that face gives no axis; pick a flat face, bore or shaft"


@dataclass(frozen=True)
class MatePick:
    """One side of a joint being made: the picked part (or joint or link origin), its link
    and the snapped feature."""

    part: UUID | None
    link: UUID
    target: SnapTarget
    origin: UUID | None = None
    """The joint origin picked, if this side is a joint origin (task 10); the joint then
    references it."""
    frame: NDArray[np.float64] | None = field(default=None, compare=False)
    """The picked joint origin's or link origin's frame in its link (``None`` for a face)."""

    @property
    def is_link_origin(self) -> bool:
        """This side is a link's own origin (a plain frame, not snapped from a surface)."""
        return self.frame is not None and self.origin is None


def origins_align(parent: MatePick, child: MatePick) -> bool:
    """Whether two origin sides meet with their axes aligned rather than z opposed.

    Joint origins snapped from faces point out of their surface, so two of them meet face
    to face (z opposed). A link origin is a plain frame, so with one on either side the
    frames line up (user decision, 2026-11-24). Flip swaps either rule.
    """
    return parent.is_link_origin or child.is_link_origin


def _z_and_point(world: NDArray[np.float64]) -> tuple[Point, Point]:
    z = (float(world[0, 2]), float(world[1, 2]), float(world[2, 2]))
    point = (float(world[0, 3]), float(world[1, 3]), float(world[2, 3]))
    return z, point


def pick_origin(doc: Document, origin_id: UUID, link: bool = False) -> MatePick | None:
    """A joint origin's frame as a joint side (its z axis as the feature axis and normal),
    or, with ``link``, the link ``origin_id``'s own origin. ``None`` if it is gone."""
    if link:
        found_link = doc.link(origin_id)
        if found_link is None:
            return None
        z, point = _z_and_point(doc.world()[found_link.id])
        target = SnapTarget(-1, point, z, f"link origin of {found_link.name}", z)
        return MatePick(None, found_link.id, target, frame=np.eye(4))
    found = doc.joint_origin(origin_id)
    world = doc.joint_origin_world(origin_id)
    if found is None or world is None:
        return None
    z, point = _z_and_point(world)
    target = SnapTarget(-1, point, z, f"joint origin {found[1].name}", z)
    frame = joint_origin_frame(found[1])
    return MatePick(None, found[0].id, target, origin=origin_id, frame=frame)


def pick_face(doc: Document, part_id: UUID, face_id: int, point: Point) -> MatePick | str:
    """The snapped feature for a pick on a face of a part in a link, or why there is none."""
    part = doc.part(part_id)
    if part is None or part.link is None or doc.link(part.link) is None:
        return NOT_IN_LINK
    target = snap_target(doc.faces_world(part_id), face_id, point)
    if target is None:
        return NO_AXIS
    return MatePick(part_id, part.link, target)


def mate_problem(doc: Document, parent: MatePick, child: MatePick) -> str | None:
    """Why ``child`` cannot be joined to ``parent``, or ``None``."""
    if parent.link == child.link:
        return "pick the child on a different link from the parent"
    if any(j.child == child.link for j in doc.model.joints):
        return f"{doc.display_name(child.link)} already has a parent joint"
    if edits.is_ancestor(doc.model, child.link, parent.link):
        return "that joint would make a loop"
    return None


def mate_rule(parent: MatePick, child: MatePick) -> str:
    """How the child meets the parent, as the joint dialog shows it."""
    if parent.frame is not None and child.frame is not None:
        if origins_align(parent, child):
            return "origins meet (axes aligned; Flip opposes z)"
        return "origins meet (z axes opposed; Flip aligns them)"
    if face_to_face(parent.target.mate_feature(), child.target.mate_feature()):
        return "face to face"
    return "coaxial"


def mate_edit(
    doc: Document, parent: MatePick, child: MatePick, spec: JointSpec
) -> Callable[[RobotModel], UUID]:
    """The edit that adds the joint (tasks 9 and 10): both anchors, nothing rewritten.

    Two origins (joint origins or link origins): the joint sits on the parent's origin
    and the child's origin meets it, turned by Rotate and moved by Offset along z. Two
    joint origins meet with z opposed; with a link origin on either side the axes align
    (``origins_align``). Flip swaps the rule. Otherwise the features mate (face to
    face or coaxial), with a parent origin's own frame as the joint frame. Origin sides
    are linked: the joint follows later edits to them. A link origin side becomes a joint
    origin at the link's frame (``link_frame_origin``, in the same edit), so every joint
    side is a joint origin, shown and edited as one (M4 task 9 follow-up, user decision
    2026-11-29); the mate itself still follows the link-origin rule above.
    """
    world = doc.world()
    parent_world, child_world = world[parent.link], world[child.link]
    parent_frame, child_frame = parent.frame, child.frame
    if parent_frame is not None and child_frame is not None:
        adjust = np.eye(4)
        adjust[2, 3] = spec.offset
        c, s_ = math.cos(spec.angle), math.sin(spec.angle)
        turn = np.eye(4)
        turn[:2, :2] = [[c, -s_], [s_, c]]
        aligned = origins_align(parent, child) != spec.flip
        oppose = np.eye(4) if aligned else np.diag([1.0, -1.0, -1.0, 1.0])
        origin = parent_frame
        anchor = child_frame @ np.linalg.inv(adjust @ turn @ oppose)
    else:
        parent_feature = parent.target.mate_feature()
        child_feature = child.target.mate_feature()
        frame = (
            parent_world @ parent_frame if parent_frame is not None else joint_frame(parent_feature)
        )
        moved = (
            mate_motion(
                parent_feature,
                child_feature,
                flip=spec.flip,
                angle=spec.angle,
                offset=spec.offset,
            )
            @ child_world
        )
        origin = np.linalg.inv(parent_world) @ frame
        anchor = np.linalg.inv(moved) @ frame
    axis = joint_axis(spec.axis_choice, spec.custom_axis, spec.reverse)

    def hint(side: MatePick) -> SnapHint | None:
        if side.part is None:
            return None
        target = side.target
        return SnapHint(part=side.part, face_index=target.face_index, feature=target.feature)

    hints = (hint(parent), hint(child))

    def edit(model: RobotModel) -> UUID:
        sides = [
            link_frame_origin(model, side.link) if side.is_link_origin else side.origin
            for side in (parent, child)
        ]
        joint = edits.add_joint_frames(
            model,
            spec.parent,
            spec.child,
            spec.type,
            origin,
            anchor,
            axis,
            spec.limits,
            spec.name,
            parent_origin=sides[0],
            child_origin=sides[1],
        )
        joint.snap_hint = hints[0]
        joint.child_snap_hint = hints[1]
        return joint.id

    return edit


# -- joint origins ---------------------------------------------------------------------------


def existing_link_frame_origin(model: RobotModel, link_id: UUID) -> UUID | None:
    """A joint origin already at a link's own frame (snapped and adjusted to the identity)."""
    links = [lk for lk in model.links if lk.id == link_id]
    for origin in links[0].joint_origins if links else []:
        if np.allclose(joint_origin_frame(origin), np.eye(4), atol=1e-12):
            return origin.id
    return None


def link_frame_origin(model: RobotModel, link_id: UUID) -> UUID:
    """The joint origin at a link's own frame: one already there, or a new one named after
    the link. Used when a link origin is a joint's side, so the joint links to a joint
    origin like any other, and by Add Joint Origin at Link Frame (issue 16)."""
    found = existing_link_frame_origin(model, link_id)
    return found if found is not None else edits.add_joint_origin(model, link_id, np.eye(4)).id


NOT_A_TREE_SIDE = "pick a link or a joint origin in the tree, or a face in the view"


def tree_side(doc: Document, item_id: UUID) -> MatePick | str:
    """A joint side picked in the project tree (issue 16): a link stands for its link
    origin, a joint origin for its frame. So an empty link, which has no faces and whose
    origin may sit hidden at the world origin, can be jointed without finding it in the
    view."""
    if doc.link(item_id) is not None:
        side = pick_origin(doc, item_id, link=True)
    elif doc.joint_origin(item_id) is not None:
        side = pick_origin(doc, item_id)
    else:
        return NOT_A_TREE_SIDE
    return side if side is not None else NOT_A_TREE_SIDE


def empty_links(model: RobotModel) -> set[UUID]:
    """Links with no parts: their origin is all there is to pick, so the view draws it while
    a joint is being made even with link origins hidden (issue 16)."""
    full = {p.link for p in model.parts}
    return {lk.id for lk in model.links if lk.id not in full}


@dataclass(frozen=True)
class PlannedOrigin:
    """Where a joint origin will go: its link, its frame in the world, and its snap hint."""

    link: UUID
    frame_world: NDArray[np.float64]
    hint: SnapHint


def face_origin(
    doc: Document,
    part_id: UUID,
    face_id: int,
    point: Point,
    target: SnapTarget | None = None,
) -> PlannedOrigin | str:
    """A joint origin snapped from one face pick, like a joint side. ``target`` is the snap
    point the front end highlighted under the cursor, if any (else it is snapped from
    ``point``)."""
    part = doc.part(part_id)
    if part is None or part.link is None or doc.link(part.link) is None:
        return NOT_IN_LINK
    if target is None:
        target = snap_target(doc.faces_world(part_id), face_id, point)
    if target is None:
        return NO_AXIS
    feature = target.mate_feature()
    frame = frame_from_axis(feature.origin, feature.axis)
    hint = SnapHint(part=part.id, face_index=target.face_index, feature=target.feature)
    return PlannedOrigin(part.link, frame, hint)


def is_flat_face(doc: Document, part_id: UUID, face_id: int) -> bool:
    """Whether a face can be one side of a joint origin between faces."""
    info = doc.face_info(part_id, face_id)
    return info is not None and info.kind == SurfaceKind.PLANE and info.direction is not None


def between_faces_origin(
    doc: Document,
    first: tuple[UUID, int, Point],
    second: tuple[UUID, int],
) -> PlannedOrigin | str | None:
    """A joint origin midway between two parallel flat faces of one link: ``first`` is the
    first pick (part, face, point) and ``second`` the opposite face (part, face). Its z axis
    is the first face's normal. ``None`` if the first pick's face is gone."""
    first_part_id, first_face, first_point = first
    first_part = doc.part(first_part_id)
    first_info = doc.face_info(first_part_id, first_face)
    part = doc.part(second[0])
    info = doc.face_info(*second)
    if first_part is None or first_info is None or first_info.direction is None:
        return None
    if part is None or info is None or info.direction is None or part.link is None:
        return "pick flat faces"
    if first_part.link != part.link:
        return "both faces must be on the same link"
    normal = np.asarray(first_info.direction)
    if abs(float(np.dot(normal, np.asarray(info.direction)))) < 0.9995:
        return "the faces are not parallel"
    start = np.asarray(first_point)
    gap = float(np.dot(np.asarray(info.centroid) - start, normal))
    centre = start + 0.5 * gap * normal
    frame = frame_from_axis(centre, normal)
    hint = SnapHint(part=first_part.id, face_index=first_face, feature="between faces")
    return PlannedOrigin(part.link, frame, hint)


def add_joint_origin(doc: Document, planned: PlannedOrigin) -> JointOrigin:
    """Add the joint origin as one undoable edit. Raises ``EditError`` if refused."""
    link_world = doc.world()[planned.link]
    snapped = np.linalg.inv(link_world) @ planned.frame_world
    return doc.execute(
        "Add joint origin",
        lambda m: edits.add_joint_origin(m, planned.link, snapped, hint=planned.hint),
    )
