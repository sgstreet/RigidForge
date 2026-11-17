"""Joint creation by snapping (M2 task 7), headless."""

import math
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("PySide6")

from pytestqt.qtbot import QtBot

from rigidforge.core.kinematics import link_world_transforms
from rigidforge.core.model import JointType
from rigidforge.importers.faces import SurfaceKind
from rigidforge.ui.joint_dialog import JointDialog, JointSpec, limits_for
from rigidforge.ui.main_window import MainWindow
from rigidforge.viewport.widget import Pick

pytestmark = pytest.mark.gui

HEXAPOD = Path(__file__).parent.parent / "data" / "hexapod-leg"


def test_limits_units() -> None:
    revolute = limits_for(JointType.REVOLUTE, -90, 45, 0.5, 2.0)
    assert revolute is not None
    assert (revolute.lower, revolute.upper) == pytest.approx((-math.pi / 2, math.pi / 4))
    assert (revolute.effort, revolute.velocity) == (0.5, 2.0)
    prismatic = limits_for(JointType.PRISMATIC, 0, 10, 5, 0.1)
    assert prismatic is not None and prismatic.upper == pytest.approx(0.01)
    assert limits_for(JointType.FIXED, 0, 1, 1, 1) is None
    assert limits_for(JointType.CONTINUOUS, 0, 1, 1, 1) is None


def test_dialog_defaults_and_spec(qtbot: QtBot) -> None:
    import uuid

    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    dialog = JointDialog(
        [(a, "base"), (b, "arm"), (c, "tip")], b, [a, c], "cylinder r=0.002", "arm_joint"
    )
    qtbot.addWidget(dialog)
    spec = dialog.spec()
    assert (spec.parent, spec.child, spec.type, spec.name) == (
        a,
        b,
        JointType.REVOLUTE,
        "arm_joint",
    )
    assert spec.limits is not None and spec.limits.upper == pytest.approx(math.pi / 2)
    dialog.type_box.setCurrentIndex(dialog.type_box.findData(JointType.FIXED))
    assert not dialog.lower_spin.isEnabled() and dialog.spec().limits is None
    dialog.name_edit.setText(" ")
    assert not dialog.ok_button.isEnabled()


def _window_with_links(qtbot: QtBot) -> MainWindow:
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    window.import_step(HEXAPOD / "xl330-Body.step")
    window.import_step(HEXAPOD / "coxa-frame.step")
    qtbot.waitUntil(lambda: len(window.document.model.parts) == 17, timeout=60_000)
    doc = window.document
    for stem in ("xl330", "coxa"):
        window.selection.set({p.id for p in doc.model.parts if stem in p.source.asset})
        window.edit_actions.do_make_link()
    return window


def _coxa_bore(window: MainWindow) -> tuple[object, int]:
    doc = window.document
    coxa = next(p for p in doc.model.parts if "coxa" in p.source.asset)
    faces = doc.faces_world(coxa.id)
    bore = max((f for f in faces if f.kind == SurfaceKind.CYLINDER), key=lambda f: f.area)
    return coxa, bore.index


def test_joint_snaps_to_a_bore_and_nothing_moves(qtbot: QtBot) -> None:
    window = _window_with_links(qtbot)
    doc = window.document
    servo_link, coxa_link = (lk.id for lk in doc.model.links)
    coxa, bore = _coxa_bore(window)
    before = {d.part_id: d.transform for d in doc.part_displays()}
    assert not window.add_joint_action.isEnabled()
    window._on_viewport_clicked(Pick(coxa.id, bore, (0, 0, 0)), False)  # type: ignore[attr-defined]
    assert window.add_joint_action.isEnabled()
    face = doc.face_info(coxa.id, bore)  # type: ignore[attr-defined]
    assert face is not None and face.origin is not None and face.direction is not None
    spec = JointSpec(
        servo_link,
        coxa_link,
        JointType.REVOLUTE,
        "coxa_yaw",
        limits_for(JointType.REVOLUTE, -90, 90, 0.5, 5.0),
    )
    joint_id = window.add_joint_from_pick(spec)
    assert joint_id is not None and window.selection.ids == {joint_id}
    joint = doc.joint(joint_id)
    assert joint is not None and joint.type == JointType.REVOLUTE and joint.axis == (0.0, 0.0, 1.0)
    assert joint.snap_hint is not None and joint.snap_hint.face_index == bore
    assert joint.snap_hint.feature.startswith("cylinder r=")
    frame = link_world_transforms(doc.model)[coxa_link]
    assert np.allclose(frame[:3, 2], face.direction) and np.allclose(frame[:3, 3], face.origin)
    after = {d.part_id: d.transform for d in doc.part_displays()}
    assert all(np.allclose(before[k], after[k], atol=1e-12) for k in before)
    assert set(window.viewport.joints) == {joint_id}
    assert window.viewport.highlighted_joints == {joint_id}
    model = window.tree.model()
    assert model.index(1, 0).data() == "Joints (1)"
    window.edit_actions.undo.trigger()
    assert doc.model.joints == [] and window.viewport.joints == {}


def test_joint_creation_is_refused_when_it_cannot_work(qtbot: QtBot) -> None:
    window = _window_with_links(qtbot)
    doc = window.document
    servo_link, coxa_link = (lk.id for lk in doc.model.links)
    coxa, bore = _coxa_bore(window)
    spec = JointSpec(servo_link, coxa_link, JointType.FIXED, "mount", None)
    window._on_viewport_clicked(Pick(coxa.id, bore, (0, 0, 0)), False)  # type: ignore[attr-defined]
    assert window.add_joint_from_pick(spec) is not None
    window._on_viewport_clicked(Pick(coxa.id, bore, (0, 0, 0)), False)  # type: ignore[attr-defined]
    assert window.add_joint_from_pick(spec) is None
    assert "already has a parent joint" in window.log_view.toPlainText()
    window.selection.set({coxa.id})  # type: ignore[attr-defined]
    window.edit_actions.do_unassign()
    window._on_viewport_clicked(Pick(coxa.id, bore, (0, 0, 0)), False)  # type: ignore[attr-defined]
    assert window.add_joint_from_pick(spec) is None
    assert "in a link first" in window.log_view.toPlainText()
