"""CAD re-import (M3 task 5): match a changed file's parts to the model's, report, apply.

Rules (design doc section 7, "Re-import of CAD objects", confirmed by the user on
2026-11-28; matching order from M3 spike 2, section 6 item 15):

1. A part's identity in its file is its instance path (``PartSource.assembly_path``), never
   the XCAF key or the file hash (an unchanged re-export changes the hash).
2. Match by exact path; then, for files whose root changed (a part file re-imported from an
   assembly, or the reverse), by the longest common path suffix with the same product name;
   then by shape (volume and principal moments, which ignore placement), the nearest CoM
   breaking ties between identical parts. Anything left is an orphan (old) or new (added).
3. Matched parts keep their ID, link, mass source, overrides, collision and export settings;
   their source points at the new file and their placement follows the leaf's change in the
   file (any orientation the user gave the link's geometry is kept).
4. Nothing is deleted silently: orphans are kept, deleted or remapped by the user's choice,
   and new leaves become unassigned parts.

Joint frames are numeric and authoritative, so they never move; the change report warns when
one no longer lies on its link's geometry. Everything here is pure: geometry comes in as
``LeafInfo`` (from the loaded old and new files) and the model is edited in place by
``apply_reimport`` inside an undoable step.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from uuid import UUID

import numpy as np
from numpy.typing import NDArray

from rigidforge.core.edits import remove_parts
from rigidforge.core.model import Part, PartSource, RobotModel, SourceKind
from rigidforge.core.transforms import matrix_from_pose, pose_from_matrix

type LeafPath = tuple[str, ...]
VOLUME_RTOL = 1e-6
MOMENTS_RTOL = 1e-4
MOVE_TOL = 1e-9
"""Metres (and radians): a leaf placement that changed by less is unchanged."""


class MatchKind(StrEnum):
    PATH = "path"
    SUFFIX = "path suffix and name"
    SHAPE = "shape"
    CHOSEN = "your choice"


@dataclass(frozen=True)
class LeafInfo:
    """One placed leaf of a file: what matching and the change report need."""

    path: LeafPath
    product: str
    volume: float
    """Unit-density volume, m³ (0 when the product has no solid)."""
    moments: NDArray[np.float64]
    """Sorted principal moments of the unit-density inertia: shape, not placement."""
    com: NDArray[np.float64]
    """Centre of mass in the file's root frame, metres."""
    transform: NDArray[np.float64]
    """The leaf's placement in the file's root frame, 4x4 in metres."""


@dataclass
class Matching:
    matches: dict[LeafPath, tuple[LeafPath, MatchKind]] = field(
        default_factory=dict[LeafPath, tuple[LeafPath, MatchKind]]
    )
    """Old leaf path to new leaf path and how it was found."""
    orphans: list[LeafPath] = field(default_factory=list[LeafPath])
    """Old leaves with no match: the user keeps, deletes or remaps their parts."""
    added: list[LeafPath] = field(default_factory=list[LeafPath])
    """New leaves no old one matched: they become unassigned parts."""
    swaps: list[tuple[LeafPath, LeafPath]] = field(default_factory=list[tuple[LeafPath, LeafPath]])
    """Pairs of identical old leaves that seem to have swapped places (path matching cannot
    tell; the report flags them)."""


def same_shape(a: LeafInfo, b: LeafInfo) -> bool:
    if a.volume <= 0.0 or b.volume <= 0.0:
        return False
    if abs(a.volume - b.volume) > VOLUME_RTOL * max(a.volume, b.volume):
        return False
    return bool(np.allclose(a.moments, b.moments, rtol=MOMENTS_RTOL, atol=0.0))


def _suffix(a: LeafPath, b: LeafPath) -> int:
    n = 0
    while n < min(len(a), len(b)) and a[-1 - n] == b[-1 - n]:
        n += 1
    return n


def _moved(a: NDArray[np.float64], b: NDArray[np.float64]) -> bool:
    return not np.allclose(a, b, atol=MOVE_TOL, rtol=0.0)


def match_leaves(old: Sequence[LeafInfo], new: Sequence[LeafInfo]) -> Matching:
    """Match the old file's leaves to the new file's, in the rules' order."""
    result = Matching()
    free = {leaf.path: leaf for leaf in new}
    left: list[LeafInfo] = []
    for leaf in old:  # 1. exact path
        if leaf.path in free:
            result.matches[leaf.path] = (leaf.path, MatchKind.PATH)
            del free[leaf.path]
        else:
            left.append(leaf)
    still: list[LeafInfo] = []
    for leaf in left:  # 2. longest common path suffix with the same product name
        scored = [
            (_suffix(leaf.path, path), path)
            for path, other in free.items()
            if other.product == leaf.product
        ]
        scored = [s for s in scored if s[0] > 0]
        best = max((s for s, _ in scored), default=0)
        top = [path for s, path in scored if s == best]
        if len(top) == 1:
            result.matches[leaf.path] = (top[0], MatchKind.SUFFIX)
            del free[top[0]]
        else:
            still.append(leaf)
    for leaf in still:  # 3. shape, nearest CoM between identical parts
        candidates = [path for path, other in free.items() if same_shape(leaf, other)]
        if not candidates:
            result.orphans.append(leaf.path)
            continue
        path = min(candidates, key=lambda p: float(np.linalg.norm(free[p].com - leaf.com)))
        result.matches[leaf.path] = (path, MatchKind.SHAPE)
        del free[path]
    result.added = list(free)
    old_by_path = {leaf.path: leaf for leaf in old}
    new_by_path = {leaf.path: leaf for leaf in new}
    for a, (a_new, _how) in result.matches.items():
        for b in old_by_path:
            if b <= a or b not in result.matches:
                continue
            x, y = old_by_path[a], old_by_path[b]
            if not same_shape(x, y):
                continue
            moved_a = new_by_path[a_new].transform
            if _moved(x.transform, moved_a) and not _moved(y.transform, moved_a):
                result.swaps.append((a, b))
    return result


