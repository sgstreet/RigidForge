"""The tutorial (``doc/tutorial.md``, issue #10) builds a leg like the shipped sample.

``scripts/tutorial_leg.py`` runs the tutorial's steps through the main window; this test
checks what they make against the sample's builder (``rigidforge.testing.hexapod_leg``), so
the numbers in the tutorial stay right. Headless; the picture and the picking feel are the
user's GUI check."""

import importlib.util
import math
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import mujoco as _mujoco
import numpy as np
import pytest

pytest.importorskip("PySide6")

from pytestqt.qtbot import QtBot

from rigidforge.core.model import JointType
from rigidforge.core.transforms import matrix_from_pose
from rigidforge.core.validation import Severity
from rigidforge.testing.hexapod_leg import EFFORT, FEMUR_X, LIMITS, TIBIA_X, VELOCITY
from rigidforge.ui.main_window import MainWindow

pytestmark = pytest.mark.gui

mujoco: Any = _mujoco
ROOT = Path(__file__).resolve().parents[2]


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "tutorial_leg", ROOT / "scripts" / "tutorial_leg.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up here
    spec.loader.exec_module(module)
    return module


def test_the_tutorial_builds_the_sample_leg(qtbot: QtBot, tmp_path: Path) -> None:
    script = _script()
    window = MainWindow()
    qtbot.addWidget(window)
    # Nothing here looks at the picture, and with software OpenGL (CI) every render of the
    # 137-part scene costs seconds: the window stays hidden and the viewport never renders.
    window.viewport.plotter.render = lambda *args, **kwargs: None  # type: ignore[method-assign]
    tutorial = script.Tutorial(
        window,
        project=tmp_path / "hexapod-leg-tutorial",
        wait=lambda done: qtbot.waitUntil(done, timeout=300_000),
    )
    tutorial.build()
    doc = window.document
    model = doc.model

    # four links, three joints, and nothing left over
    assert [link.name for link in model.links] == ["base", "coxa", "femur", "tibia"]
    assert all(part.link is not None for part in model.parts)
    assert all(part.mass is not None or part.inertial_override for part in model.parts)
    assert not [i for i in window.validation.issues if i.severity is Severity.ERROR]

    # the joints sit where the sample's do: axes z, y, y; femur and tibia on the leg's x axis
    world = doc.world()
    frames = {}
    for joint in model.joints:
        frame = world[joint.parent] @ matrix_from_pose(joint.origin)
        frames[joint.name] = (frame[:3, 3], frame[:3, :3] @ np.asarray(joint.axis))
        assert joint.type == JointType.REVOLUTE
    assert frames["coxa_joint"][1] == pytest.approx((0, 0, 1), abs=1e-6)
    assert frames["femur_joint"][1] == pytest.approx((0, 1, 0), abs=1e-6)
    assert frames["tibia_joint"][1] == pytest.approx((0, 1, 0), abs=1e-6)
    assert frames["coxa_joint"][0][:2] == pytest.approx((0, 0), abs=2e-4)
    assert frames["femur_joint"][0][[0, 2]] == pytest.approx((FEMUR_X, 0), abs=2e-4)
    assert frames["tibia_joint"][0][[0, 2]] == pytest.approx((FEMUR_X + TIBIA_X, 0), abs=2e-4)
    for name, kind in (("coxa_joint", "coxa"), ("femur_joint", "femur"), ("tibia_joint", "tibia")):
        joint = next(j for j in model.joints if j.name == name)
        assert joint.limits is not None
        assert (joint.limits.lower, joint.limits.upper) == pytest.approx(LIMITS[kind])
        assert joint.limits.effort == pytest.approx(EFFORT)
        assert joint.limits.velocity == pytest.approx(VELOCITY, rel=1e-3)

    # the foot ends up straight out along x, like the sample's shaft tip
    foot = next(p for p in model.parts if p.name == "foot")
    from rigidforge.core.kinematics import part_world_transform

    tip = part_world_transform(foot, world)[:3, 3]
    assert tip[1] == pytest.approx(0.0, abs=2e-4) and tip[0] > FEMUR_X + TIBIA_X

    # saved, exported in all four formats, and the MJCF falls under gravity in MuJoCo
    out = tmp_path / "export"
    tutorial.export(out)
    for suffix in ("urdf", "xml", "sdf"):
        assert (out / f"hexapod-leg-tutorial.{suffix}").is_file()
    assert (out / "usd").is_dir()
    mj = mujoco.MjModel.from_xml_path(str(out / "hexapod-leg-tutorial.xml"))
    data = mujoco.MjData(mj)
    for _ in range(int(1.0 / mj.opt.timestep)):
        mujoco.mj_step(mj, data)
    assert mj.njnt == 3
    assert abs(math.degrees(data.qpos[1])) > 5.0  # the femur has dropped
    window.close()
