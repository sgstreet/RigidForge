"""Joint origins in the GUI (M2 task 10), headless: placing them, joining two of them, the
linked joint following edits, and delete and rename."""

import math
import uuid
from pathlib import Path
from typing import cast

import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDoubleSpinBox, QPushButton
from pytestqt.qtbot import QtBot

from rigidforge.core.joint_origins import find_joint_origin, joint_origin_frame
from rigidforge.core.kinematics import link_world_transforms
from rigidforge.core.model import JointType
from rigidforge.core.transforms import matrix_from_pose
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
    cast(QDoubleSpinBox, panel.fields["adjust.xyz.z"]).setValue(2.0)  # mm
    s, h = _world(window, shaft), _world(window, hub)
    assert s[2, 3] == pytest.approx(_flat_pick(window, "xl330").point[2] + 0.002)
    assert np.allclose(h[:3, 3], s[:3, 3], atol=1e-9)
    x_before = _world(window, shaft)[:3, 0].copy()
    cast(QDoubleSpinBox, panel.fields["adjust.rpy.z"]).setValue(90.0)  # yaw
    s, h = _world(window, shaft), _world(window, hub)
    assert np.allclose(s[:3, 1], -x_before, atol=1e-9)  # turned a quarter about z
    assert np.allclose(h[:3, 3], s[:3, 3], atol=1e-9)
    assert cast(QDoubleSpinBox, panel.fields["adjust.xyz.z"]).value() == pytest.approx(2.0)
    # X +90 turns it in place about the snapped x: the fields follow, the shift stays
    z_before = _world(window, shaft)[:3, 2].copy()
    cast(QPushButton, panel.fields["adjust.x+90"]).click()
    s, h = _world(window, shaft), _world(window, hub)
    assert s[2, 3] == pytest.approx(_flat_pick(window, "xl330").point[2] + 0.002)
    assert not np.allclose(s[:3, 2], z_before) and np.allclose(h[:3, 3], s[:3, 3], atol=1e-9)
    assert cast(QDoubleSpinBox, panel.fields["adjust.xyz.z"]).value() == pytest.approx(2.0)
    reset = panel.findChild(QPushButton, "adjust_reset")
    assert reset is not None and reset.isEnabled()
    reset.click()
    found = find_joint_origin(doc.model, shaft)
    assert found is not None and np.allclose(matrix_from_pose(found[1].adjust), np.eye(4))
    reset = panel.findChild(QPushButton, "adjust_reset")
    assert reset is not None and not reset.isEnabled()
    window.edit_actions.undo.trigger()  # back to the turned frame
    found = find_joint_origin(doc.model, shaft)
    assert found is not None and not np.allclose(matrix_from_pose(found[1].adjust), np.eye(4))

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


