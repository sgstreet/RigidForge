"""Main window and dock layout, headless (M2 task 1). Rendering and feel are checked by hand."""

import json
import os
import uuid
from pathlib import Path

import pytest

pytest.importorskip("PySide6")  # without the gui extra this module skips instead of erroring

from PySide6.QtCore import Qt
from pytestqt.qtbot import QtBot

from rigidforge.app.workspace import WORKSPACE_FILE, Workspace, encode_blob, save_workspace
from rigidforge.ui.app import main
from rigidforge.ui.main_window import DOCKS, MainWindow, dock_object_name

pytestmark = pytest.mark.gui


def _window(qtbot: QtBot, project: Path | None = None) -> MainWindow:
    window = MainWindow(project)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitExposed(window)
    return window


def test_qt_api_is_pyside6() -> None:
    import qtpy

    assert os.environ["QT_API"] == "pyside6"
    assert qtpy.API_NAME == "PySide6"


def test_docks_and_default_areas(qtbot: QtBot) -> None:
    window = _window(qtbot)
    assert window.windowTitle() == "RigidForge"
    for spec in DOCKS:
        dock = window.docks[spec.key]
        assert dock.objectName() == dock_object_name(spec.key)
        assert window.dockWidgetArea(dock) == spec.area
        assert dock.isVisible() or window.tabifiedDockWidgets(dock)
    assert window.docks["physics"] in window.tabifiedDockWidgets(window.docks["properties"])
    assert window.centralWidget() is window.viewport


def test_layout_round_trips_through_workspace_json(qtbot: QtBot, tmp_path: Path) -> None:
    project = tmp_path / "arm.rforge"
    project.mkdir()
    first = _window(qtbot, project)
    assert first.windowTitle() == "arm.rforge - RigidForge"
    first.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, first.docks["physics"])
    first.docks["log"].hide()
    first.close()
    assert (project / WORKSPACE_FILE).exists()

    second = _window(qtbot, project)
    assert second.dockWidgetArea(second.docks["physics"]) == Qt.DockWidgetArea.LeftDockWidgetArea
    assert second.docks["log"].isHidden()
    assert not second.docks["validation"].isHidden()


def test_panels_stay_in_place_and_tabs_name_them(qtbot: QtBot, tmp_path: Path) -> None:
    """2026-11-28, at the user's request: on Wayland a floating panel could not be moved,
    so panels do not float, close or move (splitters still resize them), a layout saved
    while one floated reopens with it docked, and tabbed panels have no title bar of their
    own, since the tab names them."""
    from PySide6.QtWidgets import QDockWidget

    from rigidforge.ui.main_window import TABBED_DOCKS

    feature = QDockWidget.DockWidgetFeature
    first = _window(qtbot, tmp_path)
    for key, dock in first.docks.items():
        assert dock.features() == feature.NoDockWidgetFeatures
        bar = dock.titleBarWidget()
        assert (bar is not None and bar.sizeHint().height() <= 0) == (key in TABBED_DOCKS), key
    assert first.docks["project"].titleBarWidget() is None  # alone: keeps its title
    log = first.docks["log"]
    log.setFeatures(feature.DockWidgetFloatable)  # as an older version allowed
    log.setFloating(True)
    first.close()
    second = _window(qtbot, tmp_path)
    assert not any(dock.isFloating() for dock in second.docks.values())


def test_close_keeps_other_workspace_state(qtbot: QtBot, tmp_path: Path) -> None:
    joint = uuid.uuid4()
    save_workspace(tmp_path, Workspace(joint_sliders={joint: 0.5}))
    data = json.loads((tmp_path / WORKSPACE_FILE).read_text())
    data["future_panel"] = [1]
    (tmp_path / WORKSPACE_FILE).write_text(json.dumps(data))
    window = _window(qtbot, tmp_path)
    window.close()
    saved = json.loads((tmp_path / WORKSPACE_FILE).read_text())
    assert saved["joint_sliders"] == {str(joint): 0.5}
    assert set(saved["camera"]) >= {"position", "focal_point", "view_up"}
    assert saved["future_panel"] == [1]
    assert saved["window_state"]


def test_reset_layout_restores_defaults(qtbot: QtBot) -> None:
    window = _window(qtbot)
    window.addDockWidget(Qt.DockWidgetArea.TopDockWidgetArea, window.docks["project"])
    window.docks["validation"].hide()
    window.reset_layout()
    assert window.dockWidgetArea(window.docks["project"]) == Qt.DockWidgetArea.LeftDockWidgetArea
    assert not window.docks["validation"].isHidden()


def test_bad_workspace_opens_with_defaults_and_logs(qtbot: QtBot, tmp_path: Path) -> None:
    (tmp_path / WORKSPACE_FILE).write_text("{broken")
    window = _window(qtbot, tmp_path)
    assert "using defaults" in window.log_view.toPlainText()
    assert window.dockWidgetArea(window.docks["project"]) == Qt.DockWidgetArea.LeftDockWidgetArea


