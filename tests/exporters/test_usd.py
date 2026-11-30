"""Tests for the USD exporter (M3 task 3): the composed stage against RigidForge's own model.

Every check reads the files back with ``Usd.Stage.Open`` (the layers composed as a consumer
sees them): link placements against the kinematics, joint frames meeting in the world with X
along the motion axis, masses and principal inertia. The ``isaac`` test opens an exported leg
in Isaac Sim (set ``ISAAC_PATH`` to its folder) and simulates it.
"""

import os
import subprocess
from pathlib import Path
from typing import Any
from uuid import UUID

import numpy as np
import pytest
from pxr import Usd, UsdGeom, UsdPhysics, UsdShade  # pyright: ignore[reportMissingModuleSource]

from rigidforge.core.colour import srgb_to_linear
from rigidforge.core.extensions import Extensions, UsdExtension
from rigidforge.core.geometry import Pose
from rigidforge.core.kinematics import link_world_transforms
from rigidforge.core.model import (
    Joint,
    JointDynamics,
    JointLimits,
    JointType,
    Link,
    LoopConstraint,
    LoopConstraintType,
    RobotModel,
)
from rigidforge.core.transforms import quat_from_rotation, rotation_from_quat, rotation_from_rpy
from rigidforge.exporters.common import MeshRef
from rigidforge.exporters.usd import (
    ISAAC_SIM_BUILD,
    ISAAC_SIM_VERSION,
    UsdExportError,
    export_usd,
)
from rigidforge.physics.inertia import MassProperties, solid_box, solid_cylinder
from rigidforge.pipeline import ProjectAssets

U: Any = Usd
G: Any = UsdGeom
P: Any = UsdPhysics
S: Any = UsdShade


def _model() -> tuple[RobotModel, dict[UUID, MassProperties]]:
    """A tilted revolute joint with a non-identity child anchor, then a prismatic joint."""
    base, arm, tip = Link(name="base"), Link(name="arm link"), Link(name="tip")
    model = RobotModel(
        name="two-dof",
        links=[base, arm, tip],
        joints=[
            Joint(
                name="shoulder",
                type=JointType.REVOLUTE,
                parent=base.id,
                child=arm.id,
                origin=Pose(
                    xyz=(0.1, -0.02, 0.3),
                    quat=quat_from_rotation(rotation_from_rpy(0.3, -0.5, 1.1)),
                ),
                child_anchor=Pose(
                    xyz=(-0.05, 0.01, 0.0),
                    quat=quat_from_rotation(rotation_from_rpy(0.0, 0.2, 0.0)),
                ),
                axis=(0.0, 0.6, 0.8),
                limits=JointLimits(lower=-1.0, upper=2.0, effort=5.0, velocity=3.0),
                dynamics=JointDynamics(damping=0.2, friction=0.05),
                extensions=Extensions(usd=UsdExtension(drive_stiffness=10.0, drive_damping=0.5)),
            ),
            Joint(
                name="slide",
                type=JointType.PRISMATIC,
                parent=arm.id,
                child=tip.id,
                origin=Pose(xyz=(0.2, 0.0, 0.0)),
                axis=(1.0, 0.0, 0.0),
                limits=JointLimits(lower=0.0, upper=0.05, effort=10.0, velocity=1.0),
                dynamics=JointDynamics(damping=4.0),
            ),
        ],
    )
    turned = rotation_from_rpy(0.4, 0.1, -0.7)
    masses = {
        base.id: solid_box(2.0, (0.1, 0.2, 0.3)),
        arm.id: solid_cylinder(0.5, 0.02, 0.2).transformed(turned, (0.1, 0.0, 0.0)),
        tip.id: solid_box(0.1, (0.02, 0.02, 0.02)),
    }
    return model, masses


CUBE = (
    np.array([[x, y, z] for x in (0, 0.01) for y in (0, 0.01) for z in (0, 0.01)], dtype=float),
    np.array(
        [
            [0, 1, 3],
            [0, 3, 2],
            [4, 6, 7],
            [4, 7, 5],
            [0, 4, 5],
            [0, 5, 1],
            [2, 3, 7],
            [2, 7, 6],
            [0, 2, 6],
            [0, 6, 4],
            [1, 5, 7],
            [1, 7, 3],
        ]
    ),
)


def _write(tmp_path: Path, model: RobotModel, masses: dict[UUID, MassProperties], **kw: Any) -> Any:
    out = export_usd(model, masses, kw.get("visuals"), kw.get("collisions"), kw.get("meshes", {}))
    for name, data in out.files.items():
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    stage = U.Stage.Open(str(tmp_path / "usd" / f"{model.name}.usda"))
    assert stage is not None
    return stage