def test_link_origins_as_joint_sides(qtbot: QtBot) -> None:
    window = _window(qtbot)
    doc = window.document
    servo_link, coxa_link = (lk.id for lk in doc.model.links)
    # a click on a link origin's sphere selects the link
    window._on_viewport_clicked(OriginPick(coxa_link, link=True), False)
    assert window.selection.ids == {coxa_link}
    shaft = _place(window, _flat_pick(window, "xl330"))
    parent = window.mate_pick(OriginPick(shaft))
    child = window.mate_pick(OriginPick(coxa_link, link=True))
    assert parent is not None and child is not None
    assert child.origin is None and child.link == coxa_link and child.frame is not None
    spec = JointSpec(servo_link, coxa_link, JointType.FIXED, "mount", None)
    joint_id = window.add_joint_by_mate(parent, child, spec)
    joint = doc.joint(joint_id)  # type: ignore[arg-type]
    # the link origin side became a joint origin at the coxa's frame, which the joint links
    # to, so Show Joint Origins shows every joint side (M4 task 9 follow-up)
    assert joint is not None and joint.parent_origin == shaft and joint.child_origin is not None
    made = doc.joint_origin(joint.child_origin)
    assert made is not None and made[0].id == coxa_link
    assert np.allclose(joint_origin_frame(made[1]), np.eye(4))
    assert joint.child_origin in doc.joint_origin_frames()
    s = _world(window, shaft)
    coxa = link_world_transforms(doc.model)[coxa_link]
    assert np.allclose(coxa[:3, 3], s[:3, 3], atol=1e-9)  # the coxa's origin is on the shaft
    assert np.allclose(coxa[:3, :3], s[:3, :3], atol=1e-9)  # axes aligned with a link origin
    # the parent side can be a link origin too; a face on the child mates against it
    assert joint_id is not None
    window.selection.set({joint_id})
    window.edit_actions.do_remove()
    parent = window.mate_pick(OriginPick(servo_link, link=True))
    child = window.mate_pick(_flat_pick(window, "coxa"))
    assert parent is not None and child is not None
    joint_id = window.add_joint_by_mate(parent, child, spec)
    joint = doc.joint(joint_id)  # type: ignore[arg-type]
    assert joint is not None and np.allclose(matrix_from_pose(joint.origin), np.eye(4))
    assert joint.parent_origin is not None and joint.child_origin is None
    servo_origins = doc.link(servo_link).joint_origins  # type: ignore[union-attr]
    assert [o.id for o in servo_origins] == [shaft, joint.parent_origin]
    # a link origin picked again reuses its joint origin
    window.selection.set({joint.id})
    window.edit_actions.do_remove()
    coxa_origins = len(doc.link(coxa_link).joint_origins)  # type: ignore[union-attr]
    parent = window.mate_pick(OriginPick(servo_link, link=True))
    child = window.mate_pick(OriginPick(coxa_link, link=True))
    assert parent is not None and child is not None
    again = doc.joint(window.add_joint_by_mate(parent, child, spec))  # type: ignore[arg-type]
    assert again is not None and again.parent_origin == joint.parent_origin
    assert len(doc.link(coxa_link).joint_origins) == coxa_origins  # type: ignore[union-attr]


def test_a_turned_origin_keeps_its_turn_against_a_link_origin(qtbot: QtBot) -> None:
    """The user's report (2026-11-24): a joint origin turned X +90 twice, then joined to the
    parent's link origin, came out as if never turned, because origins met z opposed."""
    window = _window(qtbot)
    doc = window.document
    servo_link, coxa_link = (lk.id for lk in doc.model.links)
    hub = _place(window, _flat_pick(window, "coxa"))
    window.selection.set({hub})
    for _ in range(2):
        cast(QPushButton, window.properties.fields["adjust.x+90"]).click()
    parent = window.mate_pick(OriginPick(servo_link, link=True))
    child = window.mate_pick(OriginPick(hub))
    assert parent is not None and child is not None
    assert parent.is_link_origin and not child.is_link_origin
    servo = link_world_transforms(doc.model)[servo_link]
    for flip in (False, True):
        spec = JointSpec(servo_link, coxa_link, JointType.FIXED, "mount", None, flip=flip)
        joint_id = window.add_joint_by_mate(parent, child, spec)
        assert joint_id is not None
        h = _world(window, hub)
        assert np.allclose(h[:3, 3], servo[:3, 3], atol=1e-9)  # the hub is on the origin
        if flip:
            assert np.allclose(h[:3, 2], -servo[:3, 2], atol=1e-9)  # Flip opposes z
        else:
            assert np.allclose(h[:3, :3], servo[:3, :3], atol=1e-9)  # the turn is kept
        window.selection.set({joint_id})
        window.edit_actions.do_remove()


