# pyright: basic, reportAttributeAccessIssue=false
# usd-core ships no type stubs and its compiled modules hide their attributes from pyright,
# so this module is checked in basic mode without attribute checks.
"""USD exporter for Isaac Sim (M3 task 3): a layered asset package, generated directly from
the model (never from URDF or another format).

Layout (Isaac Sim 6.x asset structure as its own URDF importer writes it, checked in the
installed 6.2.0-rc.14 by M3 spike 1, design doc section 6 item 14; Isaac Sim 6.2 is the target,
pinned as ``ISAAC_SIM_VERSION`` by M3 task 1 and written into the entry layer's
``customLayerData``)::

    usd/<name>.usda                  entry: units, default prim, Physics variant set
    usd/payloads/base.usda           structure: nested link Xforms, visual and collision prims
    usd/payloads/geometries.usda     meshes, one per distinct mesh file, shared by reference
    usd/payloads/Physics/physics.usda   UsdPhysics only: bodies, masses, joints
    usd/payloads/Physics/physx.usda     sublayers physics.usda (PhysX tuning goes here)

The entry's ``Physics`` variants are ``none``, ``physics`` and ``physx`` (selected). Isaac's
MuJoCo and Newton variants are not written: they were not exercised in spike 1.

Mapping:

* links nest under ``/<robot>/Geometry`` along the kinematic tree, each placed at its joint
  frame at zero (the shared ``to_joint_frames`` makes each child anchor the identity first);
* every link is a rigid body with ``physics:mass``, ``physics:centerOfMass`` and the inertia
  as principal moments (``physics:diagonalInertia``) and axes (``physics:principalAxes``);
  the root link is the articulation root and is fixed to the world by ``root_joint``;
* UsdPhysics joints have a token axis (X, Y or Z), so each joint frame is turned to put its X
  axis on the motion axis (``localRot0``/``localRot1``); revolute limits are in degrees,
  prismatic ones in metres; a continuous joint is a revolute joint without limits; effort is
  the drive's ``maxForce``, with ``extensions.usd`` stiffness and damping;
* collision meshes have ``PhysicsCollisionAPI`` and ``purpose = guide``; convex hulls and
  coacd pieces are used as they are (``convexHull``), a part's own mesh is decomposed by the
  simulator (``convexDecomposition``);
* loop constraints become spherical (connect) or fixed (weld) joints excluded from the
  articulation.

Prim names are made valid USD identifiers and unique; the original name is kept as
``displayName``. All layers are text, so a loaded project exports byte-identical files.
"""

import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

import numpy as np
from pxr import Gf, Sdf, Tf, Usd, UsdGeom, UsdPhysics, UsdShade, Vt

from rigidforge.core.colour import srgb_to_linear
from rigidforge.core.geometry import Pose
from rigidforge.core.inertia import InertiaProblem
from rigidforge.core.model import Joint, JointType, Link, LoopConstraintType, RobotModel
from rigidforge.core.transforms import matrix_from_pose, quat_from_rotation, rotation_from_quat
from rigidforge.core.validation import validate
from rigidforge.exporters.common import MeshRef, to_joint_frames
from rigidforge.physics.inertia import MassProperties

__all__ = [
    "ISAAC_SIM_BUILD",
    "ISAAC_SIM_VERSION",
    "USD_DIR",
    "UsdExport",
    "UsdExportError",
    "export_usd",
]

ISAAC_SIM_VERSION = "6.2.0"
"""The Isaac Sim release this package follows (M3 task 1). The 6.2.0 general release is
build 52805, the same build as 6.2.0-rc.14 (its ``VERSION`` file still says so), where M3
spike 1 and task 3 checked the layout."""
ISAAC_SIM_BUILD = "6.2.0-rc.14+release.52805"

USD_DIR = "usd"
PAYLOADS = "payloads"
PHYSICS_VARIANTS = ("none", "physics", "physx")
SELECTED_VARIANT = "physx"


