"""Shortcuts, right-click menus, Help > Keyboard Shortcuts and File > Open Recent (task 23)."""

from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QAction
from pytestqt.qtbot import QtBot

from rigidforge.core import edits
from rigidforge.testing.models import two_mount_leg
from rigidforge.ui.main_window import MainWindow
from rigidforge.ui.settings import add_recent, clear_recent, recent_projects, remove_recent
from rigidforge.ui.shortcuts_dialog import MOUSE, menu_shortcuts

pytestmark = pytest.mark.gui

NO_KEY = {"Clear Recent"}
"""Menu actions allowed without a key."""


def _window(qtbot: QtBot) -> MainWindow:
    window = MainWindow()
    qtbot.addWidget(window)
    return window


def _texts(menu: object) -> list[str]:
    return [a.text().replace("&", "") for a in menu.actions() if a.text()]  # type: ignore[attr-defined]


def test_every_menu_action_has_its_own_key(qtbot: QtBot) -> None:
    window = _window(qtbot)
    window._fill_recent_menu()  # its entries are built when it opens
    rows = menu_shortcuts(window.menuBar())
    assert len(rows) > 30
    missing = [text for _path, text, keys in rows if not keys and text not in NO_KEY]
    assert missing == []
    seen: dict[str, str] = {}
    for _path, text, keys in rows:
        for key in keys:
            assert key not in seen, f"{key} is on both {seen[key]} and {text}"
            seen[key] = text
    for key in ("Ctrl+D", "F2", "Ctrl+Shift+L", "Ctrl+U", "J", "Alt+1", "Ctrl+?"):
        assert key in seen


def test_tooltips_show_the_keys(qtbot: QtBot) -> None:
    window = _window(qtbot)
    duplicate = window.edit_actions.duplicate
    assert duplicate.toolTip().endswith("(Ctrl+D)")
    reset = window.findChild(QAction, "action_reset_camera")
    assert reset is not None and reset.toolTip().endswith("(Home, R)")


def test_keyboard_shortcuts_page_lists_menus_and_the_mouse(qtbot: QtBot) -> None:
    window = _window(qtbot)
    dialog = window.show_shortcuts()
    qtbot.addWidget(dialog)
    rows = dialog.table.rowCount()
    assert rows == len(menu_shortcuts(window.menuBar())) + len(MOUSE)
    cells = {dialog.table.item(r, 1).text() for r in range(rows)}  # type: ignore[union-attr]
    assert {"Duplicate", "Rotate", "Keyboard Shortcuts"} <= cells


def test_context_menus_hold_what_applies(qtbot: QtBot) -> None:
    window = _window(qtbot)
    window.document.set_model(two_mount_leg())
    model = window.document.model
    window.selection.clear()
    assert _texts(window.context_menu("tree")) == ["Add Link", "Import STEP...", "Unhide"]
    viewport = _texts(window.context_menu("viewport"))
    assert viewport[:4] == ["Add Link", "Import STEP...", "Unhide", "Reset Camera"]
    assert "Show Joint Origins" in viewport
    window.selection.set({model.links[1].id})  # a link
    link_menu = _texts(window.context_menu("tree"))
    assert "Duplicate..." in link_menu and "Rename..." in link_menu
    assert "Make Link from Selection" not in link_menu and "Add Link" not in link_menu
    window.selection.set({model.parts[0].id})  # a part
    part_menu = _texts(window.context_menu("tree"))
    assert part_menu[:3] == ["Make Link from Selection", "Unassign Parts", "Move to Link"]
    assert "Duplicate..." not in part_menu
    window.selection.set({model.joints[0].id})  # a joint
    joint_menu = _texts(window.context_menu("tree"))
    assert "Rename..." in joint_menu and "Duplicate..." not in joint_menu
    assert "Make Link from Selection" not in joint_menu


def test_right_click_in_the_viewport_asks_for_a_menu_and_right_drag_does_not(
    qtbot: QtBot,
) -> None:
    window = _window(qtbot)
    viewport = window.viewport
    asked: list[object] = []
    viewport.context_requested.connect(asked.append)
    iren = viewport.plotter.iren.interactor
    iren.SetEventInformation(100, 100)
    iren.InvokeEvent("RightButtonPressEvent")
    iren.InvokeEvent("RightButtonReleaseEvent")
    assert asked == [None]  # empty space
    iren.InvokeEvent("RightButtonPressEvent")
    iren.SetEventInformation(100, 160)
    iren.InvokeEvent("RightButtonReleaseEvent")
    assert asked == [None]  # a zoom drag, no menu


def test_single_key_shortcuts_reach_the_window_from_the_viewport(qtbot: QtBot) -> None:
    window = _window(qtbot)
    window.show()
    window.activateWindow()
    qtbot.waitActive(window)
    plotter = window.viewport.plotter
    plotter.setFocus()
    qtbot.waitUntil(plotter.hasFocus)
    assert window.joint_origins_action.isChecked()
    qtbot.keyClick(window.viewport.plotter, Qt.Key.Key_J)
    assert not window.joint_origins_action.isChecked()


def test_recent_list_order_limit_and_removal() -> None:
    clear_recent()
    a, b, c = (Path(f"/tmp/{n}.rforge") for n in "abc")
    for path in (a, b, c, a):
        add_recent(path, 3)
    assert recent_projects() == [a, c, b]
    add_recent(Path("/tmp/d.rforge"), 2)
    assert recent_projects() == [Path("/tmp/d.rforge"), a]
    remove_recent(a)
    assert recent_projects() == [Path("/tmp/d.rforge")]
    store = QSettings(
        QSettings.Format.IniFormat, QSettings.Scope.UserScope, "RigidForge", "rigidforge"
    )
    store.setValue("recent/projects", "/tmp/only.rforge")  # one entry reads back as a string
    assert recent_projects(store) == [Path("/tmp/only.rforge")]
    clear_recent()
    assert recent_projects() == []


def test_saving_and_opening_fill_open_recent(qtbot: QtBot, tmp_path: Path) -> None:
    clear_recent()
    window = _window(qtbot)
    window.document.execute("add", lambda m: edits.add_link(m, "base"))
    project = tmp_path / "walker.rforge"
    assert window.files.save_as(project)
    assert recent_projects() == [project.resolve()]
    gone = tmp_path / "gone.rforge"
    add_recent(gone, 10)
    window._fill_recent_menu()
    entries = [a for a in window.recent_menu.actions() if a.text()]
    assert [e.text() for e in entries] == ["gone (not found)", "walker", "Clear Recent"]
    assert not entries[0].isEnabled() and entries[1].isEnabled()
    assert entries[1].toolTip() == str(project.resolve())
    assert not window.open_recent(gone)  # removed, with a message
    assert gone not in recent_projects()
    assert window.files.new()
    assert window.open_recent(project.resolve())
    assert window.document.project_dir == project.resolve()
    clear_recent()
