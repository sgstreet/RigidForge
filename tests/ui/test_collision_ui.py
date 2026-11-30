"""Collision shapes in the window (M3 task 4): panel controls, Compute in a worker, and
View > Show Collision Shapes. Headless: the drawing itself is the user's GUI check."""

from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QLabel, QPushButton
from pytestqt.qtbot import QtBot

from rigidforge.core.model import CollisionShape
from rigidforge.ui.main_window import MainWindow
from rigidforge.ui.property_panel import ZWSP

pytestmark = pytest.mark.gui

HORN = Path(__file__).parent.parent / "data" / "hexapod-leg" / "xl330-drive-horn.step"


def _saved_window(qtbot: QtBot, tmp_path: Path) -> MainWindow:
    window = MainWindow()
    window.ask = lambda title, text, choices: choices[-1]  # type: ignore[method-assign]
    qtbot.addWidget(window)
    window.import_step(HORN)
    qtbot.waitUntil(lambda: bool(window.document.model.parts), timeout=60_000)
    assert window.files.save_as(tmp_path / "horn", folder=True)  # its cache/ is checked
    return window


def _field[T](window: MainWindow, key: str, kind: type[T]) -> T:
    field = window.properties.fields[key]
    assert isinstance(field, kind)
    return field


def test_panel_compute_and_view(qtbot: QtBot, tmp_path: Path) -> None:
    window = _saved_window(qtbot, tmp_path)
    doc = window.document
    part = doc.model.parts[0]
    assert part.collision_shape is CollisionShape.HULL  # new parts: one convex hull
    window.selection.set({part.id})
    shape = _field(window, "collision.shape", QComboBox)
    assert shape.currentText() == "Convex hull"
    assert not _field(window, "collision.threshold", QDoubleSpinBox).isEnabled()
    state = _field(window, "collision.state", QLabel)
    assert state.text().replace(ZWSP, "") == (
        "Exports: a convex hull, not computed yet (export computes it)"
    )
    compute = _field(window, "collision.compute", QPushButton)
    assert compute.isEnabled()

    steps = doc.undo_stack.count()
    shape.setCurrentIndex(shape.findText("Convex pieces"))  # an undoable step
    assert doc.undo_stack.count() == steps + 1
    current = doc.part(part.id)
    assert current is not None and current.collision_shape is CollisionShape.PIECES
    assert _field(window, "collision.threshold", QDoubleSpinBox).isEnabled()
    doc.undo_stack.undo()
    window.selection.set({part.id})

    _field(window, "collision.compute", QPushButton).click()
    assert window.collisions.job is not None
    qtbot.waitUntil(lambda: window.collisions.job is None, timeout=120_000)
    text = _field(window, "collision.state", QLabel).text().replace(ZWSP, "")
    assert text == "Exports: a convex hull, computed (1 piece)"
    assert not _field(window, "collision.compute", QPushButton).isEnabled()
    log = window.log_view.toPlainText()
    assert "Collision shapes computed: 1 part, 1 piece (kept in the project's cache" in log
    assert not window.files.dirty  # computing is not an edit: nothing to save

    assert window.viewport.collision_actors == {}
    window.collision_action.trigger()  # View > Show Collision Shapes (C)
    assert window.collision_action.shortcut().toString() == "C"
    assert set(window.viewport.collision_actors) == {part.id}
    window.view_state.hide({part.id})
    assert not window.viewport.collision_actors[part.id].GetVisibility()
    window.view_state.show_all()

    # switching to the mesh clears the hull: only the chosen shape is ever exported
    window.selection.set({part.id})
    shape = _field(window, "collision.shape", QComboBox)
    shape.setCurrentIndex(shape.findText("Mesh"))
    assert not list((tmp_path / "horn" / "cache" / "collision").glob("*.npz"))
    assert window.viewport.collision_actors == {}
    doc.undo_stack.undo()  # back to the hull, which must be computed again
    window.selection.set({part.id})
    text = _field(window, "collision.state", QLabel).text().replace(ZWSP, "")
    assert text == "Exports: a convex hull, not computed yet (export computes it)"
    _field(window, "collision.compute", QPushButton).click()
    qtbot.waitUntil(lambda: window.collisions.job is None, timeout=120_000)
    assert set(window.viewport.collision_actors) == {part.id}
    window.close()

    again = MainWindow()
    again.ask = lambda title, text, choices: choices[-1]  # type: ignore[method-assign]
    qtbot.addWidget(again)
    assert again.files.open(tmp_path / "horn")
    assert again.collision_action.isChecked()  # kept in workspace.json
    qtbot.waitUntil(lambda: bool(again.viewport.parts), timeout=60_000)
    assert set(again.viewport.collision_actors) == {part.id}
    again.close()


def test_compute_needs_a_saved_project(qtbot: QtBot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    window.import_step(HORN)
    qtbot.waitUntil(lambda: bool(window.document.model.parts), timeout=60_000)
    window.selection.set({window.document.model.parts[0].id})
    compute = _field(window, "collision.compute", QPushButton)
    assert not compute.isEnabled() and "Save the project" in compute.toolTip()
    assert window.collisions.compute([window.document.model.parts[0].id]) is None