class UsdExportError(ValueError):
    """The model cannot be written as USD."""


@dataclass(frozen=True, slots=True)
class UsdExport:
    files: dict[str, bytes]
    warnings: tuple[str, ...] = ()


def _names(names: Sequence[str]) -> list[str]:
    """Valid, unique USD identifiers for these names, in order."""
    out: list[str] = []
    seen: set[str] = set()
    for name in names:
        base = Tf.MakeValidIdentifier(name or "item")
        candidate, n = base, 1
        while candidate in seen:
            n += 1
            candidate = f"{base}_{n}"
        seen.add(candidate)
        out.append(candidate)
    return out


def _quat(rotation: np.ndarray) -> Gf.Quatf:
    w, x, y, z = quat_from_rotation(rotation)
    return Gf.Quatf(float(w), Gf.Vec3f(float(x), float(y), float(z)))


def _place(prim: Usd.Prim, matrix: np.ndarray) -> None:
    """Translate and orient (no scale), only when not the identity."""
    xform = UsdGeom.Xformable(prim)
    t = matrix[:3, 3]
    if np.any(t != 0.0):
        xform.AddTranslateOp(UsdGeom.XformOp.PrecisionDouble).Set(Gf.Vec3d(*map(float, t)))
    if not np.allclose(matrix[:3, :3], np.eye(3), atol=0.0):
        w, x, y, z = quat_from_rotation(matrix[:3, :3])
        xform.AddOrientOp(UsdGeom.XformOp.PrecisionDouble).Set(
            Gf.Quatd(float(w), Gf.Vec3d(float(x), float(y), float(z)))
        )


def _axis_rotation(axis: Sequence[float]) -> np.ndarray:
    """A rotation taking +X onto ``axis`` (unit)."""
    a = np.asarray(axis, dtype=np.float64)
    a = a / np.linalg.norm(a)
    x = np.array([1.0, 0.0, 0.0])
    v = np.cross(x, a)
    c = float(np.dot(x, a))
    if np.linalg.norm(v) < 1e-12:
        return np.eye(3) if c > 0 else np.diag([-1.0, -1.0, 1.0])
    k = np.array([[0.0, -v[2], v[1]], [v[2], 0.0, -v[0]], [-v[1], v[0], 0.0]])
    return np.eye(3) + k + k @ k * (1.0 / (1.0 + c))


def _principal(props: MassProperties) -> tuple[np.ndarray, np.ndarray]:
    """Principal moments and a proper rotation whose columns are the principal axes."""
    moments, axes = np.linalg.eigh(props.inertia)
    if np.linalg.det(axes) < 0.0:
        axes[:, 2] = -axes[:, 2]
    return moments, axes


def _metadata(stage: Usd.Stage, default: str) -> None:
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    UsdPhysics.SetStageKilogramsPerUnit(stage, 1.0)
    stage.SetDefaultPrim(stage.OverridePrim(f"/{default}"))


def export_usd(
    model: RobotModel,
    masses: Mapping[UUID, MassProperties],
    visuals: Mapping[UUID, Sequence[MeshRef]] | None,
    collisions: Mapping[UUID, Sequence[MeshRef]] | None,
    meshes: Mapping[str, tuple[Any, Any]],
    name: str | None = None,
) -> UsdExport:
    """Write ``model`` as a USD package under ``usd/`` (entry ``usd/<name>.usda``).

    ``meshes`` gives each mesh reference's vertices and triangles (metres). Raises
    :class:`UsdExportError` if validation finds errors, a link has no or invalid mass
    properties, a revolute or prismatic joint has no limits, or a mesh is missing.
    """
    report = validate(model)
    if not report.ok:
        problems = "; ".join(f"{i.code}: {i.message}" for i in report.errors)
        raise UsdExportError(f"model is not valid: {problems}")
    model, masses, visuals, collisions = to_joint_frames(
        model, masses, visuals or {}, collisions or {}
    )
    stem = name or model.name
    with tempfile.TemporaryDirectory(prefix="rigidforge-usd-") as tmp:
        root = Path(tmp)
        files = _write(model, masses, visuals, collisions, meshes, stem, root)
    return UsdExport(files)


