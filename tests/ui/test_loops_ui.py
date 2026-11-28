"""Loop constraints in the window (M3 task 8): the menu, the tree group, the property form
and the viewport line. Headless: how the line looks is the user's GUI check."""

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QComboBox, QLabel
from pytestqt.qtbot import QtBot

from rigidforge.core.model import LoopConstraintType
from rigidforge.testing.four_bar import four_bar
from rigidforge.ui.main_window import MainWindow
from rigidforge.ui.project_tree import GROUP_LOOPS
from rigidforge.ui.property_panel import ZWSP

pytestmark = pytest.mark.gui


def test_loop_in_menu_tree_panel_and_viewport(qtbot: QtBot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    model = four_bar()
    model.loop_constraints.clear()
    window.document.set_model(model)
    assert GROUP_LOOPS not in window.tree._groups  # shown only when there are loops
    action = window.edit_actions.actions["add_loop"]
    assert action.shortcut().toString() == "Ctrl+Alt+L" and not action.isEnabled()
    origins = {link.joint_origins[0].id for link in model.links[2:]}
    window.selection.set(origins)
    assert action.isEnabled()
    action.trigger()
    doc = window.document
    (loop,) = doc.model.loop_constraints
    assert window.selection.ids == {loop.id}
    assert window.tree._groups[GROUP_LOOPS].text() == "Loop constraints (1)"
    kind = window.properties.fields["loop.type"]
    assert isinstance(kind, QComboBox) and kind.currentData() == "connect"
    gap = window.properties.fields["loop.gap"]
    assert isinstance(gap, QLabel) and gap.text().replace(ZWSP, "").startswith("0.000 mm")
    kind.setCurrentIndex(kind.findData("weld"))
    assert doc.model.loop_constraints[0].type is LoopConstraintType.WELD
    assert len(window.viewport.loop_actors) == 3  # a line and a dot at each end
    window.edit_actions.actions["remove"].trigger()
    assert doc.model.loop_constraints == []
    assert window.viewport.loop_actors == [] and GROUP_LOOPS not in window.tree._groups
