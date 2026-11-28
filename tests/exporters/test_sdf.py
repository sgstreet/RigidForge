"""Tests for the SDF exporter (M3 task 2): structure, errors, and Gazebo's own reading of it.

The ``gazebo`` tests run ``gz sdf -k`` and compare ``gz sdf --inertial-stats`` (total mass,
CoM and inertia about the CoM, in the model frame, from libsdformat's own pose resolution)
with RigidForge's kinematics: an independent check of every pose, anchor and inertial.
"""

import re
import shutil
import subprocess
from pathlib import Path
from uuid import UUID

import numpy as np
import pytest
from lxml import etree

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
from rigidforge.core.transforms import quat_from_rotation, rotation_from_rpy
from rigidforge.exporters.common import MeshRef
from rigidforge.exporters.sdf import SDF_VERSION, SdfExportError, export_sdf
from rigidforge.physics.inertia import MassProperties, combine, solid_box, solid_cylinder


def _model() -> tuple[RobotModel, dict[UUID, MassProperties]]:
    """Three links, a turned joint origin, and a child anchor away from the child origin."""
    base, arm, tip = Link(name="base"), Link(name="arm"), Link(name="tip")
    model = RobotModel(
        name="two_dof",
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
                axis=(0.0, 2.0, 0.0),
                limits=JointLimits(lower=-1.0, upper=2.0, effort=5.0, velocity=3.0),
                dynamics=JointDynamics(damping=0.1, friction=0.02),
            ),
            Joint(
                name="slide",
                type=JointType.PRISMATIC,
                parent=arm.id,
                child=tip.id,
                origin=Pose(xyz=(0.2, 0.0, 0.0)),
                axis=(1.0, 0.0, 0.0),
                limits=JointLimits(lower=0.0, upper=0.05, effort=10.0, velocity=1.0),
            ),
        ],
    )
    masses = {
        base.id: solid_box(2.0, (0.1, 0.2, 0.3)),
        arm.id: solid_cylinder(0.5, 0.02, 0.2).transformed(np.eye(3), (0.1, 0.0, 0.0)),
        tip.id: solid_box(0.1, (0.02, 0.02, 0.02)),
    }
    return model, masses


def _root(data: bytes) -> etree._Element:
    return etree.fromstring(data)


def test_structure_follows_sdf_1_12() -> None:
    model, masses = _model()
    root = _root(export_sdf(model, masses).files["two_dof.sdf"])
    assert root.tag == "sdf" and root.get("version") == SDF_VERSION
    m = root.find("model")
    assert m is not None and m.get("name") == "two_dof"
    world = m.find("joint[@name='base_world_joint']")
    assert world is not None and world.get("type") == "fixed"
    assert world.findtext("parent") == "world" and world.findtext("child") == "base"
    assert m.find("link[@name='base']/pose") is None  # the root sits on the model frame
    pose = m.find("link[@name='arm']/pose")
    assert pose is not None and pose.get("relative_to") == "shoulder" and not (pose.text or "")
    joint = m.find("joint[@name='shoulder']")
    assert joint is not None and joint.get("type") == "revolute"
    jpose = joint.find("pose")
    assert jpose is not None and jpose.get("relative_to") == "base"
    assert jpose.get("rotation_format") == "quat_xyzw"
    assert joint.findtext("axis/xyz") == "0.0 1.0 0.0"  # normalised
    assert joint.findtext("axis/limit/lower") == "-1.0"
    assert joint.findtext("axis/limit/velocity") == "3.0"
    assert joint.findtext("axis/dynamics/friction") == "0.02"
    assert m.find("joint[@name='slide']").get("type") == "prismatic"  # type: ignore[union-attr]
    inertia = m.find("link[@name='base']/inertial/inertia")
    assert inertia is not None
    assert [c.tag for c in inertia] == ["ixx", "ixy", "ixz", "iyy", "iyz", "izz"]


def test_deterministic_and_normalised_zero() -> None:
    model, masses = _model()
    a = export_sdf(model, masses).files["two_dof.sdf"]
    assert a == export_sdf(model, masses).files["two_dof.sdf"]
    assert not re.search(rb"-0\.0(?![0-9])", a)


