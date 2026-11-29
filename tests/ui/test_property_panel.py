"""Property panel (M2 task 8), headless: editors change the model through undoable edits."""

import math

import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QGroupBox,
    QLabel,
    QLineEdit,
    QPushButton,
)
from pytestqt.qtbot import QtBot

from rigidforge.core import edits
from rigidforge.core.geometry import Pose
from rigidforge.core.kinematics import link_world_transforms
from rigidforge.core.model import (
    Density,
    JointLimits,
    JointType,
    MeasuredMass,
    Part,
    PartSource,
    RobotModel,
    SourceKind,
)
from rigidforge.ui.document import ProjectDocument
from rigidforge.ui.property_panel import PropertyPanel
from rigidforge.ui.selection import SelectionModel

pytestmark = pytest.mark.gui


def _setup(qtbot: QtBot) -> tuple[ProjectDocument, SelectionModel, PropertyPanel]:
    doc = ProjectDocument()
    source = PartSource(kind=SourceKind.STEP, asset="frame.step", sha256="0" * 64)
    model = RobotModel(name="m", parts=[Part(name=f"p{i}", source=source) for i in range(3)])
    base = edits.make_link_from_parts(model, [model.parts[0].id], "base")
    arm = edits.make_link_from_parts(model, [model.parts[1].id], "arm")
    limits = JointLimits(lower=-1.0, upper=1.0, effort=0.5, velocity=2.0)
    edits.add_joint(model, base.id, arm.id, JointType.REVOLUTE, None, (0.0, 0.0, 1.0), limits, "j")
    doc.set_model(model)
    selection = SelectionModel()
    panel = PropertyPanel(doc, selection, "Select something")
    qtbot.addWidget(panel)
    return doc, selection, panel


def _spin(panel: PropertyPanel, key: str) -> QDoubleSpinBox:
    widget = panel.fields[key]
    assert isinstance(widget, QDoubleSpinBox)
    return widget


def _texts(panel: PropertyPanel) -> str:
    body = panel.widget()
    assert body is not None
    return " ".join(label.text().replace("\u200b", "") for label in body.findChildren(QLabel))


def test_empty_and_mixed_selections(qtbot: QtBot) -> None:
    doc, selection, panel = _setup(qtbot)
    assert "Select something" in _texts(panel)
    selection.set({doc.model.links[0].id, doc.model.parts[2].id})
    assert "2 items selected" in _texts(panel)


def test_part_name_mass_source_and_density(qtbot: QtBot) -> None:
    doc, selection, panel = _setup(qtbot)
    part = doc.model.parts[2]
    selection.set({part.id})
    name = panel.fields["name"]
    assert isinstance(name, QLineEdit)
    name.setText("bracket")
    name.editingFinished.emit()
    assert doc.part(part.id).name == "bracket"  # type: ignore[union-attr]
    combo = panel.fields["mass_source"]
    assert isinstance(combo, QComboBox)
    combo.setCurrentText("Density (typed)")
    assert doc.part(part.id).mass == Density(density=1000.0)  # type: ignore[union-attr]
    count = doc.undo_stack.count()
    for value in (300.0, 310.0, 318.0):
        _spin(panel, "density").setValue(value)
    assert doc.part(part.id).mass == Density(density=318.0)  # type: ignore[union-attr]
    assert doc.undo_stack.count() == count + 1  # typed values merge into one undo step
    doc.undo_stack.undo()
    assert doc.part(part.id).mass == Density(density=1000.0)  # type: ignore[union-attr]
    assert _spin(panel, "density").value() == 1000.0  # the form follows undo
    combo = panel.fields["mass_source"]
    assert isinstance(combo, QComboBox)
    combo.setCurrentText("Measured mass")
    _spin(panel, "measured_mass").setValue(12.5)
    assert doc.part(part.id).mass == MeasuredMass(mass=0.0125)  # type: ignore[union-attr]


def test_density_for_several_parts_at_once(qtbot: QtBot) -> None:
    doc, selection, panel = _setup(qtbot)
    selection.set({p.id for p in doc.model.parts})
    assert "all 3 parts" in _texts(panel)
    combo = panel.fields["mass_source"]
    assert isinstance(combo, QComboBox)
    combo.setCurrentText("Density (typed)")
    _spin(panel, "density").setValue(1240.0)
    assert all(p.mass == Density(density=1240.0) for p in doc.model.parts)


