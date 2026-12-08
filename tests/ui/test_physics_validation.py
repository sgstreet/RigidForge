"""The live Physics and Validation docks (M2 task 11), headless."""

from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("PySide6")

from pytestqt.qtbot import QtBot

from rigidforge.core import edits
from rigidforge.core.model import Density, RobotModel
from rigidforge.core.validation import IssueCode
from rigidforge.ui.main_window import MainWindow
from rigidforge.ui.validation_panel import EMPTY_TEXT

pytestmark = pytest.mark.gui

HEXAPOD = Path(__file__).parent.parent / "data" / "hexapod-leg"
PETG = 1270.0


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


def _set_density(window: MainWindow, density: float) -> None:
    ids = [p.id for p in window.document.model.parts]

    def edit(model: RobotModel) -> None:
        for part_id in ids:
            edits.set_fields(model, part_id, mass=Density(density=density))

    window.document.execute("Set density", edit)


def test_empty_window_shows_empty_states(qtbot: QtBot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    assert window.validation.list.item(0).text() == EMPTY_TEXT
    assert window.docks["validation"].windowTitle() == "Validation"
    assert "model.mass" not in window.physics.fields


def test_masses_follow_edits_and_the_selection(qtbot: QtBot) -> None:
    window = _window(qtbot)
    doc = window.document
    # no densities yet: one error per part, nothing massed
    codes = {i.code for i in window.validation.issues}
    assert IssueCode.MASS_PROPERTIES_FAILED in codes
    assert window.mass.total_mass == 0.0
    assert len(window.mass.issues) == 17  # one per part
    assert window.docks["validation"].windowTitle().startswith("Validation (")
    _set_density(window, PETG)
    assert not [i for i in window.mass.issues]
    assert len(window.mass.links) == 2
    total = window.mass.total_mass
    assert total > 0.0
    assert window.physics.fields["model.mass"].text() == f"{total * 1000:.3f}"
    # selecting a part shows its link and the part itself
    coxa = next(p for p in doc.model.parts if "coxa" in p.source.asset)
    window.selection.set({coxa.id})
    link = window.mass.links[coxa.link]  # type: ignore[index]
    assert window.physics.fields["link.mass"].text() == f"{link.props.mass * 1000:.3f}"
    part = window.mass.parts[coxa.id]
    assert window.physics.fields["part.mass"].text() == f"{part.props.mass * 1000:.3f}"
    assert "density 1270.0" in window.physics.fields["part.source"].text()
    # density doubles: so do the masses (undo brings them back)
    _set_density(window, 2 * PETG)
    assert window.mass.total_mass == pytest.approx(2 * total)
    doc.undo_stack.undo()
    assert window.mass.total_mass == pytest.approx(total)


def test_clicking_an_issue_selects_its_subject(qtbot: QtBot) -> None:
    window = _window(qtbot)
    panel = window.validation
    row = next(i for i in range(panel.list.count()) if panel.issues[i].subject is not None)
    panel.list.itemClicked.emit(panel.list.item(row))
    assert window.selection.ids == {panel.issues[row].subject}


def test_mass_marks_for_selected_or_all_links(qtbot: QtBot) -> None:
    window = _window(qtbot)
    _set_density(window, PETG)
    servo_link, coxa_link = (lk.id for lk in window.document.model.links)
    window.selection.set(set())
    assert window.viewport.mass_actors == []
    window.mass_action.setChecked(True)
    assert len(window.viewport.mass_actors) == 4  # an ellipsoid and a CoM per link
    window.selection.set({coxa_link})
    assert window.mass_links() == [coxa_link]
    assert len(window.viewport.mass_actors) == 2
    # the CoM marker sits at the link's CoM in the world
    marker = window.viewport.mass_actors[-1].GetBounds()
    centre = np.array(
        [(marker[0] + marker[1]) / 2, (marker[2] + marker[3]) / 2, (marker[4] + marker[5]) / 2]
    )
    from rigidforge.core.kinematics import link_world_transforms

    frame = link_world_transforms(window.document.model)[coxa_link]
    com = frame[:3, :3] @ window.mass.links[coxa_link].props.com + frame[:3, 3]
    assert centre == pytest.approx(com, abs=1e-9)
    window.view_state.hide({coxa_link})
    window.selection.set(set())
    assert window.mass_links() == [servo_link]
    window.mass_action.setChecked(False)
    assert window.viewport.mass_actors == []
    assert window.capture_workspace().show_mass_properties is False


def test_values_can_be_copied(qtbot: QtBot) -> None:
    """Issue 18: right-click a value for Copy Value and Copy All; elsewhere, Copy All."""
    from PySide6.QtGui import QGuiApplication

    window = _window(qtbot)
    _set_density(window, PETG)
    doc = window.document
    coxa = next(p for p in doc.model.parts if "coxa" in p.source.asset)
    window.selection.set({coxa.id})
    panel = window.physics
    menu = panel.context_menu("link.com")
    names = [a.objectName() for a in menu.actions()]
    assert names == ["action_copy_value", "action_copy_all"]
    menu.actions()[0].trigger()
    clipboard = QGuiApplication.clipboard()
    com = panel.fields["link.com"].text().split(", ")
    assert clipboard.text() == "\t".join(com)
    panel.context_menu(None).actions()[0].trigger()  # off a value: Copy All only
    text = clipboard.text()
    lines = text.splitlines()
    assert lines[0] == "Model" and lines[1].startswith("Total mass (g)\t")
    assert f"Mass (g)\t{panel.fields['part.mass'].text()}" in lines
    assert any(line.startswith(f"Part {coxa.name}") for line in lines)
    principal = panel.fields["part.principal"].text().splitlines()
    assert "Principal (g·mm²)\t" + "\t".join(principal) in lines