def _matrix(gf: Any) -> np.ndarray:
    """A Gf.Matrix4d (row vectors) as a column-vector 4x4."""
    return np.array([[gf[i][j] for j in range(4)] for i in range(4)]).T


def _schemas(prim: Any) -> set[str]:
    """Applied API schema names as authored (Isaac's own are not registered in usd-core, so
    ``GetAppliedSchemas`` leaves them out)."""
    names: set[str] = set()
    for spec in prim.GetPrimStack():  # every layer's opinion, not only the strongest
        listop = spec.GetInfo("apiSchemas")
        if listop:
            names.update(listop.GetAddedOrExplicitItems())
    return names


def _rot(q: Any) -> np.ndarray:
    return rotation_from_quat((q.GetReal(), *q.GetImaginary()))


def test_links_joints_and_masses_match_the_model(tmp_path: Path) -> None:
    model, masses = _model()
    stage = _write(tmp_path, model, masses)
    robot = "two_dof"
    assert stage.GetDefaultPrim().GetPath() == f"/{robot}"
    assert G.GetStageMetersPerUnit(stage) == 1.0 and G.GetStageUpAxis(stage) == "Z"
    assert P.GetStageKilogramsPerUnit(stage) == 1.0
    assert stage.GetDefaultPrim().GetVariantSet("Physics").GetVariantSelection() == "physx"
    data = stage.GetRootLayer().customLayerData  # the Isaac Sim release it follows (task 1)
    assert data["rigidforge:isaacSimVersion"] == ISAAC_SIM_VERSION == "6.2.0"
    assert data["rigidforge:isaacSimBuild"] == ISAAC_SIM_BUILD
    paths = {
        "base": f"/{robot}/Geometry/base",
        "arm link": f"/{robot}/Geometry/base/arm_link",
        "tip": f"/{robot}/Geometry/base/arm_link/tip",
    }
    arm = stage.GetPrimAtPath(paths["arm link"])
    assert arm.GetDisplayName() == "arm link"
    cache = G.XformCache()
    world = link_world_transforms(model)
    # the exporter re-expresses the arm in its joint frame: compare with that frame
    shoulder = model.joints[0]
    from rigidforge.core.transforms import matrix_from_pose

    expected = {
        "base": world[model.links[0].id],
        "arm link": world[model.links[1].id] @ matrix_from_pose(shoulder.child_anchor),
    }
    for name, want in expected.items():
        got = _matrix(cache.GetLocalToWorldTransform(stage.GetPrimAtPath(paths[name])))
        assert np.allclose(got, want, atol=1e-9), name
    assert stage.GetPrimAtPath(paths["base"]).HasAPI(P.ArticulationRootAPI)

    joint = P.RevoluteJoint(stage.GetPrimAtPath(f"/{robot}/Physics/shoulder"))
    assert joint.GetAxisAttr().Get() == "X"
    assert joint.GetLowerLimitAttr().Get() == pytest.approx(np.degrees(-1.0), rel=1e-6)
    b0 = _matrix(cache.GetLocalToWorldTransform(stage.GetPrimAtPath(paths["base"])))
    b1 = _matrix(cache.GetLocalToWorldTransform(arm))
    f0, f1 = np.eye(4), np.eye(4)
    f0[:3, :3], f0[:3, 3] = _rot(joint.GetLocalRot0Attr().Get()), joint.GetLocalPos0Attr().Get()
    f1[:3, :3], f1[:3, 3] = _rot(joint.GetLocalRot1Attr().Get()), joint.GetLocalPos1Attr().Get()
    w0, w1 = b0 @ f0, b1 @ f1
    assert np.allclose(w0, w1, atol=1e-6)  # both attachments meet (float32 attributes)
    axis = np.array(shoulder.axis) / np.linalg.norm(shoulder.axis)
    assert np.allclose(w0[:3, 0], b1[:3, :3] @ axis, atol=1e-6)  # X is the motion axis
    drive = P.DriveAPI(joint.GetPrim(), "angular")
    assert drive.GetMaxForceAttr().Get() == 5.0 and drive.GetStiffnessAttr().Get() == 10.0
    slide = P.PrismaticJoint(stage.GetPrimAtPath(f"/{robot}/Physics/slide"))
    assert slide.GetUpperLimitAttr().Get() == pytest.approx(0.05)
    root_joint = P.FixedJoint(stage.GetPrimAtPath(f"/{robot}/Physics/root_joint"))
    assert root_joint.GetBody1Rel().GetTargets() == [paths["base"]]

    arm_mass = P.MassAPI(arm)
    props = masses[model.links[1].id]
    assert arm_mass.GetMassAttr().Get() == pytest.approx(props.mass)
    moments = np.array(arm_mass.GetDiagonalInertiaAttr().Get())
    axes = _rot(arm_mass.GetPrincipalAxesAttr().Get())
    # the arm's inertia, re-expressed in the joint frame as the exporter does
    anchor = rotation_from_quat(shoulder.child_anchor.quat)
    tensor = anchor.T @ props.inertia @ anchor
    assert np.allclose(axes @ np.diag(moments) @ axes.T, tensor, rtol=1e-5, atol=1e-12)


