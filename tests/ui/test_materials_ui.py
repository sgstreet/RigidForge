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
from rigidforge.ui.property_panel import DENSITY, MATERIAL, PropertyPanel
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


def test_material_is_a_mass_source_and_typed_density_another(qtbot: QtBot) -> None:
    doc, selection, panel = _setup(qtbot)
    first = doc.model.parts[0]
    selection.set({first.id})
    source = panel.fields["mass_source"]
    assert isinstance(source, QComboBox) and source.currentText() == DENSITY
    assert "material" not in panel.fields  # a typed density has no picker
    source.setCurrentText(MATERIAL)  # the first library material, for both "frame" parts
    assert all(
        p.mass == Density(density=1240.0, material=preset_id("PLA")) for p in doc.model.parts[:2]
    )
    picker = panel.fields["material"]
    assert isinstance(picker, QComboBox)
    picker.setCurrentIndex(picker.findData(str(PETG)))
    assert doc.model.parts[0].mass == Density(density=1270.0, material=PETG)
    assert "density" not in panel.fields  # shown, not typed, while it comes from PETG
    source = panel.fields["mass_source"]
    assert isinstance(source, QComboBox) and source.currentText() == MATERIAL
    source.setCurrentText(DENSITY)  # keeps the value, drops the link
    assert doc.model.parts[0].mass == Density(density=1270.0)
    spin = panel.fields["density"]
    assert isinstance(spin, QDoubleSpinBox)
    spin.setValue(1100.0)
    assert doc.model.parts[0].mass == Density(density=1100.0)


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


def test_the_cad_material_is_a_hint_in_the_mass_group(qtbot: QtBot) -> None:
    from pathlib import Path

    from PySide6.QtWidgets import QGroupBox, QPushButton

    from rigidforge.jobs import load_step

    hexapod = Path(__file__).parent.parent / "data" / "hexapod-leg"
    doc = ProjectDocument()
    selection = SelectionModel()
    panel = PropertyPanel(doc, selection, "Select something")
    qtbot.addWidget(panel)
    (frame,) = doc.add_step(load_step(hexapod / "coxa-frame.step"), hexapod / "coxa-frame.step")
    selection.set({frame})
    body = panel.widget()
    assert body is not None
    titles = [b.title() for b in body.findChildren(QGroupBox)]
    assert "Material" not in titles  # no separate group: the hint is in Mass
    texts = " ".join(w.text() for w in body.findChildren(QLabel)).replace("\u200b", "")
    assert "The CAD file says PET Plastic, 1541 kg/m³." in texts
    use = panel.fields["cad.use"]
    assert isinstance(use, QPushButton)
    use.click()  # not in the presets: added from the file, and linked
    added = next(m for m in doc.model.materials if m.name == "PET Plastic")
    assert added.density == 1541.0 and added.note == "From the CAD file"
    assert doc.part(frame).mass == Density(density=1541.0, material=added.id)  # type: ignore[union-attr]
    assert "cad.use" not in panel.fields  # already its material: only the hint
    source = panel.fields["mass_source"]
    assert isinstance(source, QComboBox) and source.currentText() == MATERIAL
    doc.undo_stack.undo()  # one step: the library entry and the link go together
    assert not any(m.name == "PET Plastic" for m in doc.model.materials)
    assert doc.part(frame).mass is None  # type: ignore[union-attr]


def test_choosing_material_starts_from_the_cad_match(qtbot: QtBot) -> None:
    from pathlib import Path

    from rigidforge.jobs import load_step

    hexapod = Path(__file__).parent.parent / "data" / "hexapod-leg"
    doc = ProjectDocument()
    selection = SelectionModel()
    panel = PropertyPanel(doc, selection, "Select something")
    qtbot.addWidget(panel)
    servo = doc.add_step(load_step(hexapod / "xl330-Body.step"), hexapod / "xl330-Body.step")
    names = {pid: getattr(doc.cad_material(pid), "name", None) for pid in servo}
    case = next(pid for pid, name in names.items() if name == "Steel")
    selection.set({case})
    source = panel.fields["mass_source"]
    assert isinstance(source, QComboBox)
    source.setCurrentText(MATERIAL)  # "Steel" is a preset: picked from the CAD name
    assert doc.part(case).mass == Density(density=7850.0, material=preset_id("Steel"))  # type: ignore[union-attr]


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


def test_the_cad_hint_is_not_clipped_in_a_narrow_dock(qtbot: QtBot) -> None:
    from pathlib import Path

    from rigidforge.jobs import load_step

    hexapod = Path(__file__).parent.parent / "data" / "hexapod-leg"
    doc = ProjectDocument()
    selection = SelectionModel()
    panel = PropertyPanel(doc, selection, "Select something")
    qtbot.addWidget(panel)
    panel.resize(260, 900)  # a narrow Properties dock
    panel.show()
    qtbot.waitExposed(panel)
    (frame,) = doc.add_step(load_step(hexapod / "coxa-frame.step"), hexapod / "coxa-frame.step")
    selection.set({frame})
    qtbot.wait(50)
    body = panel.widget()
    assert body is not None
    (hint,) = [w for w in body.findChildren(QLabel) if "CAD file says" in w.text()]
    assert hint.width() > 0
    assert hint.height() >= hint.heightForWidth(hint.width())  # every wrapped line shows


def test_a_cad_density_that_differs_from_the_library_offers_both(qtbot: QtBot) -> None:
    """The brass insert says Brass, 8490 kg/m³; the Brass preset is 8500 (user report)."""
    from pathlib import Path

    from PySide6.QtWidgets import QPushButton

    from rigidforge.jobs import load_step

    hexapod = Path(__file__).parent.parent / "data" / "hexapod-leg"
    path = hexapod / "test-leg-link.step"
    doc = ProjectDocument()
    selection = SelectionModel()
    panel = PropertyPanel(doc, selection, "Select something")
    qtbot.addWidget(panel)
    ids = doc.add_step(load_step(path), path)
    insert = next(pid for pid in ids if getattr(doc.cad_material(pid), "density", None) == 8490.0)
    brass = preset_id("Brass")
    selection.set({insert})

    def texts() -> str:
        body = panel.widget()
        assert body is not None
        return " ".join(w.text() for w in body.findChildren(QLabel)).replace("​", "")

    assert "The CAD file says Brass, 8490 kg/m³. The library's Brass is 8500 kg/m³." in texts()
    typed = panel.fields["cad.use_density"]
    link = panel.fields["cad.use"]
    assert isinstance(typed, QPushButton) and typed.text() == "Use 8490 kg/m³"
    assert isinstance(link, QPushButton) and link.text() == "Use library Brass (8500)"
    typed.click()
    part = doc.part(insert)
    assert part is not None and part.mass == Density(density=8490.0)  # the file's value
    assert next(m for m in doc.model.materials if m.id == brass).density == 8500.0  # untouched
    assert "cad.use_density" not in panel.fields  # already the file's value
    link = panel.fields["cad.use"]
    assert isinstance(link, QPushButton)
    link.click()
    part = doc.part(insert)
    assert part is not None and part.mass == Density(density=8500.0, material=brass)
    assert "cad.use" not in panel.fields and "cad.use_density" in panel.fields
