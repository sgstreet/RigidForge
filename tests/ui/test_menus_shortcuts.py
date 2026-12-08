"""Shortcuts, right-click menus, Help > Keyboard Shortcuts and File > Open Recent (task 23)."""

from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu
from pytestqt.qtbot import QtBot

from rigidforge.core import edits
from rigidforge.testing.models import two_mount_leg
from rigidforge.ui.main_window import MainWindow
from rigidforge.ui.settings import add_recent, clear_recent, recent_projects, remove_recent
from rigidforge.ui.shortcuts_dialog import MOUSE, menu_shortcuts

pytestmark = pytest.mark.gui

NO_KEY = {
    "Clear Recent",
    "About RigidForge",
    "Open Sample Project",
    "Remove .rforge File Type",  # rare, and only shown for an AppImage (PR #12)
}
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
    for key in ("Ctrl+D", "F2", "Ctrl+Shift+L", "Ctrl+U", "J", "Ctrl+?", "Ctrl+Shift+H"):
        assert key in seen
    menus = {top.text().replace("&", "")[0] for top in window.menuBar().actions()}
    clashing = [k for k in seen if k.startswith("Alt+") and k[4:] in menus]
    assert clashing == []  # Alt+letter opens a menu (Alt+H is Help)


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


def test_context_menus_are_short_and_specific(qtbot: QtBot) -> None:
    window = _window(qtbot)
    window.document.set_model(two_mount_leg())
    model = window.document.model
    window.selection.clear()
    assert _texts(window.context_menu("tree")) == ["Add Link", "Import STEP..."]
    assert _texts(window.context_menu("viewport")) == ["Reset Camera", "Show"]
    window.selection.set({model.links[1].id})  # a link
    assert _texts(window.context_menu("tree")) == [
        "Duplicate...",
        "Group Links",
        "Add Joint Origin at Link Frame",  # issue 16
        "Hide Selected",
        "Isolate Selected",
        "Rename...",
        "Delete",
    ]
    window.selection.set({model.parts[0].id})  # a part
    assert _texts(window.context_menu("tree")) == [
        "Make Link from Selection",
        "Move to Link",
        "Unassign Parts",
        "Hide Selected",
        "Isolate Selected",
        "Rename...",
        "Delete",
    ]
    window.selection.set({model.joints[0].id})  # a joint
    assert _texts(window.context_menu("tree")) == ["Hide Selected", "Rename...", "Delete"]
    window.selection.set({model.parts[0].id, model.parts[1].id})  # two parts: no Rename
    assert "Rename..." not in _texts(window.context_menu("tree"))
    window.hide_action.trigger()  # hidden: the menu offers Show, and Show All appears
    assert "Show Selected" in _texts(window.context_menu("tree"))
    window.selection.clear()
    assert _texts(window.context_menu("tree"))[-1] == "Show All"


def test_right_click_on_a_tree_row_selects_it_first(qtbot: QtBot) -> None:
    """User report: the menu was for the old selection, not the row clicked."""
    window = _window(qtbot)
    window.document.set_model(two_mount_leg())
    model = window.document.model
    window.selection.set({model.links[0].id})
    window.tree.rebuild()
    (row,) = window.tree._items[model.links[1].id]  # type: ignore[attr-defined]
    index = row.index()
    position = window.tree.visualRect(index).center()
    window._tree_menu(position)
    assert window.selection.ids == frozenset({model.links[1].id})
    for menu in window.findChildren(type(window.recent_menu)):
        menu.close()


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
    assert window.document.project_path == project.resolve()
    clear_recent()


def test_right_click_selects_the_part_but_picks_no_face(qtbot: QtBot) -> None:
    """User report: a right click on a face must not select the face."""
    from rigidforge.viewport.widget import Pick

    window = _window(qtbot)
    window.document.set_model(two_mount_leg())
    frame, servo = window.document.model.parts[:2]
    window._viewport_menu(Pick(frame.id, 3, (0.0, 0.0, 0.0)))
    assert window.selection.ids == frozenset({frame.id})
    assert window.picked_face is None and window.viewport.shown_face is None
    window.picked_face = (servo.id, 1, None)  # type: ignore[assignment]  # a left-picked face
    window._viewport_menu(Pick(servo.id, 2, (0.0, 0.0, 0.0)))
    assert window.selection.ids == frozenset({servo.id})
    assert window.picked_face is None  # cleared, not replaced by the right-clicked face
    window._viewport_menu(Pick(servo.id, 5, (0.0, 0.0, 0.0)))  # already selected: kept
    assert window.selection.ids == frozenset({servo.id})
    for menu in window.findChildren(type(window.recent_menu)):
        menu.close()


def test_tree_headings_have_their_own_menus(qtbot: QtBot) -> None:
    """User report: the Joints heading had no Add Joint, the Links heading offered Import
    STEP and no Hide All."""
    window = _window(qtbot)
    window.document.set_model(two_mount_leg())
    model = window.document.model
    assert _texts(window.group_menu("links")) == ["Add Link", "Hide All Links"]
    assert _texts(window.group_menu("joints")) == ["Add Joint...", "Hide All Joints"]
    unassigned = _texts(window.group_menu("unassigned"))
    assert unassigned == ["Import STEP..."]  # every part is in a link: nothing to hide
    origins = _texts(window.group_menu(f"origins:{model.links[0].id}"))
    assert origins == [
        "Add Joint Origin...",
        "Add Joint Origin Between Faces...",
        "Hide All Joint Origins",
    ]
    hide = next(a for a in window.group_menu("links").actions() if a.text() == "Hide All Links")
    hide.trigger()
    assert {lk.id for lk in model.links} <= window.view_state.hidden
    show = window.group_menu("links").actions()[-1]
    assert show.text() == "Show All Links"
    show.trigger()
    assert window.view_state.hidden == frozenset()


def test_right_click_on_a_heading_uses_its_menu(qtbot: QtBot) -> None:
    window = _window(qtbot)
    window.document.set_model(two_mount_leg())
    window.tree.rebuild()
    shown: list[str] = []
    original = window.group_menu
    window.group_menu = lambda key: (shown.append(key), original(key))[1]  # type: ignore[method-assign]
    heading = window.tree._groups["joints"]  # type: ignore[attr-defined]
    window._tree_menu(window.tree.visualRect(heading.index()).center())
    assert shown == ["joints"] and window.selection.ids == frozenset()
    for menu in window.findChildren(type(window.recent_menu)):
        menu.close()


def test_the_view_menu_lists_no_panel_toggles(qtbot: QtBot) -> None:
    """M4 task 9, item 1: panels cannot be closed, so their show and hide actions were always
    disabled; the View menu no longer lists them."""
    window = _window(qtbot)
    view = next(a.menu() for a in window.menuBar().actions() if a.text() == "&View")
    assert isinstance(view, QMenu)
    toggles = {dock.toggleViewAction() for dock in window.docks.values()}
    listed = [a for a in view.actions() if not a.isSeparator()]
    assert listed and not toggles.intersection(listed)
    assert "Reset Layout" in [a.text().replace("&", "") for a in listed]