def test_inertia_override_units(qtbot: QtBot) -> None:
    doc, selection, panel = _setup(qtbot)
    link = doc.model.links[1]
    selection.set({link.id})
    box = panel.fields["override"]
    assert isinstance(box, QGroupBox)
    box.setChecked(True)
    override = doc.link(link.id).inertial_override  # type: ignore[union-attr]
    assert override is not None
    _spin(panel, "override.mass").setValue(18.0)
    _spin(panel, "override.ixx").setValue(2555.525)
    _spin(panel, "override.com.y").setValue(-9.24)
    override = doc.link(link.id).inertial_override  # type: ignore[union-attr]
    assert override is not None
    assert override.mass == pytest.approx(0.018)
    assert override.inertia.ixx == pytest.approx(2.555525e-6)
    assert override.com == pytest.approx((0.0, -0.00924, 0.0))
    box = panel.fields["override"]
    assert isinstance(box, QGroupBox)
    box.setChecked(False)
    assert doc.link(link.id).inertial_override is None  # type: ignore[union-attr]


def test_joint_type_limits_origin_axis_dynamics(qtbot: QtBot) -> None:
    doc, selection, panel = _setup(qtbot)
    joint = doc.model.joints[0]
    arm = joint.child
    selection.set({joint.id})
    _spin(panel, "limits.lower").setValue(-45.0)
    assert doc.joint(joint.id).limits.lower == pytest.approx(-math.pi / 4)  # type: ignore[union-attr]
    _spin(panel, "origin.xyz.x").setValue(43.5)
    _spin(panel, "origin.rpy.z").setValue(90.0)
    frame = link_world_transforms(doc.model)[arm]
    assert frame[:3, 3] == pytest.approx((0.0435, 0.0, 0.0))
    assert np.allclose(frame[:3, 0], (0.0, 1.0, 0.0), atol=1e-12)
    axis_box = panel.fields["axis_choice"]
    assert isinstance(axis_box, QComboBox) and axis_box.currentData() == "mate"
    axis_box.setCurrentIndex(axis_box.findData("y"))
    assert doc.joint(joint.id).axis == (0.0, 1.0, 0.0)  # type: ignore[union-attr]
    reverse = panel.fields["axis_reverse"]
    assert isinstance(reverse, QCheckBox)
    reverse.click()
    assert doc.joint(joint.id).axis == pytest.approx((0.0, -1.0, 0.0))  # type: ignore[union-attr]
    axis_box = panel.fields["axis_choice"]
    assert isinstance(axis_box, QComboBox)
    axis_box.setCurrentIndex(axis_box.findData("custom"))
    _spin(panel, "axis.x").setValue(0.6)
    assert doc.joint(joint.id).axis[0] == pytest.approx(0.6)  # type: ignore[union-attr]
    _spin(panel, "dynamics.damping").setValue(0.05)
    assert doc.joint(joint.id).dynamics.damping == 0.05  # type: ignore[union-attr]
    type_box = panel.fields["type"]
    assert isinstance(type_box, QComboBox)
    type_box.setCurrentIndex(type_box.findData(JointType.FIXED))
    assert doc.joint(joint.id).limits is None  # type: ignore[union-attr]
    assert "limits.lower" not in panel.fields
    type_box = panel.fields["type"]
    assert isinstance(type_box, QComboBox)
    type_box.setCurrentIndex(type_box.findData(JointType.PRISMATIC))
    limits = doc.joint(joint.id).limits  # type: ignore[union-attr]
    assert limits is not None and limits.upper == pytest.approx(0.01)
    assert _spin(panel, "limits.upper").value() == pytest.approx(10.0)  # shown in mm


def test_refused_edit_shows_an_error_and_keeps_the_model(qtbot: QtBot) -> None:
    doc, selection, panel = _setup(qtbot)
    arm = doc.model.links[1]
    selection.set({arm.id})
    before = doc.model.model_copy(deep=True)
    name = panel.fields["name"]
    assert isinstance(name, QLineEdit)
    name.setText("base")
    name.editingFinished.emit()
    assert doc.model == before
    assert "already used" in panel.error and "already used" in _texts(panel)
    name = panel.fields["name"]
    assert isinstance(name, QLineEdit) and name.text() == "arm"


def test_panel_is_in_the_properties_dock(qtbot: QtBot) -> None:
    from rigidforge.ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    assert window.docks["properties"].widget() is window.properties
    assert isinstance(Pose(), Pose)


