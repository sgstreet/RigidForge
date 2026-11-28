"""Hiding links and parts (M2, requested during task 7 checks), headless."""

import uuid
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from rigidforge.app.workspace import WORKSPACE_FILE
from rigidforge.core import edits
from rigidforge.core.model import Part, PartSource, RobotModel, SourceKind
from rigidforge.ui.view_state import ViewState
from rigidforge.viewport.scene import PartDisplay
from rigidforge.viewport.widget import Viewport

pytestmark = pytest.mark.gui

HEXAPOD = Path(__file__).parent.parent / "data" / "hexapod-leg"


def _model() -> RobotModel:
    source = PartSource(kind=SourceKind.STEP, asset="a.step", sha256="0" * 64)
    model = RobotModel(name="m", parts=[Part(name=f"p{i}", source=source) for i in range(4)])
    edits.make_link_from_parts(model, [model.parts[0].id, model.parts[1].id], "a")
    return model


def test_view_state_rules(qtbot: QtBot) -> None:
    model = _model()
    link = model.links[0]
    p0, p1, p2, p3 = (p.id for p in model.parts)
    view = ViewState()
    seen: list[None] = []
    view.changed.connect(lambda: seen.append(None))
    view.hide({link.id})
    assert view.visible_parts(model) == {p2, p3}  # the link hides its parts
    view.hide({link.id})
    assert len(seen) == 1  # no change, no signal
    view.show({link.id})
    view.hide({p3})
    assert view.visible_parts(model) == {p0, p1, p2}
    view.isolate(model, {p0})
    assert view.visible_parts(model) == {p0}
    view.isolate(model, {link.id})
    assert view.visible_parts(model) == {p0, p1}
    view.show_all()
    assert view.visible_parts(model) == {p0, p1, p2, p3}
    view.hide({uuid.uuid4(), p2})
    view.prune({p.id for p in model.parts})
    assert view.hidden == {p2}


def _box(offset_z: float) -> PartDisplay:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox

    from rigidforge.importers.tessellation import tessellate

    mesh = tessellate(BRepPrimAPI_MakeBox(0.02, 0.02, 0.01).Shape())
    transform = np.eye(4)
    transform[2, 3] = offset_z
    return PartDisplay(uuid.uuid4(), "box", "box", mesh, None, transform)


def test_hidden_parts_are_not_drawn_or_picked(qtbot: QtBot) -> None:
    viewport = Viewport()
    qtbot.addWidget(viewport)
    viewport.resize(600, 600)
    viewport.show()
    qtbot.waitExposed(viewport)
    lower, upper = _box(0.0), _box(0.02)  # stacked; the camera looks down -z
    viewport.sync([lower, upper])
    viewport.plotter.view_xy()
    viewport.plotter.reset_camera()
    x, y = (int(v / 2) for v in viewport.plotter.window_size)
    assert viewport.pick_part(x, y) == upper.part_id
    viewport.set_visible({lower.part_id})
    assert not viewport.parts[upper.part_id].actor.GetVisibility()
    assert viewport.pick_part(x, y) == lower.part_id  # reaches the part behind
    bounds = viewport.scene_bounds()
    assert bounds is not None and bounds[5] == pytest.approx(0.01)  # fits the visible part
    viewport.set_visible(None)
    assert viewport.pick_part(x, y) == upper.part_id
    viewport.close_viewport()


def _window(qtbot: QtBot, project: Path | None = None):  # type: ignore[no-untyped-def]
    from rigidforge.ui.main_window import MainWindow

    window = MainWindow(project)
    qtbot.addWidget(window)
    window.show()
    window.import_step(HEXAPOD / "xl330-Body.step")
    qtbot.waitUntil(lambda: bool(window.document.model.parts), timeout=60_000)
    return window


