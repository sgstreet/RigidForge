"""Joint origins in the GUI (M2 task 10), headless: placing them, joining two of them, the
linked joint following edits, and delete and rename."""

import math
import uuid
from pathlib import Path
from typing import cast

import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QDoubleSpinBox, QPushButton
from pytestqt.qtbot import QtBot

from rigidforge.core.joint_origins import find_joint_origin
from rigidforge.core.model import JointType
from rigidforge.importers.faces import SurfaceKind
from rigidforge.ui.joint_dialog import JointSpec, limits_for
from rigidforge.ui.main_window import MainWindow
from rigidforge.viewport.widget import OriginPick, Pick

pytestmark = pytest.mark.gui

HEXAPOD = Path(__file__).parent.parent / "data" / "hexapod-leg"


def _window(qtbot: QtBot) -> MainWindow:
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


def _flat_pick(window: MainWindow, stem: str, up: bool = True) -> Pick:
    """A click on the highest upward (or lowest downward) flat face of ``stem``'s main part."""
    doc = window.document
    part = max(
        (p for p in doc.model.parts if stem in p.source.asset),
        key=lambda p: len(doc.faces_world(p.id)),
    )
    sign = 1.0 if up else -1.0
    faces = [
        f
        for f in doc.faces_world(part.id)
        if f.kind == SurfaceKind.PLANE and f.direction is not None and sign * f.direction[2] > 0.999
    ]
    face = max(faces, key=lambda f: (sign * f.centroid[2], f.area))
    return Pick(part.id, face.index, face.centroid)


def _place(window: MainWindow, pick: Pick) -> uuid.UUID:
    window.start_joint_origin("face")
    assert window.origin_mode == "face" and window.cancel_joint_action.isEnabled()
    window._on_viewport_clicked(pick, False)
    assert window.origin_mode is None
    (origin_id,) = window.selection.ids
    return origin_id


def _world(window: MainWindow, origin_id: uuid.UUID) -> np.ndarray:
    world = window.document.joint_origin_world(origin_id)
    assert world is not None
    return world


