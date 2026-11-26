"""Material library in the GUI (M2 task 20): presets, the picker and Edit > Materials."""

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QComboBox, QDoubleSpinBox, QLabel, QTableWidgetItem
from pytestqt.qtbot import QtBot

from rigidforge.core import edits
from rigidforge.core.materials import preset_id
from rigidforge.core.model import Density, Part, PartSource, SourceKind
from rigidforge.ui.document import ProjectDocument
from rigidforge.ui.main_window import MainWindow
from rigidforge.ui.materials_dialog import MaterialsDialog
from rigidforge.ui.property_panel import CUSTOM_MATERIAL, PropertyPanel
from rigidforge.ui.selection import SelectionModel

pytestmark = pytest.mark.gui

PETG = preset_id("PETG")


def _setup(qtbot: QtBot) -> tuple[ProjectDocument, SelectionModel, PropertyPanel]:
    doc = ProjectDocument()
    source = PartSource(kind=SourceKind.STEP, asset="frame.step", sha256="0" * 64)
    model = doc.model.model_copy(deep=True)
    model.parts = [
        Part(name="frame", source=source, mass=Density(density=1000.0)),
        Part(name="frame", source=source, mass=Density(density=1000.0)),
        Part(name="cap", source=source),
    ]
    doc.set_model(model)
    selection = SelectionModel()
    panel = PropertyPanel(doc, selection, "Select something")
    qtbot.addWidget(panel)
    return doc, selection, panel


def test_new_projects_start_with_the_presets() -> None:
    doc = ProjectDocument()
    names = [m.name for m in doc.model.materials]
    assert names[:3] == ["PLA", "PETG", "ABS"] and "Steel" in names


def test_picking_a_material_links_the_parts_and_typing_unlinks(qtbot: QtBot) -> None:
    doc, selection, panel = _setup(qtbot)
    first = doc.model.parts[0]
    selection.set({first.id})
    combo = panel.fields["material"]
    assert isinstance(combo, QComboBox) and combo.currentText() == CUSTOM_MATERIAL
    combo.setCurrentIndex(combo.findData(str(PETG)))
    # both "frame" parts (same name) follow, in one undo step
    assert all(p.mass == Density(density=1270.0, material=PETG) for p in doc.model.parts[:2])
    combo = panel.fields["material"]
    assert isinstance(combo, QComboBox) and combo.currentData() == str(PETG)
    spin = panel.fields["density"]
    assert isinstance(spin, QDoubleSpinBox) and spin.value() == pytest.approx(1270.0)
    spin.setValue(1100.0)  # typed: no longer linked
    assert doc.model.parts[0].mass == Density(density=1100.0)
    doc.undo_stack.undo()
    doc.undo_stack.undo()
    assert doc.model.parts[0].mass == Density(density=1000.0)


def _cell(dialog: MaterialsDialog, row: int, column: int) -> QTableWidgetItem:
    item = dialog.table.item(row, column)
    assert item is not None
    return item


def test_library_edits_reach_linked_parts_and_undo(qtbot: QtBot) -> None:
    doc, _selection, _panel = _setup(qtbot)
    doc.execute("use", lambda m: edits.use_material(m, [m.parts[0].id], PETG))
    dialog = MaterialsDialog(doc)
    qtbot.addWidget(dialog)
    row = next(r for r in range(dialog.table.rowCount()) if _cell(dialog, r, 0).text() == "PETG")
    assert _cell(dialog, row, 2).text() == "1 part"
    _cell(dialog, row, 1).setText("950")
    assert doc.model.parts[0].mass == Density(density=950.0, material=PETG)
    _cell(dialog, row, 1).setText("heavy")  # refused: message, table reset
    assert "not a number" in dialog.message.text()
    assert _cell(dialog, row, 1).text() == "950"
    _cell(dialog, row, 0).setText("PLA")  # a name in use: refused
    assert "already exists" in dialog.message.text()
    doc.undo_stack.undo()  # the density change; the table follows
    assert _cell(dialog, row, 1).text() == "1270"
    assert doc.model.parts[0].mass == Density(density=1270.0, material=PETG)


def test_add_and_remove_materials(qtbot: QtBot) -> None:
    doc, _selection, _panel = _setup(qtbot)
    dialog = MaterialsDialog(doc)
    qtbot.addWidget(dialog)
    count = len(doc.model.materials)
    added = dialog.add()
    assert len(doc.model.materials) == count + 1 and dialog.selected_id() == added
    doc.execute("use", lambda m: edits.use_material(m, [m.parts[2].id], added))
    dialog.table.selectRow(count)
    dialog.remove_selected()
    assert len(doc.model.materials) == count
    assert doc.model.parts[2].mass == Density(density=1000.0)  # kept, unlinked
    assert "keep its density" in dialog.message.text()


def test_edit_materials_menu_opens_one_dialog(qtbot: QtBot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    action = window.findChild(type(window.export_action), "action_materials")
    assert action is not None
    action.trigger()
    first = window.materials_dialog
    assert first is not None and first.isVisible()
    assert window.open_materials() is first
    first.close()


def test_cad_material_is_shown_and_can_set_the_density(qtbot: QtBot) -> None:
    from pathlib import Path

    from PySide6.QtWidgets import QPushButton

    from rigidforge.jobs import load_step

    hexapod = Path(__file__).parent.parent / "data" / "hexapod-leg"
    doc = ProjectDocument()
    selection = SelectionModel()
    panel = PropertyPanel(doc, selection, "Select something")
    qtbot.addWidget(panel)
    (frame,) = doc.add_step(load_step(hexapod / "coxa-frame.step"), hexapod / "coxa-frame.step")
    assert doc.cad_material(frame) is not None
    selection.set({frame})
    assert "PET Plastic, 1541 kg/m³" in " ".join(
        w.text() for w in panel.findChildren(QLabel)
    ).replace("​", "")
    typed = panel.fields["cad.use_density"]
    assert isinstance(typed, QPushButton)
    typed.click()
    assert doc.part(frame).mass == Density(density=1541.0)  # type: ignore[union-attr]
    add = panel.fields["cad.add_library"]  # no "PET Plastic" in the presets
    assert isinstance(add, QPushButton)
    add.click()
    added = next(m for m in doc.model.materials if m.name == "PET Plastic")
    assert doc.part(frame).mass == Density(density=1541.0, material=added.id)  # type: ignore[union-attr]
    use = panel.fields["cad.use_library"]  # now it matches by name
    assert isinstance(use, QPushButton) and "PET Plastic" in use.text()
    doc.undo_stack.undo()
    assert not any(m.name == "PET Plastic" for m in doc.model.materials)


def test_tree_tooltip_names_the_cad_material(qtbot: QtBot) -> None:
    from pathlib import Path

    from rigidforge.jobs import load_step
    from rigidforge.ui.project_tree import ProjectTree
    from rigidforge.ui.view_state import ViewState

    hexapod = Path(__file__).parent.parent / "data" / "hexapod-leg"
    doc = ProjectDocument()
    selection = SelectionModel()
    tree = ProjectTree(doc, selection, ViewState())
    qtbot.addWidget(tree)
    (frame,) = doc.add_step(load_step(hexapod / "coxa-frame.step"), hexapod / "coxa-frame.step")
    tree.rebuild()
    items = tree._items[frame]  # type: ignore[attr-defined]
    assert "Material (CAD): PET Plastic, 1541 kg/m³" in items[0].toolTip()