def test_long_names_wrap_and_rows_get_their_full_height(qtbot: QtBot) -> None:
    from rigidforge.ui.property_panel import ZWSP, breakable

    assert breakable("a-b_c.d") == f"a-{ZWSP}b_{ZWSP}c.{ZWSP}d"
    doc, selection, panel = _setup(qtbot)
    long_path = ["xl330-servo:1", "XL330_B3B_EH:1", "94387A515-M2-8-JIS-Steel-PHS:1"]
    part = doc.model.parts[2]
    panel.resize(240, 600)
    panel.show()
    qtbot.waitExposed(panel)
    selection.set({part.id})
    # the panel's width without the long names: wider fonts (DejaVu Sans in CI) need more
    # than 240 px for the fields alone, which is not what this test is about
    base = panel.horizontalScrollBar().maximum()
    source = part.source.model_copy(
        update={"assembly_path": long_path, "original_path": "/cad/coxa-link.step"}
    )
    doc.execute("src", lambda m: edits.set_fields(m, part.id, source=source))
    selection.set(set())
    selection.set({part.id})
    body = panel.widget()
    assert body is not None
    labels = {lab.text().replace(ZWSP, ""): lab for lab in body.findChildren(QLabel)}
    assert "coxa-link.step" in labels
    instance = labels[" / ".join(long_path)]
    qtbot.waitUntil(lambda: instance.height() >= instance.heightForWidth(instance.width()))
    assert instance.heightForWidth(instance.width()) > instance.fontMetrics().height() * 2
    assert panel.horizontalScrollBar().maximum() <= base  # the long names wrap


def test_link_form_edits_the_mass_of_all_its_parts(qtbot: QtBot) -> None:
    doc, selection, panel = _setup(qtbot)
    link = doc.model.links[0]
    source = doc.model.parts[2]
    doc.execute("move", lambda m: edits.assign_parts(m, [source.id], link.id))
    selection.set({link.id})
    assert "Mass of its 2 parts" in " ".join(
        b.title()
        for b in panel.widget().findChildren(QGroupBox)  # type: ignore[union-attr]
    )
    combo = panel.fields["mass_source"]
    assert isinstance(combo, QComboBox)
    combo.setCurrentText("Density (typed)")
    _spin(panel, "density").setValue(318.0)
    assert all(p.mass == Density(density=318.0) for p in doc.parts_of_link(link.id))
    assert doc.model.parts[1].mass is None  # the other link's part is untouched
    box = panel.fields["override"]
    assert isinstance(box, QGroupBox)
    box.setChecked(True)
    assert "not used for this link" in _texts(panel)


def test_status_bar_follows_a_rename(qtbot: QtBot) -> None:
    from rigidforge.ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    link = window.edit_actions.do_add_link()
    assert link is not None
    window.edit_actions.do_rename("coxa")
    assert window.statusBar().currentMessage() == "Selected coxa"


def test_export_flags_for_a_part_several_parts_and_a_link(qtbot: QtBot) -> None:
    from PySide6.QtWidgets import QCheckBox

    doc, selection, panel = _setup(qtbot)
    first, second, loose = doc.model.parts
    selection.set({loose.id})
    visual = panel.fields["export.visual"]
    assert isinstance(visual, QCheckBox) and visual.isChecked()
    visual.click()
    assert doc.part(loose.id).visual is False  # type: ignore[union-attr]
    assert doc.part(loose.id).collision is True  # type: ignore[union-attr]
    selection.set({first.id, loose.id})  # mixed: a partial tick, a click sets both
    visual = panel.fields["export.visual"]
    assert isinstance(visual, QCheckBox)
    assert visual.checkState() == Qt.CheckState.PartiallyChecked
    visual.click()
    assert doc.part(first.id).visual and doc.part(loose.id).visual  # type: ignore[union-attr]
    link = doc.model.links[0]
    doc.execute("move", lambda m: edits.assign_parts(m, [loose.id], link.id))
    selection.set({link.id})
    collision = panel.fields["export.collision"]
    assert isinstance(collision, QCheckBox)
    collision.click()
    assert all(not p.collision for p in doc.parts_of_link(link.id))
    assert doc.part(second.id).collision  # type: ignore[union-attr]
    doc.undo_stack.undo()
    assert all(p.collision for p in doc.parts_of_link(link.id))