def test_meshes_collisions_and_loops(tmp_path: Path) -> None:
    model, masses = _model()
    base, _arm, tip = model.links
    model.loop_constraints.append(
        LoopConstraint(name="loop", type=LoopConstraintType.CONNECT, link_a=base.id, link_b=tip.id)
    )
    visual = MeshRef("meshes/cube.stl", Pose(xyz=(0.0, 0.0, 0.01)), rgba=(0.5, 0.25, 0.0, 1.0))
    hull = MeshRef("meshes/hull-0.stl", convex=True)
    stage = _write(
        tmp_path,
        model,
        masses,
        visuals={base.id: [visual]},
        collisions={base.id: [MeshRef("meshes/cube.stl"), hull]},
        meshes={"meshes/cube.stl": CUBE, "meshes/hull-0.stl": CUBE},
    )
    root = "/two_dof/Geometry/base"
    mesh = G.Mesh(stage.GetPrimAtPath(f"{root}/visuals/visual_0/mesh"))
    assert len(mesh.GetPointsAttr().Get()) == 8
    linear = srgb_to_linear((0.5, 0.25, 0.0))
    assert tuple(mesh.GetDisplayColorAttr().Get()[0]) == pytest.approx(linear, rel=1e-6)
    # a UsdPreviewSurface material with that colour, bound to the visual
    bound = S.MaterialBindingAPI(mesh.GetPrim()).ComputeBoundMaterial()[0]
    assert bound.GetPath() == "/two_dof/Looks/material_0"
    assert tuple(bound.GetInput("diffuseColor").Get()) == pytest.approx(linear, rel=1e-6)
    shader = S.Shader(stage.GetPrimAtPath("/two_dof/Looks/material_0/PreviewSurface"))
    assert shader.GetIdAttr().Get() == "UsdPreviewSurface"
    assert shader.GetInput("roughness").GetValueProducingAttributes()[0].Get() == 0.5
    col = stage.GetPrimAtPath(f"{root}/collisions/collision_1/mesh")
    assert col.HasAPI(P.CollisionAPI) and G.Imageable(col).GetPurposeAttr().Get() == "guide"
    assert P.MeshCollisionAPI(col).GetApproximationAttr().Get() == "convexHull"
    mesh_col = stage.GetPrimAtPath(f"{root}/collisions/collision_0/mesh")
    assert P.MeshCollisionAPI(mesh_col).GetApproximationAttr().Get() == "convexDecomposition"
    loop = P.SphericalJoint(stage.GetPrimAtPath("/two_dof/Physics/loop"))
    assert loop.GetExcludeFromArticulationAttr().Get() is True


def test_deterministic_and_errors(tmp_path: Path) -> None:
    model, masses = _model()
    a = export_usd(model, masses, None, None, {}).files
    assert a == export_usd(model, masses, None, None, {}).files
    assert sorted(a) == [
        "usd/payloads/Physics/physics.usda",
        "usd/payloads/Physics/physx.usda",
        "usd/payloads/base.usda",
        "usd/payloads/geometries.usda",
        "usd/payloads/materials.usda",
        "usd/payloads/robot.usda",
        "usd/two-dof.usda",
    ]
    with pytest.raises(UsdExportError, match="no mass properties"):
        export_usd(
            model, {k: v for k, v in masses.items() if k != model.links[0].id}, None, None, {}
        )
    with pytest.raises(UsdExportError, match="no mesh data"):
        export_usd(model, masses, {model.links[0].id: [MeshRef("x.stl")]}, None, {})