def test_unusable_layout_blob_is_ignored(qtbot: QtBot, tmp_path: Path) -> None:
    save_workspace(tmp_path, Workspace(window_state=encode_blob(b"garbage")))
    window = _window(qtbot, tmp_path)
    assert "default layout" in window.log_view.toPlainText()
    assert window.dockWidgetArea(window.docks["project"]) == Qt.DockWidgetArea.LeftDockWidgetArea


def test_no_project_does_not_write(qtbot: QtBot, tmp_path: Path) -> None:
    window = _window(qtbot)
    assert window.save_workspace() is False


def test_cli_rejects_missing_project(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main([str(tmp_path / "nope.rforge")])
    assert exc.value.code == 2
    assert "not a project file or folder" in capsys.readouterr().err


def test_style_and_logging_rules(qtbot: QtBot) -> None:
    from PySide6.QtCore import QLoggingCategory
    from PySide6.QtWidgets import QApplication

    from rigidforge.ui.style import apply_style, gnome_stylesheet, install_logging_rules

    install_logging_rules()
    # The PySide6 stub says bytes, but the runtime only accepts str.
    category = QLoggingCategory("qt.qpa.wayland.textinput")  # pyright: ignore[reportArgumentType]
    assert not category.isWarningEnabled()
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    apply_style(app)
    assert app.styleSheet() == gnome_stylesheet(app.palette())  # the default look
    window = _window(qtbot)
    for spec in DOCKS:
        if spec.key not in ("log", "project"):
            assert spec.empty_text
    assert window.docks["project"].width() >= 250


HEXAPOD = Path(__file__).parent.parent / "data" / "hexapod-leg"


def test_import_step_runs_in_the_worker(qtbot: QtBot) -> None:
    window = _window(qtbot)
    window.import_step(HEXAPOD / "xl330-drive-horn.step")
    assert window.progress_bar.isVisible()
    qtbot.waitUntil(lambda: bool(window.document.model.parts), timeout=60_000)
    assert "Loaded xl330-drive-horn.step" in window.log_view.toPlainText()
    assert not window.progress_bar.isVisible()


def test_import_can_be_cancelled_and_bad_file_fails(qtbot: QtBot, tmp_path: Path) -> None:
    window = _window(qtbot)
    bad = tmp_path / "bad.step"
    bad.write_text("not a step file")
    window.import_step(bad)
    qtbot.waitUntil(lambda: "failed" in window.log_view.toPlainText(), timeout=60_000)
    window.import_step(HEXAPOD / "xl330-Body.step")
    window.cancel_imports()
    qtbot.waitUntil(lambda: "cancelled" in window.log_view.toPlainText(), timeout=10_000)
    assert not window.document.model.parts
    assert not window.cancel_button.isVisible()


def test_imported_parts_appear_in_the_viewport(qtbot: QtBot) -> None:
    window = _window(qtbot)
    window.import_step(HEXAPOD / "xl330-Body.step")
    qtbot.waitUntil(lambda: bool(window.document.model.parts), timeout=60_000)
    assert len(window.viewport.parts) == 16
    bounds = window.viewport.scene_bounds()
    assert bounds is not None
    centre = (bounds[0::2] + bounds[1::2]) / 2
    assert window.viewport.plotter.camera.focal_point == pytest.approx(tuple(centre))


def test_camera_round_trips_through_workspace_json(qtbot: QtBot, tmp_path: Path) -> None:
    first = _window(qtbot, tmp_path)
    camera = first.viewport.plotter.camera
    camera.position = (0.3, -0.2, 0.25)
    camera.focal_point = (0.01, 0.02, 0.0)
    camera.up = (0.0, 0.0, 1.0)
    saved = first.viewport.camera_state()
    first.close()
    second = _window(qtbot, tmp_path)
    restored = second.viewport.camera_state()
    assert restored.keys() == saved.keys()
    for key, value in saved.items():
        assert restored[key] == pytest.approx(value)


def test_tree_and_viewport_share_the_selection(qtbot: QtBot) -> None:
    from rigidforge.viewport.widget import Pick

    window = _window(qtbot)
    window.import_step(HEXAPOD / "xl330-Body.step")
    qtbot.waitUntil(lambda: bool(window.document.model.parts), timeout=60_000)
    parts = window.document.model.parts
    assert len(window.tree.selected_ids()) == 0
    window._on_viewport_clicked(Pick(parts[2].id, 0, (0, 0, 0)), False)  # a viewport click
    assert window.selection.ids == {parts[2].id}
    assert window.tree.selected_ids() == {parts[2].id}
    assert window.viewport.highlighted == {parts[2].id}
    assert window.picked_face is not None and window.viewport.shown_face == (parts[2].id, 0)
    assert ", face 0: " in window.statusBar().currentMessage()
    window._on_viewport_clicked(Pick(parts[5].id, 0, (0, 0, 0)), True)  # Ctrl-click adds
    assert window.tree.selected_ids() == {parts[2].id, parts[5].id}
    assert window.picked_face is None and window.viewport.shown_face is None
    window._on_viewport_clicked(None, False)  # click on empty space clears
    assert window.selection.ids == frozenset()
    assert window.viewport.highlighted == frozenset()


def test_picked_face_is_described_in_world_coordinates(qtbot: QtBot) -> None:
    from rigidforge.importers.faces import SurfaceKind
    from rigidforge.viewport.widget import Pick

    window = _window(qtbot)
    window.import_step(HEXAPOD / "xl330-Body.step")
    qtbot.waitUntil(lambda: bool(window.document.model.parts), timeout=60_000)
    doc = window.document
    for part in doc.model.parts:
        loaded = doc.geometry[part.source.sha256]
        leaf = loaded.leaf_at(part.source.assembly_path)
        assert leaf is not None
        faces = loaded.product_of(leaf).faces
        cylinders = [f for f in faces if f.kind == SurfaceKind.CYLINDER]
        if cylinders:
            break
    face = cylinders[0]
    window._on_viewport_clicked(Pick(part.id, face.index, (0, 0, 0)), False)
    assert window.picked_face is not None
    _, _, world = window.picked_face
    expected = face.transformed(leaf.transform)
    assert world.origin == pytest.approx(expected.origin)
    assert world.direction == pytest.approx(expected.direction)
    assert "cylinder r" in window.statusBar().currentMessage()
    assert window.viewport.face_aid is None  # selecting: no axis line (M4 task 9)
    window._set_joint_mode(True)
    window._set_picked_face(window.picked_face)
    assert window.viewport.face_aid is not None  # making a joint: the axis line
    window.cancel_joint()
    window._on_viewport_clicked(Pick(part.id, face.index, (0, 0, 0)), False)
    window.selection.clear()  # deselecting in the tree drops the picked face
    assert window.picked_face is None and window.viewport.shown_face is None


def test_plane_pick_uses_the_clicked_point(qtbot: QtBot) -> None:
    from rigidforge.importers.faces import SurfaceKind
    from rigidforge.viewport.widget import Pick

    window = _window(qtbot)
    window.import_step(HEXAPOD / "coxa-frame.step")
    qtbot.waitUntil(lambda: bool(window.document.model.parts), timeout=60_000)
    part = window.document.model.parts[0]
    loaded = window.document.geometry[part.source.sha256]
    plane = next(
        f for f in loaded.product_of(loaded.leaves[0]).faces if f.kind == SurfaceKind.PLANE
    )
    window._on_viewport_clicked(Pick(part.id, plane.index, (0.001, 0.002, 0.003)), False)
    assert window.picked_face is not None
    assert window.picked_face[2].origin == (0.001, 0.002, 0.003)


def test_the_normal_arrow_shows_only_while_making_a_joint(qtbot: QtBot) -> None:
    """M4 task 9, item 5: a plane picked to select a part shows no normal arrow (nor a round
    face its axis line; tested above); while a joint or joint origin is being made it does."""
    from rigidforge.importers.faces import SurfaceKind
    from rigidforge.viewport.widget import Pick

    window = _window(qtbot)
    window.import_step(HEXAPOD / "coxa-frame.step")
    qtbot.waitUntil(lambda: bool(window.document.model.parts), timeout=60_000)
    part = window.document.model.parts[0]
    loaded = window.document.geometry[part.source.sha256]
    plane = next(
        f for f in loaded.product_of(loaded.leaves[0]).faces if f.kind == SurfaceKind.PLANE
    )
    window._on_viewport_clicked(Pick(part.id, plane.index, (0.001, 0.002, 0.003)), False)
    assert window.picked_face is not None
    assert window.viewport.shown_face == (part.id, plane.index)
    assert window.viewport.face_aid is None  # selecting: no arrow
    window._set_joint_mode(True)
    window._set_picked_face(window.picked_face)
    assert window.viewport.face_aid is not None  # making a joint: the arrow
    window.cancel_joint()
    assert window.viewport.face_aid is None


def test_help_opens_the_sample_project(qtbot: QtBot, tmp_path: Path) -> None:
    """M4 task 6: Help > Open Sample Project copies the hexapod leg and opens it."""
    from PySide6.QtGui import QAction

    window = _window(qtbot)
    assert window.findChild(QAction, "action_open_sample") is not None
    opened = window.open_sample(tmp_path)
    assert opened == tmp_path / "hexapod-leg.rforge"
    assert window.document.project_path == opened and len(window.document.model.links) == 4
    qtbot.waitUntil(lambda: len(window.viewport.parts) == 64, timeout=60_000)