def test_place_origins_and_join_them(qtbot: QtBot) -> None:
    window = _window(qtbot)
    doc = window.document
    servo_link, coxa_link = (lk.id for lk in doc.model.links)
    shaft = _place(window, _flat_pick(window, "xl330"))
    hub = _place(window, _flat_pick(window, "coxa"))
    assert set(window.viewport.origin_spheres) == {shaft, hub}
    found = find_joint_origin(doc.model, shaft)
    assert found is not None and found[0].id == servo_link
    assert found[1].snap_hint is not None
    assert np.allclose(_world(window, shaft)[:3, 2], (0, 0, 1))  # z out of the top face
    # an origin pick in normal mode selects it
    window._on_viewport_clicked(OriginPick(shaft), False)
    assert window.selection.ids == {shaft}
    window._on_viewport_clicked(OriginPick(hub), True)
    assert window.selection.ids == {shaft, hub}

    parent = window.mate_pick(OriginPick(shaft))
    child = window.mate_pick(OriginPick(hub))
    assert parent is not None and child is not None and parent.origin == shaft
    spec = JointSpec(
        servo_link,
        coxa_link,
        JointType.REVOLUTE,
        "yaw",
        limits_for(JointType.REVOLUTE, -90, 90, 0.5, 5.0),
    )
    joint_id = window.add_joint_by_mate(parent, child, spec)
    assert joint_id is not None
    joint = doc.joint(joint_id)
    assert joint is not None and (joint.parent_origin, joint.child_origin) == (shaft, hub)
    assert joint.snap_hint is None and joint.child_snap_hint is None
    s, h = _world(window, shaft), _world(window, hub)
    assert np.allclose(h[:3, 3], s[:3, 3], atol=1e-9)
    assert np.allclose(h[:3, 2], -s[:3, 2], atol=1e-9)  # z axes opposed

    # the linked joint follows an edit made in the property panel
    window.selection.set({shaft})
    panel = window.properties
    cast(QDoubleSpinBox, panel.fields["offset.z"]).setValue(2.0)  # mm
    s, h = _world(window, shaft), _world(window, hub)
    assert s[2, 3] == pytest.approx(_flat_pick(window, "xl330").point[2] + 0.002)
    assert np.allclose(h[:3, 3], s[:3, 3], atol=1e-9)
    x_before = _world(window, shaft)[:3, 0].copy()
    cast(QDoubleSpinBox, panel.fields["angle"]).setValue(90.0)
    s, h = _world(window, shaft), _world(window, hub)
    assert np.allclose(s[:3, 1], -x_before, atol=1e-9)  # turned a quarter about z
    assert np.allclose(h[:3, 3], s[:3, 3], atol=1e-9)
    reset = panel.findChild(QPushButton, "reset_to_snap")
    assert reset is not None and reset.isEnabled()
    reset.click()
    found = find_joint_origin(doc.model, shaft)
    assert found is not None and (found[1].offset, found[1].angle) == ((0.0, 0.0, 0.0), 0.0)
    window.edit_actions.undo.trigger()  # back to offset and angle
    found = find_joint_origin(doc.model, shaft)
    assert found is not None and found[1].angle == pytest.approx(math.pi / 2)

    # the joint form shows the linked anchors read-only
    window.selection.set({joint_id})
    assert "origin.xyz.x" not in panel.fields and "anchor.xyz.x" not in panel.fields

    # rename and delete; deleting keeps the joint where it is
    window.selection.set({hub})
    window.edit_actions.do_rename("horn_hub")
    assert find_joint_origin(doc.model, hub)[1].name == "horn_hub"  # type: ignore[index]
    coxa_parts = {p.id for p in doc.parts_of_link(coxa_link)}
    before = {d.part_id: d.transform for d in doc.part_displays() if d.part_id in coxa_parts}
    window.edit_actions.do_remove()
    assert find_joint_origin(doc.model, hub) is None
    joint = doc.joint(joint_id)
    assert joint is not None and joint.child_origin is None
    assert set(window.viewport.origin_spheres) == {shaft}
    after = {d.part_id: d.transform for d in doc.part_displays() if d.part_id in coxa_parts}
    assert all(np.allclose(before[k], after[k]) for k in before)  # the child did not move


def test_origin_between_two_parallel_faces(qtbot: QtBot) -> None:
    window = _window(qtbot)
    top, bottom = _flat_pick(window, "coxa"), _flat_pick(window, "coxa", up=False)
    window.start_joint_origin("between")
    window._on_viewport_clicked(top, False)
    assert window.origin_mode == "between" and "parallel" in window.statusBar().currentMessage()
    window._on_viewport_clicked(bottom, False)
    assert window.origin_mode is None
    (origin_id,) = window.selection.ids
    world = window.document.joint_origin_world(origin_id)
    assert world is not None
    assert world[2, 3] == pytest.approx((top.point[2] + bottom.point[2]) / 2, abs=1e-9)
    assert np.allclose(world[:3, 2], (0, 0, 1))
    assert math.isclose(world[0, 3], top.point[0], abs_tol=1e-9)


def test_cancel_and_refusals(qtbot: QtBot) -> None:
    window = _window(qtbot)
    window.start_joint_origin("face")
    window.cancel_joint()
    assert window.origin_mode is None and not window.cancel_joint_action.isEnabled()
    window.start_joint_origin("between")
    window._on_viewport_clicked(_flat_pick(window, "coxa"), False)
    window._on_viewport_clicked(_flat_pick(window, "xl330"), False)  # another link
    assert "same link" in window.log_view.toPlainText() and window.origin_mode == "between"
    window.cancel_joint()
    pick = _flat_pick(window, "coxa")
    window.selection.set({pick.part_id})
    window.edit_actions.do_unassign()
    window.start_joint_origin("face")
    window._on_viewport_clicked(pick, False)
    assert "not in a link" in window.log_view.toPlainText()
    assert window.document.joint_origin_frames() == {}