def test_link_and_part_placement_and_child_anchor(qtbot: QtBot) -> None:
    doc, selection, panel = _setup(qtbot)
    base, arm = doc.model.links
    loose = doc.model.parts[2]
    joint = doc.model.joints[0]
    selection.set({base.id})  # a root link: editable placement
    _spin(panel, "placement.xyz.z").setValue(25.0)
    assert link_world_transforms(doc.model)[base.id][2, 3] == pytest.approx(0.025)
    assert link_world_transforms(doc.model)[arm.id][2, 3] == pytest.approx(0.025)  # follows
    selection.set({arm.id})  # jointed: placed by its joint
    assert "placement.xyz.x" not in panel.fields and "Placed by joint j" in _texts(panel)
    selection.set({joint.id})
    _spin(panel, "anchor.xyz.x").setValue(10.0)
    assert doc.joint(joint.id).child_anchor.xyz == pytest.approx((0.01, 0.0, 0.0))  # type: ignore[union-attr]
    arm_world = link_world_transforms(doc.model)[arm.id]
    assert arm_world[0, 3] == pytest.approx(-0.01)  # the child moved back along x
    selection.set({loose.id})  # no geometry loaded: read-only, with the note
    assert "placement.xyz.x" not in panel.fields
    assert "multi-part STEP assembly" in _texts(panel)


def test_single_part_file_placement_is_editable(qtbot: QtBot) -> None:
    from pathlib import Path

    from rigidforge.jobs import load_step

    hexapod = Path(__file__).parent.parent / "data" / "hexapod-leg"
    doc = ProjectDocument()
    selection = SelectionModel()
    panel = PropertyPanel(doc, selection, "Select something")
    qtbot.addWidget(panel)
    (coxa,) = doc.add_step(load_step(hexapod / "coxa-frame.step"), hexapod / "coxa-frame.step")
    servo = doc.add_step(load_step(hexapod / "xl330-Body.step"), hexapod / "xl330-Body.step")
    selection.set({coxa})
    _spin(panel, "placement.xyz.y").setValue(5.0)
    assert doc.part(coxa).placement.xyz == pytest.approx((0.0, 0.005, 0.0))  # type: ignore[union-attr]
    selection.set({servo[0]})
    assert "placement.xyz.y" not in panel.fields  # part of a 16-part assembly: read-only


def test_orient_geometry_fields_buttons_centre_and_reset_to_cad(qtbot: QtBot) -> None:
    from pathlib import Path

    from PySide6.QtWidgets import QPushButton

    from rigidforge.core.transforms import matrix_from_pose
    from rigidforge.jobs import load_step

    hexapod = Path(__file__).parent.parent / "data" / "hexapod-leg"
    doc = ProjectDocument()
    selection = SelectionModel()
    panel = PropertyPanel(doc, selection, "Select something")
    qtbot.addWidget(panel)
    parts = doc.add_step(load_step(hexapod / "xl330-Body.step"), hexapod / "xl330-Body.step")
    link = doc.execute("make", lambda m: edits.make_link_from_parts(m, parts))
    selection.set({link.id})
    cad = doc.cad_placements(link.id)
    frame = link_world_transforms(doc.model)[link.id].copy()

    def click(key: str) -> None:
        button = panel.fields[key]
        assert isinstance(button, QPushButton)
        button.click()

    assert all(
        _spin(panel, f"orient.{k}.{a}").value() == 0.0 for k in ("rpy", "xyz") for a in "xyz"
    )
    click("orient.x+90")
    assert _spin(panel, "orient.rpy.x").value() == pytest.approx(90.0)  # the field follows
    assert np.allclose(link_world_transforms(doc.model)[link.id], frame)  # axes unchanged
    _spin(panel, "orient.xyz.z").setValue(5.0)  # absolute: 5 mm from CAD
    offset = doc.link_geometry_offset(link.id)
    assert offset is not None and offset[2, 3] == pytest.approx(0.005)
    assert offset[:3, :3] == pytest.approx(np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]]), abs=1e-12)
    click("orient.centre")
    bounds = doc.link_geometry_bounds(link.id)
    assert bounds is not None and np.allclose((bounds[0] + bounds[1]) / 2, 0.0, atol=1e-12)
    count = doc.undo_stack.count()
    click("orient.centre")  # already centred: nothing, and no undo step
    assert doc.undo_stack.count() == count
    click("orient.reset")
    assert all(np.allclose(matrix_from_pose(doc.part(k).placement), cad[k]) for k in cad)  # type: ignore[union-attr]
    assert (
        _spin(panel, "orient.rpy.x").value() == 0.0 and _spin(panel, "orient.xyz.z").value() == 0.0
    )
    count = doc.undo_stack.count()
    click("orient.reset")  # already at CAD: no undo step
    assert doc.undo_stack.count() == count
    moved = np.eye(4)
    moved[0, 3] = 0.01
    doc.execute("nudge", lambda m: edits.set_part_placements(m, {parts[0]: moved @ cad[parts[0]]}))
    assert doc.link_geometry_offset(link.id) is None
    assert "orient.rpy.x" not in panel.fields and "moved separately" in _texts(panel)
    click("orient.reset")  # still puts every part back
    assert doc.link_geometry_offset(link.id) is not None


