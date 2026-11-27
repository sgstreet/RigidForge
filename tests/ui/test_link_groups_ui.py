"""Link groups in the project tree (M2 task 26): folders of links, acted on as a whole."""

from uuid import UUID

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtGui import QStandardItem
from pytestqt.qtbot import QtBot

from rigidforge.core import edits
from rigidforge.core.duplicate import RenameRule
from rigidforge.core.model import RobotModel
from rigidforge.testing.models import two_mount_leg
from rigidforge.ui.document import ItemKind
from rigidforge.ui.duplicate_dialog import DuplicateDialog, DuplicateRequest
from rigidforge.ui.main_window import MainWindow
from rigidforge.ui.project_tree import ID_ROLE, KIND_ROLE

pytestmark = pytest.mark.gui


def _window(qtbot: QtBot) -> tuple[MainWindow, UUID]:
    window = MainWindow()
    qtbot.addWidget(window)
    model = two_mount_leg()
    _body, coxa, femur = model.links
    group = edits.add_link_group(model, [coxa.id, femur.id], "leg 1")
    window.document.set_model(model)
    return window, group.id


def _texts(menu: object) -> list[str]:
    return [a.text().replace("&", "") for a in menu.actions() if a.text()]  # type: ignore[attr-defined]


def _rows(window: MainWindow, item_id: UUID) -> list[QStandardItem]:
    return window.tree._items[item_id]  # pyright: ignore[reportPrivateUsage]


def test_tree_shows_the_group_as_a_folder_of_its_links(qtbot: QtBot) -> None:
    window, group_id = _window(qtbot)
    body, coxa, femur = window.document.model.links
    (row,) = _rows(window, group_id)
    assert row.text() == "leg 1 (2)" and row.data(KIND_ROLE) == ItemKind.LINK_GROUP.value
    links = row.parent()
    assert links is not None and links.text() == "Links (3)"  # still counts every link
    children = [row.child(i).data(ID_ROLE) for i in range(row.rowCount())]  # type: ignore[union-attr]
    assert children == [str(coxa.id), str(femur.id)]
    assert links.child(0) is row and links.child(1).data(ID_ROLE) == str(body.id)  # type: ignore[union-attr]
    tree = window.tree
    tree.selectionModel().select(row.index(), QItemSelectionModel.SelectionFlag.ClearAndSelect)
    assert window.selection.ids == {group_id}  # the group itself, not its links


def test_group_checkbox_hides_and_shows_its_links(qtbot: QtBot) -> None:
    window, group_id = _window(qtbot)
    _body, coxa, femur = window.document.model.links
    (row,) = _rows(window, group_id)
    row.setCheckState(Qt.CheckState.Unchecked)
    assert {coxa.id, femur.id} <= window.view_state.hidden
    window.view_state.show({coxa.id})
    assert _rows(window, group_id)[0].checkState() == Qt.CheckState.PartiallyChecked
    _rows(window, group_id)[0].setCheckState(Qt.CheckState.Checked)
    assert not window.view_state.hidden


def test_hide_and_isolate_act_on_the_groups_links(qtbot: QtBot) -> None:
    window, group_id = _window(qtbot)
    body, coxa, femur = window.document.model.links
    window.selection.set({group_id})
    assert window.hide_action.isEnabled()
    window.hide_action.trigger()
    assert {coxa.id, femur.id} <= window.view_state.hidden
    window.view_state.show_all()
    window.isolate_action.trigger()
    assert body.id in window.view_state.hidden
    assert coxa.id not in window.view_state.hidden


def test_group_menu_and_link_menu(qtbot: QtBot) -> None:
    window, group_id = _window(qtbot)
    body = window.document.model.links[0]
    window.selection.set({group_id})
    assert _texts(window.context_menu("tree")) == [
        "Duplicate...",
        "Ungroup",
        "Hide Selected",
        "Isolate Selected",
        "Rename...",
        "Delete",
    ]
    window.selection.set({body.id})
    menu = window.context_menu("tree")
    assert _texts(menu)[:3] == ["Duplicate...", "Group Links", "Move to Group"]
    assert "Ungroup" not in _texts(menu)  # the body is in no group
    move = next(a.menu() for a in menu.actions() if a.text() == "Move to Group")
    move.actions()[0].trigger()  # type: ignore[union-attr]
    assert window.document.model.link_groups[0].links[0] == body.id


def test_group_ungroup_delete_and_rename_with_undo(qtbot: QtBot) -> None:
    window, group_id = _window(qtbot)
    doc, e = window.document, window.edit_actions
    body, coxa, femur = doc.model.links
    window.selection.set({group_id})
    e.do_rename("front left")
    assert doc.model.link_groups[0].name == "front left"
    e.remove.trigger()  # deleting the group keeps its links
    assert doc.model.link_groups == [] and len(doc.model.links) == 3
    doc.undo_stack.undo()
    assert doc.model.link_groups[0].links == [coxa.id, femur.id]
    window.selection.set({group_id})
    e.ungroup.trigger()
    assert doc.model.link_groups == [] and window.selection.ids == {coxa.id, femur.id}
    window.selection.set({body.id, coxa.id})
    assert e.group_links.isEnabled() and not e.ungroup.isEnabled()
    e.group_links.trigger()
    (group,) = doc.model.link_groups
    assert group.links == [body.id, coxa.id] and window.selection.ids == {group.id}


def test_duplicating_a_group_selects_the_new_group(qtbot: QtBot) -> None:
    window, group_id = _window(qtbot)
    doc, e = window.document, window.edit_actions
    _body, coxa, femur = doc.model.links
    asked: list[list[UUID]] = []

    def choose(model: RobotModel, links: list[UUID]) -> DuplicateRequest:
        asked.append(links)
        return DuplicateRequest(tuple(links), RenameRule("l1_", "r1_"))

    e.choose_duplicate = choose
    window.selection.set({group_id})
    assert e.duplicate.isEnabled()
    copies = e.do_duplicate()
    assert asked == [[coxa.id, femur.id]]
    new_group = doc.model.link_groups[1]
    assert new_group.name == "leg 2" and new_group.links == copies
    assert window.selection.ids == {new_group.id}


def test_duplicate_dialog_previews_the_group(qtbot: QtBot) -> None:
    window, group_id = _window(qtbot)
    model = window.document.model
    dialog = DuplicateDialog(model, list(model.link_group(group_id).links))
    qtbot.addWidget(dialog)
    preview = dialog.preview
    items = [preview.topLevelItem(i) for i in range(preview.topLevelItemCount())]
    titles = [item.text(0) for item in items if item is not None]
    assert "Link groups (1)" in titles


def test_property_panel_shows_the_group_with_a_shared_mass_editor(qtbot: QtBot) -> None:
    window, group_id = _window(qtbot)
    window.selection.set({group_id})
    panel = window.properties
    assert "name" in panel.fields and "mass_source" in panel.fields