def _write(
    model: RobotModel,
    masses: Mapping[UUID, MassProperties],
    visuals: Mapping[UUID, Sequence[MeshRef]],
    collisions: Mapping[UUID, Sequence[MeshRef]],
    meshes: Mapping[str, tuple[Any, Any]],
    stem: str,
    root: Path,
) -> dict[str, bytes]:
    robot = _names([model.name])[0]
    payloads = root / PAYLOADS
    (payloads / "Physics").mkdir(parents=True)

    # -- geometries: one Mesh per distinct mesh file -------------------------------------------
    uris = list(
        dict.fromkeys(
            ref.uri
            for refs in (visuals, collisions)
            for link in model.links
            for ref in refs.get(link.id, ())
        )
    )
    missing = [u for u in uris if u not in meshes]
    if missing:
        raise UsdExportError(f"no mesh data for {missing[0]}")
    mesh_names = dict(zip(uris, _names([Path(u).stem for u in uris]), strict=True))
    geo = Usd.Stage.CreateNew(str(payloads / "geometries.usda"))
    _metadata(geo, "Geometries")
    UsdGeom.Scope.Define(geo, "/Geometries")
    for uri in uris:
        vertices, triangles = meshes[uri]
        points = np.asarray(vertices, dtype=np.float64)
        tris = np.asarray(triangles, dtype=np.int64)
        mesh = UsdGeom.Mesh.Define(geo, f"/Geometries/{mesh_names[uri]}")
        mesh.CreatePointsAttr(Vt.Vec3fArray.FromNumpy(points.astype(np.float32)))
        mesh.CreateFaceVertexCountsAttr(Vt.IntArray([3] * len(tris)))
        mesh.CreateFaceVertexIndicesAttr(Vt.IntArray.FromNumpy(tris.ravel().astype(np.int32)))
        mesh.CreateSubdivisionSchemeAttr(UsdGeom.Tokens.none)
        low, high = points.min(axis=0), points.max(axis=0)
        mesh.CreateExtentAttr(
            Vt.Vec3fArray([Gf.Vec3f(*map(float, low)), Gf.Vec3f(*map(float, high))])
        )
    geo.GetRootLayer().Save()

    # -- base: nested link Xforms with visual and collision prims ------------------------------
    child_joint = {j.child: j for j in model.joints}
    roots = [link for link in model.links if link.id not in child_joint]
    link_names = dict(
        zip([lk.id for lk in model.links], _names([lk.name for lk in model.links]), strict=True)
    )
    paths: dict[UUID, str] = {}
    base = Usd.Stage.CreateNew(str(payloads / "base.usda"))
    _metadata(base, robot)
    top = UsdGeom.Xform.Define(base, f"/{robot}")
    top.GetPrim().SetDisplayName(model.name)
    base.SetDefaultPrim(top.GetPrim())
    UsdGeom.Scope.Define(base, f"/{robot}/Geometry")
    UsdGeom.Scope.Define(base, f"/{robot}/Physics")
    looks = _materials(base, robot, payloads, visuals, model)

    def add_link(link: Link, parent: str) -> None:
        path = f"{parent}/{link_names[link.id]}"
        paths[link.id] = path
        prim = UsdGeom.Xform.Define(base, path).GetPrim()
        prim.SetDisplayName(link.name)
        joint = child_joint.get(link.id)
        if joint is not None:
            _place(prim, matrix_from_pose(joint.origin))
        for kind, refs in (("visuals", visuals), ("collisions", collisions)):
            entries = list(refs.get(link.id, ()))
            if not entries:
                continue
            group = UsdGeom.Scope.Define(base, f"{path}/{kind}")
            for n, ref in enumerate(entries):
                holder = UsdGeom.Xform.Define(base, f"{group.GetPath()}/{kind[:-1]}_{n}")
                _place(holder.GetPrim(), matrix_from_pose(ref.origin))
                mesh_prim = base.DefinePrim(f"{holder.GetPath()}/mesh", "Mesh")
                mesh_prim.GetReferences().AddReference(
                    "./geometries.usda", f"/Geometries/{mesh_names[ref.uri]}"
                )
                mesh = UsdGeom.Mesh(mesh_prim)
                if kind == "visuals":
                    if ref.rgba is not None:
                        linear = srgb_to_linear(ref.rgba[:3])
                        mesh.CreateDisplayColorAttr(Vt.Vec3fArray([Gf.Vec3f(*linear)]))
                        UsdShade.MaterialBindingAPI.Apply(mesh_prim).Bind(
                            UsdShade.Material(base.GetPrimAtPath(looks[tuple(ref.rgba)]))
                        )
                else:
                    mesh.CreatePurposeAttr(UsdGeom.Tokens.guide)
                    UsdPhysics.CollisionAPI.Apply(mesh_prim)
                    UsdPhysics.MeshCollisionAPI.Apply(mesh_prim).CreateApproximationAttr(
                        UsdPhysics.Tokens.convexHull
                        if ref.convex
                        else UsdPhysics.Tokens.convexDecomposition
                    )
        for child in model.child_joints(link.id):
            add_link(model.link(child.child), path)

    for link in roots:
        add_link(link, f"/{robot}/Geometry")

    # -- physics: UsdPhysics only (bodies, masses, joints) -----------------------------------
    phys = Usd.Stage.CreateNew(str(payloads / "Physics" / "physics.usda"))
    _metadata(phys, robot)
    for link in model.links:
        props = masses.get(link.id)
        if props is None:
            raise UsdExportError(f"link {link.name!r}: no mass properties supplied")
        problems = [p for p in props.problems() if p is not InertiaProblem.EXTREME_RATIO]
        if problems:
            raise UsdExportError(
                f"link {link.name!r}: invalid mass properties "
                f"({', '.join(str(p) for p in problems)})"
            )
        prim = phys.OverridePrim(paths[link.id])
        UsdPhysics.RigidBodyAPI.Apply(prim)
        mass = UsdPhysics.MassAPI.Apply(prim)
        moments, axes = _principal(props)
        mass.CreateMassAttr(float(props.mass))
        mass.CreateCenterOfMassAttr(Gf.Vec3f(*map(float, props.com_tuple)))
        mass.CreateDiagonalInertiaAttr(Gf.Vec3f(*map(float, moments)))
        mass.CreatePrincipalAxesAttr(_quat(axes))
    phys.OverridePrim(f"/{robot}/Physics")
    for link in roots:
        UsdPhysics.ArticulationRootAPI.Apply(phys.OverridePrim(paths[link.id]))
    joint_names = _names(
        [
            *(f"{link.name}_root_joint" if len(roots) > 1 else "root_joint" for link in roots),
            *(j.name for j in model.joints),
            *(c.name for c in model.loop_constraints),
        ]
    )
    names_iter = iter(joint_names)
    root_joints: list[str] = []
    for link in roots:
        fixed = UsdPhysics.FixedJoint.Define(phys, f"/{robot}/Physics/{next(names_iter)}")
        fixed.CreateBody1Rel().SetTargets([Sdf.Path(paths[link.id])])
        root_joints.append(str(fixed.GetPath()))
    joint_paths: list[tuple[str, Joint]] = []
    for joint in model.joints:
        path = f"/{robot}/Physics/{next(names_iter)}"
        _joint(phys, path, joint, paths)
        joint_paths.append((path, joint))
    for c in model.loop_constraints:
        path = f"/{robot}/Physics/{next(names_iter)}"
        loop = (
            UsdPhysics.SphericalJoint.Define(phys, path)
            if c.type is LoopConstraintType.CONNECT
            else UsdPhysics.FixedJoint.Define(phys, path)
        )
        loop.GetPrim().SetDisplayName(c.name)
        _frames(loop, paths[c.link_a], paths[c.link_b], c.frame_a, c.frame_b, np.eye(3))
        loop.CreateExcludeFromArticulationAttr(True)
    phys.GetRootLayer().Save()

    physx = Usd.Stage.CreateNew(str(payloads / "Physics" / "physx.usda"))
    _metadata(physx, robot)
    physx.GetRootLayer().subLayerPaths.append("./physics.usda")
    for path, joint in joint_paths:
        _physx_joint(physx, path, joint)
    physx.GetRootLayer().Save()

    # -- robot: Isaac's robot schema (links and joints), sublayered by base -------------------
    _robot_layer(
        payloads,
        robot,
        [paths[link.id] for link in model.links],
        [*root_joints, *(path for path, _joint_ in joint_paths)],
    )
    base.GetRootLayer().subLayerPaths.append("./robot.usda")
    base.GetRootLayer().Save()

    # -- entry: reference the structure, Physics variants as payloads ------------------------
    entry = Usd.Stage.CreateNew(str(root / f"{stem}.usda"))
    UsdGeom.SetStageMetersPerUnit(entry, 1.0)
    UsdGeom.SetStageUpAxis(entry, UsdGeom.Tokens.z)
    UsdPhysics.SetStageKilogramsPerUnit(entry, 1.0)
    prim = entry.DefinePrim(f"/{robot}", "Xform")
    entry.SetDefaultPrim(prim)
    prim.GetReferences().AddReference(f"./{PAYLOADS}/base.usda")
    variants = prim.GetVariantSets().AddVariantSet("Physics")
    for variant in PHYSICS_VARIANTS:
        variants.AddVariant(variant)
        variants.SetVariantSelection(variant)
        if variant != "none":
            with variants.GetVariantEditContext():
                prim.GetPayloads().AddPayload(f"./{PAYLOADS}/Physics/{variant}.usda")
    variants.SetVariantSelection(SELECTED_VARIANT)
    entry.GetRootLayer().customLayerData = {
        "creator": "RigidForge",
        "rigidforge:isaacSimVersion": ISAAC_SIM_VERSION,
        "rigidforge:isaacSimBuild": ISAAC_SIM_BUILD,
    }
    entry.GetRootLayer().Save()

    return {
        f"{USD_DIR}/{path.relative_to(root).as_posix()}": path.read_bytes()
        for path in sorted(root.rglob("*.usda"))
    }