def test_mass_source_reaches_parts_with_the_same_name(qtbot: QtBot) -> None:
    doc, selection, panel = _setup(qtbot)
    screws = [
        Part(name="screw", source=doc.model.parts[0].source, link=doc.model.parts[0].link)
        for _ in range(3)
    ]
    doc.set_model(doc.model.model_copy(update={"parts": [*doc.model.parts, *screws]}))
    selection.set({screws[0].id})
    assert "Also applies to 2 other parts with the same name" in _texts(panel)
    count = doc.undo_stack.count()
    combo = panel.fields["mass_source"]
    assert isinstance(combo, QComboBox)
    combo.setCurrentText("Measured mass")
    _spin(panel, "measured_mass").setValue(0.4)
    screw_masses = [doc.part(s.id).mass for s in screws]  # type: ignore[union-attr]
    assert screw_masses == [MeasuredMass(mass=0.0004)] * 3
    assert all(p.mass is None for p in doc.model.parts if p.name != "screw")  # others alone
    doc.undo_stack.undo()
    doc.undo_stack.undo()
    assert doc.undo_stack.count() == count + 2  # one step for the source, one for the value
    assert all(doc.part(s.id).mass is None for s in screws)  # type: ignore[union-attr]


def test_density_shows_the_mass_and_measured_mass_the_density(qtbot: QtBot) -> None:
    import numpy as np

    from rigidforge.physics.live import unit_key
    from rigidforge.physics.mass import InertiaMethod, UnitMassProperties

    doc, selection, panel = _setup(qtbot)
    part = doc.model.parts[2]
    selection.set({part.id})
    combo = panel.fields["mass_source"]
    assert isinstance(combo, QComboBox)
    combo.setCurrentText("Density (typed)")
    label = panel.fields["computed_mass"]
    assert isinstance(label, QLabel) and label.text() == "unknown (geometry not loaded)"
    volume = 2e-6  # 2 cm³
    doc.units[unit_key(part)] = UnitMassProperties(
        volume, np.zeros(3), np.eye(3) * 1e-12, InertiaMethod.BREP_EXACT
    )
    _spin(panel, "density").setValue(1250.0)
    label = panel.fields["computed_mass"]
    assert isinstance(label, QLabel) and label.text() == "2.500"  # 1250 kg/m³ x 2 cm³
    combo = panel.fields["mass_source"]
    assert isinstance(combo, QComboBox)
    combo.setCurrentText("Measured mass")
    _spin(panel, "measured_mass").setValue(3.0)
    label = panel.fields["computed_density"]
    assert isinstance(label, QLabel) and label.text() == "1500.0"  # 3 g / 2 cm³
    assert "computed_mass" not in panel.fields