@pytest.mark.isaac
def test_the_leg_simulates_in_isaac_sim(tmp_path: Path) -> None:
    """Export the hexapod leg and let it fall under gravity in Isaac Sim (PhysX, headless)."""
    from rigidforge.pipeline import check_usd, export_project
    from rigidforge.testing.hexapod_leg import build_leg

    isaac = os.environ.get("ISAAC_PATH")
    if not isaac:
        pytest.skip("set ISAAC_PATH to Isaac Sim's folder")
    build = build_leg(tmp_path / "leg.rforge")
    result = export_project(
        build.model, ProjectAssets.folder(build.project), tmp_path / "out", ("usd",), meshes=True
    )
    entry = next(p for p in result.written if p.suffix == ".usda" and p.parent.name == "usd")
    assert check_usd(entry) is None
    script = tmp_path / "simulate.py"
    script.write_text(
        "import sys, math\n"
        "from isaacsim import SimulationApp\n"
        "app = SimulationApp({'headless': True})\n"
        "import omni.usd\n"
        "from pxr import UsdPhysics, Gf\n"
        "from isaacsim.core.api import World\n"
        "from isaacsim.core.prims import Articulation\n"
        "omni.usd.get_context().open_stage(sys.argv[1]); app.update()\n"
        "stage = omni.usd.get_context().get_stage()\n"
        "roots = [str(p.GetPath()) for p in stage.Traverse()"
        " if p.HasAPI(UsdPhysics.ArticulationRootAPI)]\n"
        "UsdPhysics.Scene.Define(stage, '/physicsScene')"
        ".CreateGravityDirectionAttr(Gf.Vec3f(0, 0, -1))\n"
        "world = World(stage_units_in_meters=1.0)\n"
        "art = Articulation(roots[0]); world.reset()\n"
        "print('DOF', ','.join(art.dof_names))\n"
        "for _ in range(60): world.step(render=False)\n"
        "q = art.get_joint_positions().flatten()\n"
        "print('FINITE', all(math.isfinite(float(v)) for v in q))\n"
        "app.close()\n"
    )
    done = subprocess.run(
        [str(Path(isaac) / "python.sh"), str(script), str(entry)],
        capture_output=True,
        text=True,
        timeout=600,
    )
    lines = done.stdout.splitlines()
    assert "DOF coxa_yaw,femur_pitch,tibia_pitch" in lines, done.stdout[-2000:]
    assert "FINITE True" in lines


def test_isaac_robot_schema_and_joint_dynamics(tmp_path: Path) -> None:
    """Isaac 6.2 conventions: the robot schema layer, Newton joint data in the physics layer,
    PhysX joint data in the PhysX layer."""
    model, masses = _model()
    stage = _write(tmp_path, model, masses)
    robot = stage.GetPrimAtPath("/two_dof")
    assert "IsaacRobotAPI" in _schemas(robot)
    joints = [str(p) for p in robot.GetRelationship("isaac:physics:robotJoints").GetTargets()]
    assert joints == [
        "/two_dof/Physics/root_joint",
        "/two_dof/Physics/shoulder",
        "/two_dof/Physics/slide",
    ]
    links = robot.GetRelationship("isaac:physics:robotLinks").GetTargets()
    assert len(links) == 3 and robot.GetAttribute("isaac:robotType").Get() == "Default"
    assert "IsaacLinkAPI" in _schemas(stage.GetPrimAtPath(str(links[1])))
    shoulder = stage.GetPrimAtPath("/two_dof/Physics/shoulder")
    assert {"IsaacJointAPI", "NewtonJointAPI", "PhysxJointAPI"} <= _schemas(shoulder)
    assert shoulder.GetAttribute("newton:velocityLimit").Get() == pytest.approx(np.degrees(3.0))
    assert shoulder.GetAttribute("newton:damping").Get() == pytest.approx(0.2 * np.pi / 180)
    assert shoulder.GetAttribute("newton:friction").Get() == pytest.approx(0.05)
    assert shoulder.GetAttribute("physxJoint:maxJointVelocity").Get() == pytest.approx(
        np.degrees(3.0)
    )
    assert shoulder.GetAttribute("physxJoint:jointFriction").Get() == pytest.approx(0.05)
    # the USD tuning wins over joint damping on the drive; without it, damping per degree
    assert P.DriveAPI(shoulder, "angular").GetDampingAttr().Get() == 0.5
    slide = stage.GetPrimAtPath("/two_dof/Physics/slide")
    assert P.DriveAPI(slide, "linear").GetDampingAttr().Get() == 4.0  # per metre
    assert slide.GetAttribute("physxJoint:maxJointVelocity").Get() == pytest.approx(1.0)
    # the PhysX attributes live in the PhysX layer only
    physics_only = U.Stage.Open(str(tmp_path / "usd" / "payloads" / "Physics" / "physics.usda"))
    assert not physics_only.GetPrimAtPath("/two_dof/Physics/shoulder").HasAttribute(
        "physxJoint:maxJointVelocity"
    )