def _frames(
    joint: UsdPhysics.Joint,
    body0: str,
    body1: str,
    frame0: Pose,
    frame1: Pose,
    turn: np.ndarray,
) -> None:
    """Attach a joint at ``frame0`` in body0 and ``frame1`` in body1, both turned by ``turn``."""
    joint.CreateBody0Rel().SetTargets([Sdf.Path(body0)])
    joint.CreateBody1Rel().SetTargets([Sdf.Path(body1)])
    for i, frame in ((0, frame0), (1, frame1)):
        rotation = rotation_from_quat(frame.quat) @ turn
        pos = Gf.Vec3f(*map(float, frame.xyz))
        if i == 0:
            joint.CreateLocalPos0Attr(pos)
            joint.CreateLocalRot0Attr(_quat(rotation))
        else:
            joint.CreateLocalPos1Attr(pos)
            joint.CreateLocalRot1Attr(_quat(rotation))


def _joint(stage: Usd.Stage, path: str, joint: Joint, paths: Mapping[UUID, str]) -> None:
    lim = joint.limits
    if joint.type in (JointType.REVOLUTE, JointType.PRISMATIC) and lim is None:
        raise UsdExportError(f"joint {joint.name!r}: a {joint.type} joint needs limits")
    if joint.type is JointType.FIXED:
        usd: Any = UsdPhysics.FixedJoint.Define(stage, path)
        turn = np.eye(3)
    else:
        turn = _axis_rotation(joint.axis)
        if joint.type is JointType.PRISMATIC:
            usd = UsdPhysics.PrismaticJoint.Define(stage, path)
        else:
            usd = UsdPhysics.RevoluteJoint.Define(stage, path)
        usd.CreateAxisAttr(UsdPhysics.Tokens.x)
    usd.GetPrim().SetDisplayName(joint.name)
    _frames(usd, paths[joint.parent], paths[joint.child], joint.origin, Pose(), turn)
    if (
        lim is not None
        and joint.type is not JointType.CONTINUOUS
        and joint.type is not JointType.FIXED
    ):
        scale = 1.0 if joint.type is JointType.PRISMATIC else 180.0 / np.pi
        usd.CreateLowerLimitAttr(float(lim.lower * scale))
        usd.CreateUpperLimitAttr(float(lim.upper * scale))
    if joint.type is JointType.FIXED:
        return
    drive_kind = "linear" if joint.type is JointType.PRISMATIC else "angular"
    angular = joint.type is not JointType.PRISMATIC
    tuning = joint.extensions.usd
    effort = lim.effort if lim is not None else None
    stiffness = tuning.drive_stiffness if tuning is not None else None
    damping = tuning.drive_damping if tuning is not None else None
    dynamics = joint.dynamics
    per_unit = np.pi / 180.0 if angular else 1.0
    """Damping per radian becomes per degree (as Isaac's URDF converter does for Newton)."""
    if damping is None and dynamics is not None and dynamics.damping:
        damping = dynamics.damping * per_unit
    _newton_joint(usd.GetPrim(), joint, angular)
    if effort is None and stiffness is None and damping is None:
        return
    drive = UsdPhysics.DriveAPI.Apply(usd.GetPrim(), drive_kind)
    if effort is not None:
        drive.CreateMaxForceAttr(float(effort))
    if stiffness is not None:
        drive.CreateStiffnessAttr(float(stiffness))
    if damping is not None:
        drive.CreateDampingAttr(float(damping))