def test_the_action_log_records_the_order_of_events(
    qtbot: QtBot, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from rigidforge.app.action_log import LOGGER_NAME

    window = _window(qtbot)
    doc = window.document
    _servo_link, coxa_link = (lk.id for lk in doc.model.links)
    monkeypatch.setattr(window, "add_joint_by_mate", lambda p, c, spec=None: None)  # no dialog
    caplog.set_level("INFO", logger=LOGGER_NAME)
    caplog.clear()
    shaft = _place(window, _flat_pick(window, "xl330"))
    window.selection.set({shaft})
    cast(QPushButton, window.properties.fields["adjust.x+90"]).click()
    window.start_joint()
    window._on_viewport_clicked(OriginPick(shaft), False)
    window._on_viewport_clicked(OriginPick(coxa_link, link=True), False)
    messages = [r.getMessage() for r in caplog.records if r.name == LOGGER_NAME]
    text = "\n".join(messages)
    order = [
        "start add joint origin (face)",
        "click (placing joint origin (face)): part ",
        "edit: Add joint origin",
        "edit: Rotate xl330-Body_origin",
        "rpy (deg) 90.000, 0.000, 0.000",
        "start add joint (Ctrl+J)",
        "click (joint mode): joint origin xl330-Body_origin",
        "joint parent side: joint origin xl330-Body_origin",
        "joint child side: link origin of coxa-frame",
    ]
    positions = [text.find(m) for m in order]
    assert all(p >= 0 for p in positions), list(zip(order, positions, strict=True))
    assert positions == sorted(positions)
    window.edit_actions.undo.trigger()
    window.edit_actions.redo.trigger()
    undo = [r.getMessage() for r in caplog.records if r.getMessage().startswith(("undo", "redo"))]
    assert undo == ["undo: Rotate xl330-Body_origin", "redo: Rotate xl330-Body_origin"]


def test_session_log_file(tmp_path: Path) -> None:
    import logging

    from rigidforge.app.action_log import LOGGER_NAME, action, start_session_log

    path = start_session_log(tmp_path / "state" / "actions.log")
    try:
        action("edit: something", "detail one")
    finally:
        logger = logging.getLogger(LOGGER_NAME)
        for handler in list(logger.handlers):
            handler.close()
            logger.removeHandler(handler)
        logger.propagate = True
    text = path.read_text()
    assert "session start" in text and "edit: something\n    detail one" in text


def test_hiding_a_link_hides_its_joint_origins(qtbot: QtBot) -> None:
    window = _window(qtbot)
    _servo_link, coxa_link = (lk.id for lk in window.document.model.links)
    shaft = _place(window, _flat_pick(window, "xl330"))
    hub = _place(window, _flat_pick(window, "coxa"))
    drawn = window.viewport._origin_frames  # pyright: ignore[reportPrivateUsage]
    assert drawn.keys() == {shaft, hub}
    window.view_state.hide({coxa_link})
    assert window.viewport._origin_frames.keys() == {shaft}  # pyright: ignore[reportPrivateUsage]
    window.view_state.isolate(window.document.model, {coxa_link})  # hides the servo link
    assert window.viewport._origin_frames.keys() == {hub}  # pyright: ignore[reportPrivateUsage]
    window.view_state.set_hidden(set())
    assert window.viewport._origin_frames.keys() == {shaft, hub}  # pyright: ignore[reportPrivateUsage]


def test_origins_picked_as_joint_sides_are_highlighted(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = _window(qtbot)
    viewport = window.viewport
    _servo_link, coxa_link = (lk.id for lk in window.document.model.links)
    shaft = _place(window, _flat_pick(window, "xl330"))
    viewport.set_show_link_origins(True)
    plain = viewport.link_spheres[coxa_link].GetBounds()
    seen: list[frozenset[object]] = []
    monkeypatch.setattr(
        window, "add_joint_by_mate", lambda p, c, spec=None: seen.append(viewport.picked_origins)
    )
    window.start_joint()
    window._on_viewport_clicked(OriginPick(shaft), False)
    assert viewport.picked_origins == {shaft}
    window._on_viewport_clicked(OriginPick(coxa_link, link=True), False)
    assert seen == [{shaft, coxa_link}]  # both lit while the dialog is up
    assert viewport.picked_origins == frozenset()  # and cleared after it
    window.start_joint()
    window._on_viewport_clicked(OriginPick(coxa_link, link=True), False)
    big = viewport.link_spheres[coxa_link].GetBounds()
    assert big[1] - big[0] > 1.4 * (plain[1] - plain[0])  # drawn larger
    window.cancel_joint()
    assert viewport.picked_origins == frozenset()


def test_hovering_outlines_the_face_and_a_click_uses_the_snap_point(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    from rigidforge.importers.snap_points import MeshFaces, snap_points
    from rigidforge.viewport.widget import Hover

    window = _window(qtbot)
    doc, viewport = window.document, window.viewport
    part = max(
        (p for p in doc.model.parts if "coxa" in p.source.asset),
        key=lambda p: len(doc.faces_world(p.id)),
    )
    faces = doc.faces_world(part.id)
    bore = next(f for f in faces if f.kind == SurfaceKind.CYLINDER)
    found = doc.part_mesh(part.id)
    assert found is not None
    points = snap_points(faces, MeshFaces(found[1]), found[2], bore.index)
    assert points[0].label == "centre"
    # Ctrl+J: the outline only
    window.start_joint()
    window._on_viewport_hovered(Hover(Pick(part.id, bore.index, bore.centroid), 10, 10))
    assert viewport.hover_edges is not None and viewport.snap_actors == []
    window.cancel_joint()
    assert viewport.hover_edges is None
    # placing a joint origin: the outline, the snap points, and the one under the cursor
    window.start_joint_origin("face")
    monkeypatch.setattr(viewport, "nearest_on_screen", lambda pts, x, y, reach: 1)  # an end
    window._on_viewport_hovered(Hover(Pick(part.id, bore.index, bore.centroid), 10, 10))
    assert viewport.hover_edges is not None and len(viewport.snap_actors) == len(points)
    window._on_viewport_clicked(Pick(part.id, bore.index, bore.centroid), False)
    (origin_id,) = window.selection.ids
    assert _world(window, origin_id)[:3, 3] == pytest.approx(points[1].point, abs=1e-9)
    assert viewport.hover_edges is None and viewport.snap_actors == []  # mode ended
    # away from every snap point, a click snaps where it lands, as before
    window.start_joint_origin("face")
    monkeypatch.setattr(viewport, "nearest_on_screen", lambda pts, x, y, reach: None)
    window._on_viewport_hovered(Hover(Pick(part.id, bore.index, bore.centroid), 10, 10))
    window._on_viewport_clicked(Pick(part.id, bore.index, bore.centroid), False)
    (origin_id,) = window.selection.ids
    assert bore.origin is not None
    assert _world(window, origin_id)[:3, 3] == pytest.approx(bore.origin, abs=1e-9)


def test_an_empty_link_is_jointed_from_the_tree(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issue 16: while making a joint, a link or joint origin clicked in the project tree is a
    side, and an empty link's origin is drawn even with link origins hidden."""
    from rigidforge.app.mating import MatePick
    from rigidforge.ui.project_tree import ID_ROLE

    window = _window(qtbot)
    doc = window.document
    servo_link = doc.model.links[0].id
    shaft = _place(window, _flat_pick(window, "xl330"))
    tool = window.edit_actions.do_add_link()
    assert tool is not None
    calls: list[tuple[MatePick, MatePick]] = []
    monkeypatch.setattr(window, "add_joint_by_mate", lambda p, c, spec=None: calls.append((p, c)))

    def row(item_id: uuid.UUID) -> object:
        model = window.tree.model()
        found = model.match(
            model.index(0, 0), ID_ROLE, str(item_id), 1, Qt.MatchFlag.MatchRecursive
        )
        assert found, item_id
        return found[0]

    assert not window.link_origins_action.isChecked()
    window.start_joint()
    assert tool in window.viewport.link_spheres and servo_link not in window.viewport.link_spheres
    window._tree_clicked(row(shaft))  # type: ignore[arg-type]
    assert "child" in window.statusBar().currentMessage()
    window._tree_clicked(row(tool))  # type: ignore[arg-type]
    assert not window.joint_mode and len(calls) == 1
    parent, child = calls[0]
    assert parent.origin == shaft and child.link == tool and child.is_link_origin
    assert tool not in window.viewport.link_spheres  # drawn only while making a joint
    # outside joint mode, a tree click only selects
    window._tree_clicked(row(tool))  # type: ignore[arg-type]
    assert len(calls) == 1


def test_tree_picks_ignore_file_rows_and_checkboxes(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PR 19 review: while making a joint, a file or sub-assembly row is not a side (it used
    to raise), a click on a row's checkbox only hides or shows it, and an empty link added
    meanwhile has its origin drawn."""
    from PySide6.QtCore import QModelIndex, QPoint
    from PySide6.QtTest import QTest

    from rigidforge.ui.project_tree import ASSEMBLY, ID_ROLE, KIND_ROLE

    window = _window(qtbot)
    tree = window.tree
    model = tree.model()
    tree.expandAll()
    calls: list[object] = []
    monkeypatch.setattr(window, "_joint_click", lambda pick: calls.append(pick))
    window.start_joint()

    def rows(parent: QModelIndex) -> list[QModelIndex]:
        found = []
        for r in range(model.rowCount(parent)):
            index = model.index(r, 0, parent)
            found += [index, *rows(index)]
        return found

    files = [i for i in rows(QModelIndex()) if i.data(KIND_ROLE) == ASSEMBLY]
    assert files
    window._tree_clicked(files[0])  # a key such as link:<uuid>:file:<sha>:xl330-Body.step
    assert not calls and window.joint_mode

    link = window.document.model.links[0].id
    (index,) = [i for i in rows(QModelIndex()) if i.data(ID_ROLE) == str(link)]
    tree.scrollTo(index)
    rect = tree.visualRect(index)
    box = next(
        QPoint(x, rect.center().y())
        for x in range(rect.left(), rect.right())
        if tree.on_check_indicator(index, QPoint(x, rect.center().y()))
    )
    QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=box)
    assert link in window.view_state.hidden and not calls  # hidden, not picked
    # the expand arrow (left of the row's rect) only collapses or expands the row
    assert tree.isExpanded(index)
    arrow = QPoint(rect.left() - tree.indentation() // 2, rect.center().y())
    QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=arrow)
    assert not tree.isExpanded(index) and not calls
    tree.expand(index)
    # a press on the checkbox that drifts off it before release toggles nothing in Qt, and
    # is not a pick either
    off = QPoint(box.x() + rect.height(), box.y())
    assert not tree.on_check_indicator(index, off) and rect.contains(off)
    QTest.mousePress(tree.viewport(), Qt.MouseButton.LeftButton, pos=box)
    QTest.mouseRelease(tree.viewport(), Qt.MouseButton.LeftButton, pos=off)
    assert not calls and link in window.view_state.hidden  # still hidden: no toggle
    text = QPoint(rect.right() - 2, rect.center().y())
    assert not tree.on_check_indicator(index, text)
    QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=text)
    assert len(calls) == 1

    tool = window.edit_actions.do_add_link()
    assert tool is not None and window.joint_mode
    assert tool in window.viewport.link_spheres
    window.document.undo_stack.undo()
    assert tool not in window.viewport.link_spheres


def test_right_click_menus_are_deleted_when_closed(qtbot: QtBot) -> None:
    """PR 19 review: a menu built for one right click goes once it closes."""
    import shiboken6
    from PySide6.QtCore import QCoreApplication, QEvent, QPoint

    from rigidforge.ui.menus import popup

    window = _window(qtbot)
    menu = window.context_menu("tree")
    popup(menu, QPoint(0, 0))
    menu.hide()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not shiboken6.isValid(menu)
    assert window.edit_actions.add_link.parent() is not None  # shared actions survive
