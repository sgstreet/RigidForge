"""M3 close-out (2026-11-28): the milestone's done definition, end to end and headless.

"Export SDF and USD from the same model, re-import a changed CAD file with a change report,
and generate collision geometry, without losing joint frames or overrides." (URDF/xacro import
left M3 for sgstreet/RigidForge#5.) Gazebo checks run when ``gz`` is installed.
"""

import shutil
from dataclasses import replace
from pathlib import Path

import numpy as np

from rigidforge import collision_cache
from rigidforge.app.document import Document
from rigidforge.app.reimport import ReimportPlan, apply_plan, plan_reimport
from rigidforge.collision_cache import CollisionState
from rigidforge.core import edits
from rigidforge.core.geometry import InertiaTensor
from rigidforge.core.model import (
    CollisionShape,
    Density,
    InertialOverride,
    JointLimits,
    JointType,
    RobotModel,
)
from rigidforge.core.store import FolderStore
from rigidforge.jobs import load_step
from rigidforge.pipeline import ProjectAssets, check_mjcf, check_sdf, check_usd, export_project
from rigidforge.testing.step_fixtures import (
    AssemblyDef,
    FixtureSpec,
    Placement,
    gripper_arm,
    write_step,
)

OVERRIDE = InertialOverride(
    mass=0.4, com=(0.0, 0.0, 0.01), inertia=InertiaTensor(ixx=2e-4, iyy=2e-4, izz=3e-4)
)


def _changed() -> FixtureSpec:
    """The tip resized and moved, finger_1 removed: a CAD edit."""
    base = gripper_arm()
    wrist = base.assembly("wrist")
    comps = tuple(
        replace(c, placement=Placement((125.0, 0.0, 3.0))) if c.name == "tip_1" else c
        for c in wrist.components
        if c.name != "finger_1"
    )
    parts = tuple(replace(p, dims_mm=(14.0,)) if p.name == "tip" else p for p in base.parts)
    return replace(
        base,
        parts=parts,
        assemblies=(AssemblyDef("wrist", comps), base.assembly("gripper_arm")),
    )


def _export(doc: Document, out: Path) -> list[Path]:
    assert doc.store is not None
    result = export_project(
        doc.model,
        ProjectAssets(doc.asset_files, doc.cache_dir),
        out,
        ("urdf", "mjcf", "sdf", "usd"),
        meshes=True,
        mesh_detail="coarse",
        name=doc.store.name,
    )
    xml = out / f"{doc.store.name}.xml"
    sdf = out / f"{doc.store.name}.sdf"
    usd = out / "usd" / f"{doc.store.name}.usda"
    assert check_mjcf(xml) is None
    assert check_usd(usd) is None
    if shutil.which("gz"):
        assert check_sdf(sdf) is None
    return list(result.written)


def test_m3_done_definition(tmp_path: Path) -> None:
    (tmp_path / "cad").mkdir()
    source = write_step(gripper_arm(), tmp_path / "cad" / "gripper.step")
    project = tmp_path / "arm.rforge"
    project.mkdir()
    doc = Document(FolderStore(project))
    doc.add_step(load_step(source), source)

    # a model: two links, a revolute joint, an override, densities and collision shapes
    model = doc.model
    base_parts = [p.id for p in model.parts if p.source.assembly_path == ["base_1"]]
    wrist_parts = [p.id for p in model.parts if p.id not in base_parts]

    def build(m: RobotModel) -> None:
        base = edits.make_link_from_parts(m, base_parts, "base")
        wrist = edits.make_link_from_parts(m, wrist_parts, "wrist")
        at = np.eye(4)
        at[:3, 3] = (0.0, 0.0, 0.018)
        edits.add_joint_frames(
            m,
            base.id,
            wrist.id,
            JointType.REVOLUTE,
            at,
            at,
            limits=JointLimits(lower=-1.5, upper=1.5, effort=2.0, velocity=4.0),
            name="wrist_yaw",
        )
        base.inertial_override = OVERRIDE
        for part in m.parts:
            part.mass = Density(density=1240.0)
            if "tip" in part.source.assembly_path[-1]:
                part.collision_shape = CollisionShape.PIECES
                part.collision_threshold = 0.2

    doc.execute("build", build)
    doc.save_to(FolderStore(project))
    joint_before = doc.model.joints[0].model_copy(deep=True)
    tip_id = next(p.id for p in doc.model.parts if p.source.assembly_path[-1] == "tip_1")

    # SDF and USD (and URDF, MJCF) from the same model, with generated collision geometry
    written = _export(doc, tmp_path / "out1")
    assert {p.suffix for p in written} >= {".urdf", ".xml", ".sdf", ".usda", ".stl"}
    tip = doc.part(tip_id)
    assert tip is not None
    assert collision_cache.status(project / "cache", tip).state is CollisionState.COMPUTED

    # re-import the changed CAD file, with a change report
    changed = write_step(_changed(), tmp_path / "cad" / "gripper-v2.step")
    plan = plan_reimport(doc, doc.model.parts[0].source.asset, load_step(changed), changed)
    assert isinstance(plan, ReimportPlan)
    report = {"/".join(c.old) for c in plan.changed}
    assert report == {"wrist_1/tip_1"} and plan.matching.orphans == [("wrist_1", "finger_1")]
    result = apply_plan(doc, plan, delete={("wrist_1", "finger_1")})
    assert len(result.updated) == 4 and len(result.deleted) == 1

    # nothing lost: joint frames, the override, per-part settings and identities
    after = doc.model
    assert after.joints[0] == joint_before
    assert after.links[0].inertial_override == OVERRIDE
    tip = doc.part(tip_id)
    assert tip is not None and tip.collision_shape is CollisionShape.PIECES
    assert tip.mass == Density(density=1240.0) and tip.link == after.links[1].id
    # the tip's geometry changed, so its pieces are made again on the next export
    assert collision_cache.status(project / "cache", tip).state is not CollisionState.COMPUTED
    doc.save_to(FolderStore(project))
    _export(doc, tmp_path / "out2")
    assert collision_cache.status(project / "cache", tip).state is CollisionState.COMPUTED