def test_parts_weighed_together_and_how_the_mass_is_shared(qtbot: QtBot) -> None:
    import numpy as np

    from rigidforge.physics.live import unit_key
    from rigidforge.physics.mass import InertiaMethod, UnitMassProperties

    doc, selection, panel = _setup(qtbot)
    parts = doc.model.parts
    # the three parts: 1, 1 and 2 cm³ (different assembly paths, so different geometry)
    for i, part in enumerate(parts):
        part.source = part.source.model_copy(update={"assembly_path": [f"p{i}"]})
        volume = 2e-6 if i == 2 else 1e-6
        doc.units[unit_key(part)] = UnitMassProperties(
            volume, np.zeros(3), np.eye(3) * 1e-12, InertiaMethod.BREP_EXACT
        )
    ids = {p.id for p in parts}
    selection.set(ids)
    combo = panel.fields["mass_source"]
    assert isinstance(combo, QComboBox)
    combo.setCurrentText("Measured mass, all together")
    (group,) = doc.model.mass_groups
    assert set(group.parts) == ids
    total = panel.fields["group_mass"]
    assert isinstance(total, QDoubleSpinBox)
    total.setValue(8.0)
    assert doc.model.mass_groups[0].mass == pytest.approx(0.008)
    text = panel.fields["group_explain"].text().replace("​", "")  # type: ignore[union-attr]
    assert "Every part gets 2000.0 kg/m³" in text and "4.000 cm³" in text
    # scaling needs each part's own density: say so plainly
    share = panel.fields["mass_share"]
    assert isinstance(share, QComboBox)
    share.setCurrentText("Scaling their own densities")
    text = panel.fields["group_explain"].text().replace("​", "")  # type: ignore[union-attr]
    assert "needs a density of its own" in text
    # one member on its own: its group, its share and a way out
    selection.set({parts[2].id})
    assert "Weighed together with 2 other parts" in _texts(panel)
    leave = panel.fields["leave_group"]
    assert isinstance(leave, QPushButton)
    share_text = panel.fields["group_share"].text()  # type: ignore[union-attr]
    assert "needs a density of its own" in share_text
    leave.click()
    assert parts[2].id not in doc.model.mass_groups[0].parts
    # a new source for the whole selection ends the group
    selection.set(ids)
    combo = panel.fields["mass_source"]
    assert isinstance(combo, QComboBox)
    combo.setCurrentText("Density (typed)")
    assert doc.model.mass_groups == []


def _editor(panel: PropertyPanel, title: str) -> QGroupBox:
    body = panel.widget()
    assert body is not None
    boxes = [b for b in body.findChildren(QGroupBox) if b.title() == title]
    assert len(boxes) == 1, [b.title() for b in body.findChildren(QGroupBox)]
    return boxes[0]


def _rows(box: QGroupBox) -> list[str]:
    return [
        label.text()
        for label in box.findChildren(QLabel)
        if label.text().startswith(("Position", "Rotation"))
    ]


def test_every_frame_editor_has_the_same_rows_and_turn_buttons(qtbot: QtBot) -> None:
    """Task 17: placements, joint frames and joint origins share one editor."""
    doc, selection, panel = _setup(qtbot)
    base = doc.model.links[0]
    joint = doc.model.joints[0]
    selection.set({base.id})
    box = _editor(panel, "Placement")
    assert _rows(box) == ["Position in the world (mm)", "Rotation in the world (deg)"]
    assert all(f"placement.{a}{d}" in panel.fields for a in "xyz" for d in ("+90", "-90"))
    selection.set({joint.id})
    for title, key, frame in (
        ("Origin (joint frame on the parent)", "origin", "the parent link"),
        ("Child anchor (joint frame on the child)", "anchor", "the child link"),
    ):
        assert _rows(_editor(panel, title)) == [
            f"Position in {frame} (mm)",
            f"Rotation in {frame} (deg)",
        ]
        assert f"{key}.z+90" in panel.fields and f"{key}.rpy.z" in panel.fields


def test_placement_turns_in_place_and_resets(qtbot: QtBot) -> None:
    doc, selection, panel = _setup(qtbot)
    base = doc.model.links[0]
    selection.set({base.id})
    reset = panel.fields["placement.reset"]
    assert isinstance(reset, QPushButton) and not reset.isEnabled()  # already at the origin
    _spin(panel, "placement.xyz.x").setValue(10.0)
    button = panel.fields["placement.z+90"]
    assert isinstance(button, QPushButton)
    button.click()
    placement = doc.link(base.id).placement  # type: ignore[union-attr]
    assert placement.xyz == pytest.approx((0.01, 0.0, 0.0))  # in place: position kept
    assert _spin(panel, "placement.rpy.z").value() == pytest.approx(90.0)
    reset = panel.fields["placement.reset"]
    assert isinstance(reset, QPushButton) and reset.isEnabled()
    reset.click()
    assert np.allclose(link_world_transforms(doc.model)[base.id], np.eye(4))
    doc.undo_stack.undo()  # one undo step per action
    assert _spin(panel, "placement.rpy.z").value() == pytest.approx(90.0)


def test_read_only_frames_show_the_same_fields_disabled(qtbot: QtBot) -> None:
    doc, selection, panel = _setup(qtbot)
    selection.set({doc.model.parts[2].id})  # geometry not loaded: read-only
    box = _editor(panel, "Placement")
    assert _rows(box) == ["Position in the import frame (mm)", "Rotation in the import frame (deg)"]
    spins = box.findChildren(QDoubleSpinBox)
    assert len(spins) == 6 and not any(s.isEnabled() for s in spins)
    assert not box.findChildren(QPushButton)