def _newton_joint(prim: Usd.Prim, joint: Joint, angular: bool) -> None:
    """Velocity limit, damping and friction on Isaac's Newton joint schema, in the neutral
    physics layer, in the units Isaac 6.2's URDF converter writes (deg/s, per degree)."""
    lim, dynamics = joint.limits, joint.dynamics
    values: dict[str, float] = {}
    if lim is not None and lim.velocity is not None:
        values["newton:velocityLimit"] = float(
            np.degrees(lim.velocity) if angular else lim.velocity
        )
    if dynamics is not None:
        values["newton:damping"] = float(dynamics.damping * (np.pi / 180.0 if angular else 1.0))
        values["newton:friction"] = float(dynamics.friction)
    if not values:
        return
    prim.AddAppliedSchema("NewtonJointAPI")
    for name, value in values.items():
        prim.CreateAttribute(name, Sdf.ValueTypeNames.Float, False).Set(value)


def _physx_joint(stage: Usd.Stage, path: str, joint: Joint) -> None:
    """PhysX joint settings in the PhysX layer: the velocity limit (deg/s for a revolute
    joint) and joint friction, on ``PhysxJointAPI`` as Isaac 6.2's converter applies it."""
    if joint.type is JointType.FIXED:
        return
    angular = joint.type is not JointType.PRISMATIC
    lim, dynamics = joint.limits, joint.dynamics
    values: dict[str, float] = {}
    if lim is not None and lim.velocity is not None:
        values["physxJoint:maxJointVelocity"] = float(
            np.degrees(lim.velocity) if angular else lim.velocity
        )
    if dynamics is not None and dynamics.friction:
        values["physxJoint:jointFriction"] = float(dynamics.friction)
    if not values:
        return
    prim = stage.OverridePrim(path)
    prim.AddAppliedSchema("PhysxJointAPI")
    for name, value in values.items():
        prim.CreateAttribute(name, Sdf.ValueTypeNames.Float, False).Set(value)


