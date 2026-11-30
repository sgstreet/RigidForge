"""CAD re-import (M3 task 5), headless: matching, the change report and applying, on
modified copies of the gripper fixture (the cases of M3 spike 2)."""

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from rigidforge.app.document import Document
from rigidforge.app.reimport import (
    ReimportPlan,
    apply_plan,
    frame_warnings,
    leaf_infos,
    plan_reimport,
)
from rigidforge.core import edits
from rigidforge.core.model import CollisionShape, Density, JointType, RobotModel
from rigidforge.core.reimport import MatchKind, match_leaves, parts_of_asset
from rigidforge.core.store import FolderStore
from rigidforge.core.transforms import matrix_from_pose
from rigidforge.jobs import load_step
from rigidforge.testing.step_fixtures import (
    GREEN,
    AssemblyDef,
    Component,
    FixtureSpec,
    PartDef,
    Placement,
    gripper_arm,
    write_step,
)

BASE = gripper_arm()
WRIST = list(BASE.assembly("wrist").components)


def _with_wrist(
    components: list[Component], parts: tuple[PartDef, ...] | None = None
) -> FixtureSpec:
    wrist = AssemblyDef("wrist", tuple(components))
    return replace(
        BASE, parts=parts or BASE.parts, assemblies=(wrist, BASE.assembly("gripper_arm"))
    )


def _changed() -> FixtureSpec:
    """Tip resized and moved, finger_1 removed, a camera added."""
    comps = [
        replace(c, placement=Placement((125.0, 0.0, 3.0))) if c.name == "tip_1" else c
        for c in WRIST
        if c.name != "finger_1"
    ]
    comps.append(Component("camera_1", "camera", Placement((100.0, 0.0, 15.0))))
    parts = tuple(replace(p, dims_mm=(14.0,)) if p.name == "tip" else p for p in BASE.parts)
    return _with_wrist(comps, (*parts, PartDef("camera", "box", (12.0, 12.0, 8.0), GREEN)))


def _doc(tmp_path: Path) -> tuple[Document, str]:
    """A saved project with the original file: a link of every part, density, and the
    link's geometry turned 90 degrees (a user orientation the re-import must keep)."""
    (tmp_path / "src").mkdir(exist_ok=True)
    original = write_step(BASE, tmp_path / "src" / "gripper.step")
    doc = Document(FolderStore(tmp_path / "p.rforge"))
    (tmp_path / "p.rforge").mkdir()
    doc.add_step(load_step(original), original)
    ids = [p.id for p in doc.model.parts]
    link = doc.execute("link", lambda m: edits.make_link_from_parts(m, ids, "arm").id)
    turn = np.eye(4)
    turn[:3, :3] = [[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]]

    def setup(m: RobotModel) -> None:
        edits.reorient_link_geometry(m, link, turn)
        for part in m.parts:
            part.mass = Density(density=1200.0)
            part.collision_shape = CollisionShape.PIECES

    doc.execute("setup", setup)
    return doc, doc.model.parts[0].source.asset


def _plan(doc: Document, asset: str, spec: FixtureSpec, path: Path) -> ReimportPlan:
    file = write_step(spec, path)
    plan = plan_reimport(doc, asset, load_step(file), file)
    assert isinstance(plan, ReimportPlan)
    return plan


def test_a_changed_file_keeps_ids_settings_and_orientation(tmp_path: Path) -> None:
    doc, asset = _doc(tmp_path)
    before = {tuple(p.source.assembly_path): p for p in doc.model.parts}
    link = before[("wrist_1", "tip_1")].link
    assert link is not None
    offset = doc.link_geometry_offset(link)
    assert offset is not None
    plan = _plan(doc, asset, _changed(), tmp_path / "src" / "gripper-v2.step")
    m = plan.matching
    assert m.orphans == [("wrist_1", "finger_1")] and m.added == [("wrist_1", "camera_1")]
    assert all(how is MatchKind.PATH for _new, how in m.matches.values())
    changed = {c.old: c for c in plan.changed}
    assert set(changed) == {("wrist_1", "tip_1")}  # resized and moved
    tip = changed[("wrist_1", "tip_1")]
    assert tip.volume_change == pytest.approx((14 / 12) ** 3 - 1, rel=1e-6)
    assert tip.moved == pytest.approx(np.hypot(0.005, 0.003), abs=1e-9)

    result = apply_plan(doc, plan)  # orphans kept by default
    assert len(result.updated) == 4 and len(result.added) == 1 and not result.deleted
    after = {p.id: p for p in doc.model.parts}
    for old in before.values():
        part = after[old.id]
        assert part.link == old.link and part.mass == Density(density=1200.0)
        assert part.collision_shape is CollisionShape.PIECES
    kept = after[before[("wrist_1", "finger_1")].id]
    assert kept.source.asset == asset  # an orphan stays on the old file
    moved = after[before[("wrist_1", "tip_1")].id]
    assert moved.source.asset != asset and moved.source.sha256 == plan.new.sha256
    now = doc.link_geometry_offset(link)
    assert now is not None and np.allclose(now, offset, atol=1e-9)
    camera = after[result.added[0]]
    assert camera.link is None and camera.name == "camera"
    assert np.allclose(
        matrix_from_pose(camera.placement), plan.new_infos[("wrist_1", "camera_1")].transform
    )
    doc.undo_stack.undo()
    assert {p.id: p for p in doc.model.parts} == {p.id: p for p in before.values()}


