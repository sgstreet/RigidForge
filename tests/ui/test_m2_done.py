"""M2 close-out (2026-11-28): the milestone's done definition, end to end through the main
window, headless. What a headless run cannot show (the picture, mouse picking in a real
view, layout on screen) is the user's GUI check."""

import math
import time
from pathlib import Path
from typing import Any

import mujoco as _mujoco
import pytest
import yourdfpy

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QComboBox, QDoubleSpinBox
from pytestqt.qtbot import QtBot

from rigidforge.app.mass_view import DENSITY
from rigidforge.core.model import JointType
from rigidforge.importers.faces import SurfaceKind
from rigidforge.ui.export_dialog import ExportSettings
from rigidforge.ui.joint_dialog import JointSpec, limits_for
from rigidforge.ui.main_window import MainWindow
from rigidforge.viewport.widget import Pick

pytestmark = pytest.mark.gui

mujoco: Any = _mujoco

HEXAPOD = Path(__file__).parent.parent / "data" / "hexapod-leg"
PETG = 1270.0


def _cylinder_pick(window: MainWindow, stem: str, highest: bool) -> Pick:
    """A click on a cylindrical face along z of ``stem``'s main part: the highest one (the
    servo's output spline) or the narrowest (the horn's bore)."""
    doc = window.document
    part = max(
        (p for p in doc.model.parts if stem in p.source.asset),
        key=lambda p: len(doc.faces_world(p.id)),
    )
    faces = [
        f
        for f in doc.faces_world(part.id)
        if f.kind == SurfaceKind.CYLINDER
        and f.direction is not None
        and abs(f.direction[2]) > 0.999
        and f.radius is not None
    ]
    face = (
        max(faces, key=lambda f: f.centroid[2])
        if highest
        else min(faces, key=lambda f: f.radius or 0)
    )
    return Pick(part.id, face.index, face.centroid)


def _spin(window: MainWindow, key: str) -> QDoubleSpinBox:
    field = window.properties.fields[key]
    assert isinstance(field, QDoubleSpinBox)
    return field


def _combo(window: MainWindow, key: str) -> QComboBox:
    field = window.properties.fields[key]
    assert isinstance(field, QComboBox)
    return field