def test_hide_isolate_show_all_and_tree_checkboxes(qtbot: QtBot) -> None:
    window = _window(qtbot)
    doc, viewport = window.document, window.viewport
    parts = [p.id for p in doc.model.parts]
    window.selection.set(set(parts[:8]))
    link = window.edit_actions.do_make_link()
    assert link is not None
    window.selection.set({link})
    window.hide_selected()
    assert window.selection.ids == {link}  # kept, so Unhide can restore it
    assert {pid for pid in parts if viewport.is_visible(pid)} == set(parts[8:])
    (row,) = window.tree._items[link]
    assert row.checkState() == Qt.CheckState.Unchecked
    child_rows = [window.tree._items[pid][0] for pid in parts[:8]]
    assert all(r.checkState() == Qt.CheckState.Checked for r in child_rows)  # own state kept
    row.setCheckState(Qt.CheckState.Checked)  # ticking the box shows the link again
    assert window.view_state.hidden == frozenset()
    window.selection.set({link})
    window.hide_action.trigger()  # H hides, and H again shows the selection
    assert window.view_state.hidden == frozenset({link})
    assert window.hide_action.text() == "S&how Selected"
    window.hide_action.trigger()
    assert window.view_state.hidden == frozenset()
    window.selection.set({parts[9]})
    window.isolate_selected()
    assert {pid for pid in parts if viewport.is_visible(pid)} == {parts[9]}
    window.selection.set({parts[10]})
    window.hide_action.trigger()  # H on a hidden part: only that part comes back
    assert {pid for pid in parts if viewport.is_visible(pid)} == {parts[9], parts[10]}
    window.selection.set({parts[0]})  # a part hidden through its link: unhides the link
    window.hide_action.trigger()
    assert viewport.is_visible(parts[0]) and link not in window.view_state.hidden
    window.unhide_action.trigger()  # Show All (Ctrl+Shift+H)
    assert all(viewport.is_visible(pid) for pid in parts)


def test_hidden_items_round_trip_through_workspace(qtbot: QtBot, tmp_path: Path) -> None:
    import json

    window = _window(qtbot, tmp_path)
    part = window.document.model.parts[3].id
    window.view_state.hide({part})
    window.close()
    saved = json.loads((tmp_path / WORKSPACE_FILE).read_text())
    assert saved["hidden"] == [str(part)]


def test_file_and_sub_assembly_rows_have_tristate_visibility(qtbot: QtBot) -> None:
    window = _window(qtbot)
    tree, view = window.tree, window.view_state
    model = tree.model()
    file_node = model.index(0, 0, model.index(2, 0))
    file_item = model.itemFromIndex(file_node)  # type: ignore[attr-defined]
    assert file_item.isCheckable() and file_item.checkState() == Qt.CheckState.Checked
    connector = model.index(model.rowCount(file_node) - 1, 0, file_node)
    connector_item = model.itemFromIndex(connector)  # type: ignore[attr-defined]
    connector_item.setCheckState(Qt.CheckState.Unchecked)  # hides its 4 parts
    parts = window.document.model.parts
    assert {p.id for p in parts[-4:]} <= view.hidden
    assert file_item.checkState() == Qt.CheckState.PartiallyChecked
    file_item.setCheckState(Qt.CheckState.Checked)  # shows everything again
    assert view.hidden == frozenset()
    assert connector_item.checkState() == Qt.CheckState.Checked
    file_item.setCheckState(Qt.CheckState.Unchecked)
    assert all(not window.viewport.is_visible(p.id) for p in parts)


def test_link_origins_option_follows_links_and_round_trips(qtbot: QtBot, tmp_path: Path) -> None:
    import json

    window = _window(qtbot, tmp_path)
    doc = window.document
    parts = [p.id for p in doc.model.parts]
    window.selection.set(set(parts[:8]))
    first = window.edit_actions.do_make_link()
    window.selection.set(set(parts[8:]))
    second = window.edit_actions.do_make_link()
    assert first and second
    window.link_origins_action.trigger()
    assert window.viewport.show_link_origins and window.viewport.origin_count == 2
    window.view_state.hide({first})
    assert window.viewport.origin_count == 1  # hidden links have no triad
    window.close()
    assert json.loads((tmp_path / WORKSPACE_FILE).read_text())["show_link_origins"] is True