def test_meshes_loops_and_joint_types() -> None:
    model, masses = _model()
    base, _arm, tip = model.links
    model.loop_constraints.append(
        LoopConstraint(
            name="loop",
            type=LoopConstraintType.CONNECT,
            link_a=base.id,
            link_b=tip.id,
            frame_a=Pose(xyz=(0.3, 0.0, 0.2)),
        )
    )
    model.joints[1].type = JointType.CONTINUOUS
    model.joints[1].limits = JointLimits(lower=0.0, upper=0.0, effort=2.0)
    visual = MeshRef("meshes/base.stl", Pose(xyz=(0.0, 0.0, 0.01)), rgba=(0.5, 0.25, 0.0, 1.0))
    out = export_sdf(model, masses, {base.id: [visual]}, {base.id: [MeshRef("meshes/c.stl")]})
    m = _root(out.files["two_dof.sdf"]).find("model")
    assert m is not None
    assert m.findtext("link[@name='base']/visual[@name='visual_0']/geometry/mesh/uri") == (
        "meshes/base.stl"
    )
    assert m.findtext("link[@name='base']/visual/material/diffuse") == "0.5 0.25 0.0 1.0"
    assert m.findtext("link[@name='base']/collision[@name='collision_0']/geometry/mesh/uri") == (
        "meshes/c.stl"
    )
    loop = m.find("joint[@name='loop']")
    assert loop is not None and loop.get("type") == "ball"
    assert loop.findtext("parent") == "base" and loop.findtext("child") == "tip"
    cont = m.find("joint[@name='slide']")
    assert cont is not None and cont.get("type") == "continuous"
    assert cont.find("axis/limit/lower") is None and cont.findtext("axis/limit/effort") == "2.0"
    assert out.warnings == ()  # SDF expresses loops, unlike URDF


def test_errors() -> None:
    model, masses = _model()
    with pytest.raises(SdfExportError, match="no mass properties"):
        export_sdf(model, {k: v for k, v in masses.items() if k != model.links[0].id})
    no_limits = model.model_copy(deep=True)
    no_limits.joints[0].limits = None
    with pytest.raises(SdfExportError, match="no limits"):
        export_sdf(no_limits, masses)
    clash = model.model_copy(deep=True)
    clash.joints[1].name = "tip"  # a joint named like a link
    with pytest.raises(SdfExportError, match="unique"):
        export_sdf(clash, masses)
    reserved = model.model_copy(deep=True)
    reserved.links[2].name = "world"
    with pytest.raises(SdfExportError, match="reserved"):
        export_sdf(reserved, masses)
    bad = dict(masses)
    bad[model.links[0].id] = MassProperties.of(1.0, (0, 0, 0), np.diag([1.0, 1.0, 5.0]))
    with pytest.raises(SdfExportError, match="invalid mass properties"):
        export_sdf(model, bad)


# --- Gazebo's own reading -----------------------------------------------------------------


def _gz(*args: str) -> str:
    tool = shutil.which("gz")
    assert tool is not None
    done = subprocess.run([tool, "sdf", *args], capture_output=True, text=True, timeout=60)
    return done.stdout + done.stderr


def _stats(text: str) -> tuple[float, np.ndarray, np.ndarray]:
    """Total mass, CoM and inertia from ``gz sdf --inertial-stats``."""
    mass = float(re.search(r"Total mass of the model: (\S+)", text).group(1))  # type: ignore[union-attr]
    com = [float(re.search(rf"{a}: (\S+)", text).group(1)) for a in "XYZ"]  # type: ignore[union-attr]
    rows = text.split("Moment of inertia matrix:")[1].strip().splitlines()[:3]
    inertia = np.array([[float(v) for v in row.split()] for row in rows])
    return mass, np.array(com), inertia


@pytest.mark.gazebo
def test_gazebo_accepts_it_and_resolves_the_same_mass_properties(tmp_path: Path) -> None:
    from rigidforge.pipeline import check_sdf

    model, masses = _model()
    path = tmp_path / "two_dof.sdf"
    path.write_bytes(export_sdf(model, masses).files["two_dof.sdf"])
    assert check_sdf(path) is None
    gz_mass, gz_com, gz_inertia = _stats(_gz("--inertial-stats", str(path)))
    world = link_world_transforms(model)
    want = combine(
        masses[link.id].transformed(world[link.id][:3, :3], world[link.id][:3, 3])
        for link in model.links
    )
    # gz prints six significant digits
    assert gz_mass == pytest.approx(want.mass, rel=1e-5)
    assert np.allclose(gz_com, want.com, rtol=1e-5, atol=1e-6)
    assert np.allclose(gz_inertia, want.inertia, rtol=1e-4, atol=1e-7)


@pytest.mark.gazebo
def test_gazebo_rejects_a_broken_file(tmp_path: Path) -> None:
    from rigidforge.pipeline import check_sdf

    path = tmp_path / "bad.sdf"
    path.write_text('<sdf version="1.12"><model name="m"><link name="a"/><link name="a"/>')
    error = check_sdf(path)
    assert error is not None and error != "Valid."
