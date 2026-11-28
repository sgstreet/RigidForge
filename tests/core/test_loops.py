"""Loop-closure constraints (M3 task 8): edits, validation and the formats that hold them."""

import shutil
import subprocess
from pathlib import Path
from typing import Any

import mujoco as _mujoco
import numpy as np
import pytest

from rigidforge.core import edits
from rigidforge.core.geometry import Pose
from rigidforge.core.model import LoopConstraintType
from rigidforge.core.validation import IssueCode, validate
from rigidforge.exporters.mjcf import export_mjcf
from rigidforge.exporters.sdf import export_sdf
from rigidforge.exporters.urdf import export_urdf
from rigidforge.testing.four_bar import four_bar, four_bar_masses

mujoco: Any = _mujoco


def test_a_loop_is_made_from_two_joint_origins() -> None:
    model = four_bar()
    (loop,) = model.loop_constraints
    coupler, rocker = model.links[2], model.links[3]
    assert (loop.link_a, loop.link_b) == (coupler.id, rocker.id)
    assert loop.frame_a.xyz == (0.3, 0.0, 0.0) and loop.frame_b.xyz == (0.0, 0.0, 0.2)
    report = validate(model)  # the links have no parts: only mass warnings
    assert report.ok and IssueCode.LOOP_FRAMES_APART not in {i.code for i in report.issues}
    with pytest.raises(edits.EditError, match="different links"):
        edits.add_loop_constraint(model, coupler.joint_origins[0].id, coupler.joint_origins[0].id)
    with pytest.raises(edits.EditError, match="two joint origins"):
        edits.add_loop_constraint(model, coupler.id, rocker.id)
    again = edits.add_loop_constraint(
        model, coupler.joint_origins[0].id, rocker.joint_origins[0].id, name="close"
    )
    assert again.name == "close_2"  # names stay unique
    edits.set_fields(model, again.id, type=LoopConstraintType.WELD)
    with pytest.raises(edits.EditError, match="already used"):
        edits.set_fields(model, again.id, name="close")
    edits.remove_loop_constraint(model, again.id)
    assert [c.name for c in model.loop_constraints] == ["close"]


def test_frames_apart_at_the_cad_pose_are_reported() -> None:
    model = four_bar()
    loop = model.loop_constraints[0]
    loop.frame_b = Pose(xyz=(0.0, 0.0, 0.25))  # 50 mm short
    issues = [i for i in validate(model).warnings if i.code is IssueCode.LOOP_FRAMES_APART]
    assert len(issues) == 1 and "50.0 mm apart" in issues[0].message
    weld = four_bar(LoopConstraintType.WELD)
    weld.loop_constraints[0].frame_b = Pose(xyz=(0, 0, 0.2), quat=(0.0, 0.0, 1.0, 0.0))
    issues = [i for i in validate(weld).warnings if i.code is IssueCode.LOOP_FRAMES_APART]
    assert len(issues) == 1 and "turned 180.0°" in issues[0].message


def test_mujoco_keeps_the_loop_closed(tmp_path: Path) -> None:
    model = four_bar()
    out = export_mjcf(model, four_bar_masses(model))
    xml = tmp_path / "four_bar.xml"
    xml.write_bytes(out.files["four_bar.xml"])
    m = mujoco.MjModel.from_xml_path(str(xml))
    assert m.neq == 1  # the connect equality
    d = mujoco.MjData(m)
    d.qpos[0] = 0.3  # turn the crank off the closed pose: the solver pulls the loop shut
    for _ in range(2000):
        mujoco.mj_step(m, d)
    a = d.site_xpos[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_SITE, "close_a")]
    b = d.site_xpos[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_SITE, "close_b")]
    assert np.linalg.norm(a - b) < 2e-3


def test_urdf_warns_and_sdf_closes_the_loop(tmp_path: Path) -> None:
    model = four_bar()
    masses = four_bar_masses(model)
    urdf = export_urdf(model, masses)
    assert len(urdf.warnings) == 1 and "close" in urdf.warnings[0]
    sdf = tmp_path / "four_bar.sdf"
    sdf.write_bytes(export_sdf(model, masses).files["four_bar.sdf"])
    assert b'<joint name="close" type="ball">' in sdf.read_bytes()
    if shutil.which("gz"):
        done = subprocess.run(["gz", "sdf", "-k", str(sdf)], capture_output=True, text=True)
        assert done.stdout.strip().splitlines()[0] == "Valid.", done.stdout + done.stderr
