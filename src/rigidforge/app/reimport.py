"""CAD re-import in the app (M3 task 5): plan from two loaded files, report, apply undoably.

A re-import replaces one source file: every part from it (``core.reimport.parts_of_asset``).
The new file is loaded in a worker like an import (``jobs.load_step``); this module then
matches it against the old file's loaded geometry (``core.reimport.match_leaves``), builds the
change report, and applies the user's choices as one undoable step. The old asset stays in
``assets/`` while kept orphans or the undo history use it (saving removes unused assets).
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID

import numpy as np
from numpy.typing import NDArray

from rigidforge.app.document import Document
from rigidforge.core.model import RobotModel, SourceKind
from rigidforge.core.project import add_asset, asset_name
from rigidforge.core.reimport import (
    LeafChange,
    LeafInfo,
    LeafPath,
    Matching,
    NewSource,
    ReimportResult,
    apply_reimport,
    leaf_changes,
    match_leaves,
    parts_of_asset,
)
from rigidforge.core.transforms import matrix_from_pose
from rigidforge.jobs import LoadedStep

FRAME_MARGIN = 1e-3
"""Metres: a joint frame this far outside its link's geometry box is still "on" it."""


def leaf_infos(loaded: LoadedStep) -> dict[LeafPath, LeafInfo]:
    """Each placed leaf of a loaded file, as matching sees it."""
    infos: dict[LeafPath, LeafInfo] = {}
    for leaf in loaded.leaves:
        product = loaded.product_of(leaf)
        transform = np.asarray(leaf.transform, dtype=np.float64)
        unit = product.unit
        if unit is None:
            volume, moments, com = 0.0, np.zeros(3), transform[:3, 3].copy()
        else:
            volume = float(unit.volume)
            moments = np.sort(np.linalg.eigvalsh(np.asarray(unit.inertia, dtype=np.float64)))
            com = (transform @ np.append(np.asarray(unit.com, dtype=np.float64), 1.0))[:3]
        infos[tuple(leaf.path)] = LeafInfo(
            tuple(leaf.path), product.name, volume, moments, com, transform
        )
    return infos


@dataclass
class ReimportPlan:
    """Everything the report dialog shows and ``apply`` needs."""

    old_asset: str
    old_sha: str
    new_path: Path
    new: LoadedStep
    old_infos: dict[LeafPath, LeafInfo]
    new_infos: dict[LeafPath, LeafInfo]
    matching: Matching
    changes: list[LeafChange]
    parts: int
    """How many parts use the old file."""
    warnings: list[str] = field(default_factory=list[str])

    @property
    def changed(self) -> list[LeafChange]:
        return [c for c in self.changes if c.changed]

    def names(self) -> dict[LeafPath, str]:
        return {path: info.product for path, info in self.new_infos.items()}


def plan_reimport(
    doc: Document, old_asset: str, new: LoadedStep, new_path: Path
) -> ReimportPlan | str:
    """Match a newly loaded file against the parts of ``old_asset``. Returns the plan, or a
    sentence saying why it cannot be made."""
    parts = parts_of_asset(doc.model, old_asset)
    if not parts:
        return f"No part uses {old_asset}."
    old_sha = parts[0].source.sha256
    old = doc.geometry.get(old_sha)
    if old is None:
        return f"The geometry of {old_asset} is not loaded yet; wait for it, then try again."
    old_infos, new_infos = leaf_infos(old), leaf_infos(new)
    matching = match_leaves(list(old_infos.values()), list(new_infos.values()))
    plan = ReimportPlan(
        old_asset,
        old_sha,
        new_path,
        new,
        old_infos,
        new_infos,
        matching,
        leaf_changes(old_infos, new_infos, matching),
        len(parts),
    )
    for a, b in matching.swaps:
        plan.warnings.append(
            f"{'/'.join(a)} and {'/'.join(b)} are identical and seem to have swapped places; "
            "check the parts and joints on them after re-importing."
        )
    return plan


def _link_boxes(
    doc: Document, model: RobotModel
) -> dict[object, tuple[NDArray[np.float64], NDArray[np.float64]]]:
    """Each link's geometry box in its own frame, from the loaded meshes."""
    boxes: dict[object, tuple[NDArray[np.float64], NDArray[np.float64]]] = {}
    for part in model.parts:
        if part.link is None:
            continue
        loaded = doc.geometry.get(part.source.sha256)
        leaf = loaded.leaf_at(part.source.assembly_path) if loaded is not None else None
        if loaded is None or leaf is None:
            continue
        points = loaded.product_of(leaf).mesh.points
        if points.size == 0:
            continue
        m = matrix_from_pose(part.placement)
        placed = points @ m[:3, :3].T + m[:3, 3]
        low, high = placed.min(axis=0), placed.max(axis=0)
        if part.link in boxes:
            a, b = boxes[part.link]
            low, high = np.minimum(a, low), np.maximum(b, high)
        boxes[part.link] = (low, high)
    return boxes


