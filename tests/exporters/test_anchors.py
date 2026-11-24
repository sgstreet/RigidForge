"""Joints with a child anchor (schema version 3, M2 task 9) export correctly.

A mated joint keeps the child link's own frame (``child_anchor`` != identity). URDF and MJCF
put the child frame at the joint, so the exporters re-express the child. Checked by comparing
the arm's world centre of mass in yourdfpy and MuJoCo against the core kinematics.
"""

import io
import math

import numpy as np
import pytest

from rigidforge.core.geometry import Pose
from rigidforge.core.kinematics import link_world_transforms
from rigidforge.core.model import Joint, JointLimits, JointType, Link, RobotModel
from rigidforge.core.transforms import matrix_from_pose, pose_from_matrix
from rigidforge.exporters.common import MeshRef, to_joint_frames
from rigidforge.exporters.mjcf import export_mjcf
from rigidforge.exporters.urdf import export_urdf
from rigidforge.physics.inertia import MassProperties, solid_box


def _frame(
    xyz: tuple[float, float, float], axis: tuple[float, float, float], angle: float
) -> np.ndarray:
    a = np.asarray(axis, dtype=float) / np.linalg.norm(axis)
    k = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    m = np.eye(4)
    m[:3, :3] = np.eye(3) + math.sin(angle) * k + (1 - math.cos(angle)) * (k @ k)
    m[:3, 3] = xyz
    return m


ORIGIN = _frame((0.04, 0.01, 0.03), (1, 0, 0), 0.4)
ANCHOR = _frame((-0.02, 0.015, 0.005), (0, 1, 1), -0.7)
ARM_COM = np.array([0.03, -0.01, 0.02])


def _model() -> tuple[RobotModel, dict[object, MassProperties]]:
    base, arm, tip = Link(name="base"), Link(name="arm"), Link(name="tip")
    limits = JointLimits(lower=-2.0, upper=2.0, effort=1.0, velocity=1.0)
    joints = [
        Joint(
            name="hinge",
            type=JointType.REVOLUTE,
            parent=base.id,
            child=arm.id,
            origin=pose_from_matrix(ORIGIN),
            child_anchor=pose_from_matrix(ANCHOR),
            axis=(0.0, 0.0, 1.0),
            limits=limits,
        ),
        Joint(
            name="mount",
            type=JointType.FIXED,
            parent=arm.id,
            child=tip.id,
            origin=Pose(xyz=(0.05, 0.0, 0.0)),
        ),
    ]
    model = RobotModel(name="anchored", links=[base, arm, tip], joints=joints)
    masses: dict[object, MassProperties] = {
        base.id: solid_box(0.2, (0.04, 0.04, 0.04)),
        arm.id: MassProperties.of(0.05, ARM_COM, np.diag([2e-5, 3e-5, 4e-5])),
        tip.id: solid_box(0.01, (0.01, 0.01, 0.01)),
    }
    return model, masses


def _expected_arm_com(model: RobotModel, q: float) -> np.ndarray:
    hinge = model.joints[0]
    world = link_world_transforms(model, {hinge.id: q})[model.links[1].id]
    return world[:3, :3] @ ARM_COM + world[:3, 3]


def test_to_joint_frames_is_pure_and_clears_anchors() -> None:
    model, masses = _model()
    arm = model.links[1].id
    visuals = {arm: [MeshRef("arm.stl", Pose(xyz=(0.01, 0.0, 0.0)))]}
    out, moved, vis, _ = to_joint_frames(model, masses, visuals, {})  # type: ignore[arg-type]
    assert model.joints[0].child_anchor != Pose()  # input untouched
    assert all(j.child_anchor == Pose() for j in out.joints)
    # the arm's CoM and mesh stay where they were in the world (joints at zero)
    before = link_world_transforms(model)[arm]
    after = link_world_transforms(out)[arm]
    assert np.allclose(
        after[:3, :3] @ moved[arm].com + after[:3, 3], before[:3, :3] @ ARM_COM + before[:3, 3]
    )
    mesh_before = before @ matrix_from_pose(visuals[arm][0].origin)
    assert np.allclose(after @ matrix_from_pose(vis[arm][0].origin), mesh_before)
    tip = model.links[2].id
    assert np.allclose(link_world_transforms(out)[tip], link_world_transforms(model)[tip])


def test_urdf_places_an_anchored_child_correctly() -> None:
    from yourdfpy import URDF

    model, masses = _model()
    data = export_urdf(model, masses).files["anchored.urdf"]  # type: ignore[arg-type]
    robot = URDF.load(io.BytesIO(data), load_meshes=False, build_collision_scene_graph=False)
    inertial = robot.link_map["arm"].inertial
    assert inertial is not None
    for q in (0.0, 0.6, -1.3):
        robot.update_cfg(np.array([q]))
        arm = robot.get_transform("arm", "base")
        com = arm @ inertial.origin[:, 3]
        assert np.allclose(com[:3], _expected_arm_com(model, q), atol=1e-9)


def test_mjcf_places_an_anchored_child_correctly() -> None:
    mujoco = pytest.importorskip("mujoco")
    model, masses = _model()
    xml = export_mjcf(model, masses).files["anchored.xml"]  # type: ignore[arg-type]
    m = mujoco.MjModel.from_xml_string(xml.decode())
    d = mujoco.MjData(m)
    arm = m.body("arm").id
    base_frame = None
    for q in (0.0, 0.6, -1.3):
        d.qpos[:] = q
        mujoco.mj_kinematics(m, d)
        base = m.body("base").id
        base_frame = np.eye(4)
        base_frame[:3, :3] = d.xmat[base].reshape(3, 3)
        base_frame[:3, 3] = d.xpos[base]
        com_in_base = np.linalg.inv(base_frame) @ np.append(d.xipos[arm], 1.0)
        assert np.allclose(com_in_base[:3], _expected_arm_com(model, q), atol=1e-9)
    assert base_frame is not None