def _robot_layer(payloads: Path, robot: str, links: list[str], joints: list[str]) -> None:
    """``robot.usda``: Isaac's robot schema as its 6.2 importer writes it: ``IsaacRobotAPI`` on
    the robot with its link and joint lists, ``IsaacLinkAPI`` and ``IsaacJointAPI`` on each."""
    stage = Usd.Stage.CreateNew(str(payloads / "robot.usda"))
    _metadata(stage, robot)
    prim = stage.GetPrimAtPath(f"/{robot}")
    prim.AddAppliedSchema("IsaacRobotAPI")
    prim.CreateRelationship("isaac:physics:robotJoints", False).SetTargets(
        [Sdf.Path(p) for p in joints]
    )
    prim.CreateRelationship("isaac:physics:robotLinks", False).SetTargets(
        [Sdf.Path(p) for p in links]
    )
    prim.CreateAttribute("isaac:robotType", Sdf.ValueTypeNames.Token, False).Set("Default")
    for path in links:
        stage.OverridePrim(path).AddAppliedSchema("IsaacLinkAPI")
    for path in joints:
        stage.OverridePrim(path).AddAppliedSchema("IsaacJointAPI")
    stage.GetRootLayer().Save()


def _materials(
    base: Usd.Stage,
    robot: str,
    payloads: Path,
    visuals: Mapping[UUID, Sequence[MeshRef]],
    model: RobotModel,
) -> dict[tuple[float, ...], str]:
    """``materials.usda``: one UsdPreviewSurface material per distinct visual colour (linear,
    roughness 0.5, not metallic, as Isaac 6.2's importer writes them), referenced from a
    ``Looks`` scope in the base layer. Returns each colour's material path for binding."""
    colours = list(
        dict.fromkeys(
            tuple(ref.rgba)
            for link in model.links
            for ref in visuals.get(link.id, ())
            if ref.rgba is not None
        )
    )
    stage = Usd.Stage.CreateNew(str(payloads / "materials.usda"))
    _metadata(stage, "Materials")
    UsdGeom.Scope.Define(stage, "/Materials")
    looks: dict[tuple[float, ...], str] = {}
    if colours:
        UsdGeom.Scope.Define(base, f"/{robot}/Looks")
    for n, rgba in enumerate(colours):
        name = f"material_{n}"
        material = UsdShade.Material.Define(stage, f"/Materials/{name}")
        shader = UsdShade.Shader.Define(stage, f"/Materials/{name}/PreviewSurface")
        shader.CreateIdAttr("UsdPreviewSurface")
        inputs = {
            "diffuseColor": (
                Sdf.ValueTypeNames.Color3f,
                Gf.Vec3f(*srgb_to_linear((rgba[0], rgba[1], rgba[2]))),
            ),
            "metallic": (Sdf.ValueTypeNames.Float, 0.0),
            "opacity": (Sdf.ValueTypeNames.Float, float(rgba[3])),
            "roughness": (Sdf.ValueTypeNames.Float, 0.5),
        }
        for key, (kind, value) in inputs.items():
            exposed = material.CreateInput(key, kind)
            exposed.Set(value)
            shader.CreateInput(key, kind).ConnectToSource(exposed)
        material.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), "surface")
        look = base.DefinePrim(f"/{robot}/Looks/{name}", "Material")
        look.GetReferences().AddReference("./materials.usda", f"/Materials/{name}")
        looks[rgba] = str(look.GetPath())
    stage.GetRootLayer().Save()
    return looks
