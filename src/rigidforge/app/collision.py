"""Collision shapes in the app (M3 task 4): labels, state text, edits and display data.

A part's collision shape (``Part.collision_shape``: mesh, one convex hull, or coacd's convex
pieces) is model data, edited through undoable steps. Hulls and pieces are derived data in
the project's collision cache (``rigidforge.collision_cache``), computed in a worker by
``jobs.compute_collision_shapes`` or by an export. This module only reads that cache.
"""

from collections.abc import Callable, Sequence
from pathlib import Path
from uuid import UUID

import numpy as np
from numpy.typing import NDArray

from rigidforge import collision_cache
from rigidforge.collision_cache import CollisionState
from rigidforge.core import edits
from rigidforge.core.model import CollisionShape, Part, RobotModel

SHAPE_LABELS: dict[CollisionShape, str] = {
    CollisionShape.MESH: "Mesh",
    CollisionShape.HULL: "Convex hull",
    CollisionShape.PIECES: "Convex pieces",
}
SHAPE_TIPS: dict[CollisionShape, str] = {
    CollisionShape.MESH: "The part's own triangles: exact, but slow to collide in most simulators",
    CollisionShape.HULL: "One convex hull around the part: fast, but fills holes and hollows",
    CollisionShape.PIECES: (
        "Convex pieces from coacd's decomposition: follows the shape, and can take a while "
        "to compute"
    ),
}
THRESHOLD_TIP = "coacd's concavity threshold: lower follows hollows more closely, with more pieces"

type Edit = Callable[[RobotModel], None]
type Pieces = list[tuple[NDArray[np.float64], NDArray[np.int64]]]


def set_shape(part_ids: Sequence[UUID], shape: CollisionShape) -> Edit:
    def edit(model: RobotModel) -> None:
        for part_id in part_ids:
            edits.set_fields(model, part_id, collision_shape=shape)

    return edit


def set_threshold(part_ids: Sequence[UUID], threshold: float) -> Edit:
    def edit(model: RobotModel) -> None:
        for part_id in part_ids:
            edits.set_fields(model, part_id, collision_threshold=threshold)

    return edit


def to_compute(project: Path | None, parts: Sequence[Part]) -> list[UUID]:
    """Parts whose hull or pieces are missing or out of date (not mesh parts)."""
    return [
        p.id
        for p in parts
        if p.collision
        and collision_cache.status(project, p).state
        in (CollisionState.NOT_COMPUTED, CollisionState.OUT_OF_DATE)
    ]


def summary(project: Path | None, parts: Sequence[Part]) -> str:
    """One line for the property panel: what state these parts' collision shapes are in."""
    shaped = [p for p in parts if p.collision and p.collision_shape is not CollisionShape.MESH]
    if not shaped:
        return "Uses the mesh: nothing to compute" if any(p.collision for p in parts) else ""
    states = [collision_cache.status(project, p) for p in shaped]
    computed = [s for s in states if s.state is CollisionState.COMPUTED]
    out_of_date = sum(1 for s in states if s.state is CollisionState.OUT_OF_DATE)
    missing = len(states) - len(computed) - out_of_date
    if len(shaped) == 1:
        state = states[0]
        if state.state is CollisionState.COMPUTED:
            return f"Computed: {state.pieces} piece{'s' * (state.pieces != 1)}"
        if state.state is CollisionState.OUT_OF_DATE:
            return "Out of date: the shape or settings changed since it was computed"
        return "Not computed yet (exporting computes it too)"
    parts_text: list[str] = []
    if computed:
        pieces = sum(s.pieces for s in computed)
        parts_text.append(f"{len(computed)} computed ({pieces} piece{'s' * (pieces != 1)})")
    if out_of_date:
        parts_text.append(f"{out_of_date} out of date")
    if missing:
        parts_text.append(f"{missing} not computed yet")
    return ", ".join(parts_text)


def display_pieces(project: Path | None, parts: Sequence[Part]) -> dict[UUID, Pieces]:
    """The computed hulls or pieces of these parts, for drawing (parts frames, metres)."""
    if project is None:
        return {}
    shown: dict[UUID, Pieces] = {}
    for part in parts:
        if not part.collision or part.collision_shape is CollisionShape.MESH:
            continue
        pieces = collision_cache.load(project, collision_cache.signature(part))
        if pieces is not None:
            shown[part.id] = [(p.vertices, p.triangles) for p in pieces]
    return shown