def test_joints_can_be_hidden_like_links(qtbot: QtBot) -> None:
    from rigidforge.core import edits

    window = _window(qtbot)
    doc = window.document
    parts = [p.id for p in doc.model.parts]
    window.selection.set(set(parts[:8]))
    base = window.edit_actions.do_make_link()
    window.selection.set(set(parts[8:]))
    arm = window.edit_actions.do_make_link()
    assert base and arm
    joint = doc.execute("j", lambda m: edits.add_joint(m, base, arm))
    assert set(window.viewport.joints) == {joint.id}
    (row,) = window.tree._items[joint.id]
    assert row.isCheckable() and row.checkState() == Qt.CheckState.Checked
    row.setCheckState(Qt.CheckState.Unchecked)  # the tree checkbox hides the triad
    assert joint.id in window.view_state.hidden and window.viewport.joints == {}
    window.selection.set({joint.id})
    window.hide_action.trigger()  # the joint is hidden: H shows it
    assert set(window.viewport.joints) == {joint.id}
    window.hide_selected()  # H works on joints too
    assert window.viewport.joints == {}
    window.selection.set({parts[0]})
    window.isolate_selected()  # isolating parts leaves the hidden joint hidden
    assert joint.id in window.view_state.hidden
    doc.execute("rename", lambda m: edits.set_fields(m, base, name="frame"))
    assert window.viewport.joints == {}  # still hidden after a model change


def test_shift_h_isolates_and_shift_h_again_shows_everything(qtbot: QtBot) -> None:
    window = _window(qtbot)
    parts = [p.id for p in window.document.model.parts]
    window.selection.set({parts[0]})
    assert not window.unhide_action.isEnabled()  # nothing hidden: Show All has no job
    window.isolate_action.trigger()
    assert window.isolate_action.text() == "&End Isolation" and window.unhide_action.isEnabled()
    assert not window.isolate_action.isCheckable()
    assert window.view_state.visible_parts(window.document.model) == {parts[0]}
    window.isolate_action.trigger()  # again: everything comes back
    assert window.view_state.hidden == frozenset()
    assert window.isolate_action.text() == "&Isolate Selected"
    window.isolate_action.trigger()
    window.selection.set({parts[1]})
    window.hide_action.trigger()  # another change ends the isolation state
    assert window.isolate_action.text() == "&Isolate Selected"
    window.isolate_action.trigger()  # so Shift+H isolates the new selection
    assert window.view_state.visible_parts(window.document.model) == {parts[1]}


def test_tree_text_follows_a_light_dark_switch(qtbot: QtBot) -> None:
    """2026-11-28 user report: after switching the desktop to dark, the tree's part names
    vanished, as each row kept light mode's black."""
    from PySide6.QtGui import QColor, QPalette

    from rigidforge.ui.document import ProjectDocument
    from rigidforge.ui.project_tree import ProjectTree
    from rigidforge.ui.selection import SelectionModel

    doc = ProjectDocument()
    doc.set_model(_model())
    view = ViewState()
    tree = ProjectTree(doc, SelectionModel(), view)
    qtbot.addWidget(tree)
    model = doc.model
    link = model.links[0].id
    view.hide({link})
    hidden_part, shown_part = model.parts[0].id, model.parts[2].id
    role = Qt.ItemDataRole.ForegroundRole

    def colour(item_id: uuid.UUID) -> object:
        return tree._items[item_id][0].data(role)

    assert colour(shown_part) is None  # the view's own text colour
    dark = QPalette(QColor("#303030"))
    dark.setColor(QPalette.ColorRole.Text, QColor("#ffffff"))
    dark.setColor(QPalette.ColorRole.PlaceholderText, QColor("#909090"))
    tree.setPalette(dark)
    assert colour(shown_part) is None
    grey = colour(hidden_part)
    assert grey is not None and grey.color() == QColor("#909090")  # type: ignore[attr-defined]