# --- Change report -------------------------------------------------------------------------


@dataclass(frozen=True)
class LeafChange:
    old: LeafPath
    new: LeafPath
    how: MatchKind
    volume_change: float
    """Relative: (new - old) / old, 0 for unchanged."""
    com_shift: float
    """Metres, in the file's root frame."""
    moved: float
    """How far the leaf's placement moved, metres."""
    turned: float
    """How far it turned, radians."""

    @property
    def changed(self) -> bool:
        return (
            abs(self.volume_change) > VOLUME_RTOL
            or self.com_shift > MOVE_TOL
            or self.moved > MOVE_TOL
            or self.turned > MOVE_TOL
        )


def leaf_changes(
    old: Mapping[LeafPath, LeafInfo], new: Mapping[LeafPath, LeafInfo], matching: Matching
) -> list[LeafChange]:
    changes: list[LeafChange] = []
    for path, (new_path, how) in matching.matches.items():
        a, b = old[path], new[new_path]
        relative = (b.volume - a.volume) / a.volume if a.volume > 0.0 else 0.0
        delta = np.linalg.inv(a.transform) @ b.transform
        cos = float(np.clip((np.trace(delta[:3, :3]) - 1.0) / 2.0, -1.0, 1.0))
        changes.append(
            LeafChange(
                path,
                new_path,
                how,
                relative,
                float(np.linalg.norm(b.com - a.com)),
                float(np.linalg.norm(b.transform[:3, 3] - a.transform[:3, 3])),
                float(np.arccos(cos)),
            )
        )
    return changes


# --- Applying --------------------------------------------------------------------------------


@dataclass(frozen=True)
class NewSource:
    """The re-imported file as the model will reference it."""

    asset: str
    sha256: str
    scale_to_si: float
    original_path: str | None
    names: Mapping[LeafPath, str]
    """Each new leaf's product name (for parts added from it)."""


@dataclass
class ReimportResult:
    updated: list[UUID] = field(default_factory=list[UUID])
    added: list[UUID] = field(default_factory=list[UUID])
    deleted: list[UUID] = field(default_factory=list[UUID])
    kept_orphans: list[UUID] = field(default_factory=list[UUID])


def parts_of_asset(model: RobotModel, asset: str) -> list[Part]:
    return [p for p in model.parts if p.source.kind is SourceKind.STEP and p.source.asset == asset]


def apply_reimport(
    model: RobotModel,
    old_asset: str,
    source: NewSource,
    old: Mapping[LeafPath, LeafInfo],
    new: Mapping[LeafPath, LeafInfo],
    mapping: Mapping[LeafPath, LeafPath],
    delete: Iterable[LeafPath] = (),
) -> ReimportResult:
    """Point the old file's parts at the new file (in place; run inside an undoable step).

    ``mapping`` takes old leaf paths to new ones: the matching plus the user's remaps.
    Parts of old leaves in ``delete`` are removed; other unmapped old leaves keep their parts
    on the old file (orphans; the old asset stays while they use it). New leaves no old one
    maps to become unassigned parts.
    """
    result = ReimportResult()
    doomed = set(delete)
    for part in parts_of_asset(model, old_asset):
        path = tuple(part.source.assembly_path)
        if path in doomed:
            result.deleted.append(part.id)
            continue
        target = mapping.get(path)
        if target is None:
            result.kept_orphans.append(part.id)
            continue
        change = np.linalg.inv(old[path].transform) @ new[target].transform
        part.placement = pose_from_matrix(matrix_from_pose(part.placement) @ change)
        part.source = PartSource(
            kind=SourceKind.STEP,
            asset=source.asset,
            sha256=source.sha256,
            scale_to_si=source.scale_to_si,
            assembly_path=list(target),
            original_path=source.original_path,
        )
        result.updated.append(part.id)
    if result.deleted:
        remove_parts(model, result.deleted)
    used = set(mapping.values())
    for path, leaf in new.items():
        if path in used:
            continue
        part = Part(
            name=source.names.get(path, path[-1] if path else "part"),
            source=PartSource(
                kind=SourceKind.STEP,
                asset=source.asset,
                sha256=source.sha256,
                scale_to_si=source.scale_to_si,
                assembly_path=list(path),
                original_path=source.original_path,
            ),
            placement=pose_from_matrix(leaf.transform),
        )
        model.parts.append(part)
        result.added.append(part.id)
    return result