def test_m2_done_definition(qtbot: QtBot, tmp_path: Path) -> None:
    window = MainWindow()
    window.ask = lambda title, text, choices: choices[-1]  # type: ignore[method-assign]
    qtbot.addWidget(window)
    window.show()
    doc = window.document

    # import STEP files in worker processes; the event loop keeps running meanwhile
    window.import_step(HEXAPOD / "xl330-Body.step")
    window.import_step(HEXAPOD / "xl330-drive-horn.step")
    assert window.worker.active_jobs()  # off the UI thread
    ticks: list[float] = []
    started = time.monotonic()
    while len({p.source.asset for p in doc.model.parts}) < 2:
        assert time.monotonic() - started < 120
        QApplication.processEvents()
        ticks.append(time.monotonic())
        qtbot.wait(5)
    assert len(ticks) > 3  # the UI thread kept handling events while the files loaded

    # the part tree and the 3D view show every part
    assert set(window.viewport.parts) == {p.id for p in doc.model.parts}
    assert window.tree.model().rowCount() > 0

    # click a part, then a face: both select, the face reports its surface
    servo_pick = _cylinder_pick(window, "xl330-Body", highest=True)
    window.selection.set({servo_pick.part_id})
    assert window.viewport.highlighted == {servo_pick.part_id}
    window.viewport.show_face(servo_pick.part_id, servo_pick.face_id)
    assert window.viewport.shown_face == (servo_pick.part_id, servo_pick.face_id)

    # a link per file, then a revolute joint snapped to the cylinder axes
    for stem in ("xl330-Body", "xl330-drive-horn"):
        window.selection.set({p.id for p in doc.model.parts if stem in p.source.asset})
        window.edit_actions.do_make_link()
    servo, horn = (link.id for link in doc.model.links)
    parent = window.mate_pick(servo_pick)
    child = window.mate_pick(_cylinder_pick(window, "xl330-drive-horn", highest=False))
    assert parent is not None and child is not None
    assert parent.target.feature.startswith("cylinder") and child.target.feature.startswith(
        "cylinder"
    )
    spec = JointSpec(
        servo, horn, JointType.REVOLUTE, "horn", limits_for(JointType.REVOLUTE, -90, 90, 0.5, 5)
    )
    joint_id = window.add_joint_by_mate(parent, child, spec)
    assert joint_id is not None
    joint = doc.joint(joint_id)
    assert joint is not None and joint.type == JointType.REVOLUTE
    assert abs(joint.axis[2]) == pytest.approx(1.0)  # along the spline and bore axis

    # edit limits, density and mass in the property panel
    window.selection.set({joint_id})
    _spin(window, "limits.upper").setValue(45.0)
    joint = doc.joint(joint_id)
    assert joint is not None and joint.limits is not None
    assert joint.limits.upper == pytest.approx(math.pi / 4)
    issues_before = len(window.validation.issues)
    window.selection.set({p.id for p in doc.model.parts})  # every part at once
    _combo(window, "mass_source").setCurrentText(DENSITY)
    _spin(window, "density").setValue(PETG)
    # mass, CoM, inertia and validation follow live
    assert window.mass.total_mass > 0.0 and not window.mass.issues
    assert len(window.validation.issues) < issues_before
    assert window.physics.fields["model.mass"].text() == f"{window.mass.total_mass * 1000:.3f}"
    horn_part = next(p for p in doc.model.parts if "horn" in p.source.asset)
    window.selection.set({horn_part.id})
    _combo(window, "mass_source").setCurrentText("Measured mass")
    _spin(window, "measured_mass").setValue(1.5)  # g
    total = window.mass.total_mass

    # undo and redo
    window.edit_actions.undo.trigger()
    assert window.mass.total_mass != pytest.approx(total)
    window.edit_actions.redo.trigger()
    assert window.mass.total_mass == pytest.approx(total)

    # save, then reopen with the camera and layout restored
    window.viewport.look_from((1, -1, 1))
    camera = window.viewport.camera_state()
    assert window.files.save_as(tmp_path / "horn")
    project = tmp_path / "horn.rforge"
    saved = doc.model
    window.close()
    again = MainWindow()
    asked: list[tuple[str, str]] = []

    def answer(title: str, text: str, choices: list[str]) -> str:
        asked.append((title, text))
        return choices[-1]

    again.ask = answer  # type: ignore[method-assign]
    qtbot.addWidget(again)
    assert again.files.open(project)
    qtbot.waitUntil(
        lambda: set(again.viewport.parts) == {p.id for p in saved.parts}, timeout=120_000
    )
    assert again.document.model == saved
    restored = again.viewport.camera_state()
    for key in ("position", "focal_point", "view_up"):
        assert restored[key] == pytest.approx(camera[key], abs=1e-9)

    # export URDF and MJCF (the dialog's settings), in a worker
    out = tmp_path / "out"
    again.choose_export_settings = (  # type: ignore[method-assign]
        lambda settings, issues, blocked: ExportSettings(
            out, ("urdf", "mjcf"), True, "stl", "coarse"
        )
    )
    assert again.exporter.open_dialog() is not None
    qtbot.waitUntil(lambda: again.exporter.job is None, timeout=120_000)
    assert asked and asked[-1][0] == "Export Finished", asked
    name = project.stem  # files are named after the project
    mujoco.MjModel.from_xml_path(str(out / f"{name}.xml"))
    urdf = yourdfpy.URDF.load(str(out / f"{name}.urdf"), mesh_dir=str(out))
    assert "horn" in urdf.joint_names
    again.close()