def test_orphans_can_be_deleted_or_remapped(tmp_path: Path) -> None:
    doc, asset = _doc(tmp_path)
    plan = _plan(doc, asset, _changed(), tmp_path / "src" / "v2.step")
    finger = next(
        p.id for p in doc.model.parts if tuple(p.source.assembly_path) == ("wrist_1", "finger_1")
    )
    result = apply_plan(doc, plan, delete={("wrist_1", "finger_1")})
    assert result.deleted == [finger] and doc.part(finger) is None
    doc.undo_stack.undo()
    # remapped onto the new camera leaf: no part is added for it
    result = apply_plan(doc, plan, remaps={("wrist_1", "finger_1"): ("wrist_1", "camera_1")})
    remapped = doc.part(finger)
    assert remapped is not None and remapped.source.assembly_path == ["wrist_1", "camera_1"]
    assert not result.added and not parts_of_asset(doc.model, asset)


def test_renamed_and_rewrapped_files_still_match(tmp_path: Path) -> None:
    doc, asset = _doc(tmp_path)
    renamed = _with_wrist([replace(c, name="tip_A") if c.name == "tip_1" else c for c in WRIST])
    plan = _plan(doc, asset, renamed, tmp_path / "src" / "renamed.step")
    assert plan.matching.matches[("wrist_1", "tip_1")] == (("wrist_1", "tip_A"), MatchKind.SHAPE)
    assert not plan.matching.orphans and not plan.changed
    outer = AssemblyDef("outer", (Component("gripper_arm_1", "gripper_arm"),))
    wrapped = replace(BASE, root="outer", assemblies=(*BASE.assemblies, outer))
    plan = _plan(doc, asset, wrapped, tmp_path / "src" / "wrapped.step")
    hows = {how for _new, how in plan.matching.matches.values()}
    assert hows == {MatchKind.SUFFIX} and not plan.matching.orphans
    assert plan.matching.matches[("wrist_1", "tip_1")][0] == ("gripper_arm_1", "wrist_1", "tip_1")


def test_swapped_identical_parts_are_flagged(tmp_path: Path) -> None:
    doc, asset = _doc(tmp_path)
    swapped = _with_wrist(
        [
            replace(c, name="finger_2")
            if c.name == "finger_1"
            else replace(c, name="finger_1")
            if c.name == "finger_2"
            else c
            for c in WRIST
        ]
    )
    plan = _plan(doc, asset, swapped, tmp_path / "src" / "swapped.step")
    assert plan.matching.swaps == [(("wrist_1", "finger_1"), ("wrist_1", "finger_2"))]
    assert plan.warnings and "swapped" in plan.warnings[0]


def test_a_joint_frame_left_outside_its_link_is_reported(tmp_path: Path) -> None:
    doc, _asset = _doc(tmp_path)
    link = doc.model.links[0].id
    other = doc.execute("other", lambda m: edits.add_link(m).id)
    doc.execute("joint", lambda m: edits.add_joint(m, link, other, JointType.REVOLUTE))
    assert frame_warnings(doc, doc.model, {link}) == []  # the origin sits at the link origin
    far = doc.model.model_copy(deep=True)
    far.joints[0].origin = far.joints[0].origin.model_copy(update={"xyz": (5.0, 0.0, 0.0)})
    warnings = frame_warnings(doc, far, {link})
    assert len(warnings) == 1 and "outside" in warnings[0]


def test_matching_is_pure() -> None:
    infos = leaf_infos(load_step(write_step(BASE, Path(__file__).parent / "_tmp_gripper.step")))
    (Path(__file__).parent / "_tmp_gripper.step").unlink()
    m = match_leaves(list(infos.values()), list(infos.values()))
    assert len(m.matches) == 5 and not m.orphans and not m.added and not m.swaps