def frame_warnings(doc: Document, model: RobotModel, links: set[object]) -> list[str]:
    """Joints on ``links`` whose frame no longer lies on its link's geometry (the part
    probably moved in CAD; the numeric frame was kept)."""
    boxes = _link_boxes(doc, model)
    names = {link.id: link.name for link in model.links}
    out: list[str] = []
    for joint in model.joints:
        for link, pose, end in (
            (joint.parent, joint.origin, "origin"),
            (joint.child, joint.child_anchor, "child anchor"),
        ):
            if link not in links or link not in boxes:
                continue
            low, high = boxes[link]
            point = np.asarray(pose.xyz, dtype=np.float64)
            if np.any(point < low - FRAME_MARGIN) or np.any(point > high + FRAME_MARGIN):
                out.append(
                    f"Joint {joint.name}: its {end} now lies outside {names[link]}'s geometry "
                    "(the part probably moved in CAD; the joint kept its numbers)."
                )
    return out


def apply_plan(
    doc: Document,
    plan: ReimportPlan,
    remaps: Mapping[LeafPath, LeafPath] | None = None,
    delete: set[LeafPath] | None = None,
) -> ReimportResult:
    """Apply a plan with the user's choices for its orphans (remap to an unmatched new leaf,
    or delete their parts; the rest are kept on the old file), as one undoable step."""
    new = plan.new
    if doc.project_dir is not None and not doc.read_only:
        asset, digest = add_asset(doc.project_dir, plan.new_path)
    else:
        digest = new.sha256
        asset = asset_name(plan.new_path, digest)
        doc.pending_assets[asset] = plan.new_path
    doc.geometry[digest] = new
    mapping = {old: new_path for old, (new_path, _how) in plan.matching.matches.items()}
    mapping.update(remaps or {})
    source = NewSource(asset, digest, new.scale_to_si, str(plan.new_path.resolve()), plan.names())
    holder: list[ReimportResult] = []

    def edit(model: RobotModel) -> None:
        holder.append(
            apply_reimport(
                model,
                plan.old_asset,
                source,
                plan.old_infos,
                plan.new_infos,
                mapping,
                delete or set(),
            )
        )

    doc.execute(f"Re-import {plan.new_path.name}", edit)
    return holder[-1]


def selected_asset(doc: Document, ids: Iterable[UUID]) -> str | None:
    """The one STEP file the selection's parts come from (links and link groups stand for
    their parts), or ``None`` when there is none or more than one."""
    assets: set[str] = set()
    for item_id in doc.expand_groups(ids):
        part = doc.part(item_id)
        parts = [part] if part is not None else doc.parts_of_link(item_id)
        assets.update(p.source.asset for p in parts if p.source.kind is SourceKind.STEP)
    return next(iter(assets)) if len(assets) == 1 else None


def original_file(doc: Document, asset: str) -> Path | None:
    """Where the asset's parts were imported from (the file Refresh re-reads)."""
    for part in parts_of_asset(doc.model, asset):
        if part.source.original_path:
            return Path(part.source.original_path)
    return None


def plan_text(plan: ReimportPlan) -> str:
    """The report's summary paragraph."""
    m = plan.matching
    hows: dict[str, int] = {}
    for _new, how in m.matches.values():
        hows[str(how)] = hows.get(str(how), 0) + 1
    by = ", ".join(f"{n} by {how}" for how, n in hows.items())
    lines = [
        f"{plan.parts} part{'s' * (plan.parts != 1)} use {plan.old_asset}. "
        f"{len(m.matches)} of the file's {len(plan.old_infos)} pieces matched ({by or 'none'}); "
        f"{len(plan.changed)} changed shape or place.",
    ]
    if m.orphans:
        lines.append(f"{len(m.orphans)} are gone from the new file: choose what happens to them.")
    if m.added:
        lines.append(f"{len(m.added)} new pieces become unassigned parts.")
    lines.append(
        "Links, joints, masses, overrides and collision settings are kept; joint frames keep "
        "their numbers."
    )
    return " ".join(lines)
