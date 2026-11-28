"""Property panel: edit the selected link, joint or part (M2 task 8).

Every change is one undoable ``ProjectDocument.execute`` call with a merge key per item and
field, so stepping a spin box or retyping a value folds into one undo step. Spin boxes have
keyboard tracking off: a value is applied on Enter, focus out or an arrow step, not on each
keystroke. A refused edit (``EditError``, for example a duplicate name) is shown in the panel
and the form is reset to the model's values.

Display units (the model is SI): lengths in mm, angles in degrees, mass in g, inertia in
g·mm² (1 g·mm² = 1e-9 kg·m²), density in kg/m³, effort in N·m or N, velocity in rad/s or m/s.

Several selected parts share one mass editor ("applies to N parts"), so a density can be set
on every frame of a link at once. Other mixed selections show a count only.
"""

import math
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any
from uuid import UUID

import numpy as np
from numpy.typing import NDArray
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from rigidforge.app import collision as collision_view
from rigidforge.app.joints import JointDefaults, limits_for_type
from rigidforge.app.mass_view import (
    DEFAULT_DENSITY,
    DENSITY,
    MASS_SOURCES,
    MATERIAL,
    group_shares,
    mass_source_label,
    own_total,
)
from rigidforge.app.text import cad_material_text
from rigidforge.core import edits
from rigidforge.core.geometry import InertiaTensor, Pose
from rigidforge.core.joint_origins import find_joint_origin, joint_origin_frame
from rigidforge.core.kinematics import link_world_transforms
from rigidforge.core.mating import axis_choice, joint_axis
from rigidforge.core.model import (
    DEFAULT_COLLISION_THRESHOLD,
    MAX_COLLISION_THRESHOLD,
    MIN_COLLISION_THRESHOLD,
    CollisionShape,
    Density,
    InertialOverride,
    Joint,
    JointDynamics,
    JointLimits,
    JointOrigin,
    JointType,
    Link,
    LinkGroup,
    LoopConstraint,
    LoopConstraintType,
    Massless,
    MassShare,
    MassSource,
    Material,
    MeasuredGroup,
    MeasuredMass,
    Part,
    RobotModel,
)
from rigidforge.core.transforms import (
    matrix_from_pose,
    pose_from_matrix,
    rotation_from_rpy,
    rpy_from_rotation,
)
from rigidforge.importers.step import CadMaterial
from rigidforge.physics.mass import own_density
from rigidforge.ui.document import ItemKind, ProjectDocument
from rigidforge.ui.joint_dialog import AXIS_LABELS
from rigidforge.ui.selection import SelectionModel

MM = 1000.0
G = 1000.0
G_MM2 = 1e9
"""kg·m² to g·mm²."""
TOGETHER = "Measured mass, all together"
"""Several parts weighed together: one ``MeasuredGroup``."""
EACH = "Measured mass, each part"
"""Several parts, each weighing the same on its own."""
SHARE_LABELS = {
    MassShare.SAME_DENSITY: "One density for all parts",
    MassShare.SCALE_DENSITIES: "Scaling their own densities",
}
NO_PARENT_ORIGIN = "(none: the numeric origin below)"
DEFAULT_GROUP_MASS = 0.01
"""kg, when the parts' own sources give no total to start from."""


def _spin(
    value: float, low: float = -1e9, high: float = 1e9, decimals: int = 4, step: float = 1.0
) -> QDoubleSpinBox:
    spin = QDoubleSpinBox()
    spin.setRange(low, high)
    spin.setDecimals(decimals)
    spin.setSingleStep(step)
    spin.setKeyboardTracking(False)
    spin.setMinimumWidth(56)
    spin.setValue(value)
    return spin


ZWSP = "\u200b"
"""Zero-width space: a line-break opportunity that draws nothing."""


def breakable(text: str) -> str:
    """Allow long CAD names (no spaces) to wrap after - _ . / : characters."""
    for ch in "-_./:":
        text = text.replace(ch, ch + ZWSP)
    return text


def _wrapped(text: str) -> QLabel:
    label = QLabel(breakable(text))
    label.setWordWrap(True)  # not selectable: a copy would include the zero-width spaces
    return label


LOOP_KIND_LABELS = {
    LoopConstraintType.CONNECT: "Connect (points meet)",
    LoopConstraintType.WELD: "Weld (frames meet)",
}


class PropertyPanel(QScrollArea):
    compute_collisions = Signal(list)
    """The Compute button: these part IDs' collision hulls or pieces are wanted now."""

    def __init__(
        self,
        document: ProjectDocument,
        selection: SelectionModel,
        empty_text: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("property_panel")
        self.setWidgetResizable(True)
        # Fit the dock's width: long rows wrap instead of scrolling sideways.
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document = document
        self.selection = selection
        self.empty_text = empty_text
        self.joint_defaults = JointDefaults()
        """Limits for a joint whose type changes (Edit > Settings)."""
        self.default_density = DEFAULT_DENSITY
        """kg/m³ for a part switched to Density (Edit > Settings)."""
        self._applying = False
        self._custom_axis: set[UUID] = set()
        """Joints whose axis the user set to Custom (even if it equals a basis direction)."""
        self.error = ""
        self.fields: dict[str, QWidget] = {}
        """Editors by a stable key (for tests and focus handling)."""
        selection.changed.connect(lambda _ids: self.rebuild())
        document.changed.connect(self._on_document_changed)
        self.rebuild()

    # -- plumbing ------------------------------------------------------------------------

    def _on_document_changed(self) -> None:
        if not self._applying:
            self.rebuild()

    def _apply(self, text: str, merge_key: str | None, edit: Callable[[RobotModel], Any]) -> bool:
        self._applying = True
        try:
            self.document.execute(text, edit, merge_key)
            self.error = ""
            ok = True
        except (edits.EditError, ValueError) as exc:
            self.error = str(exc).splitlines()[0]
            ok = False
        finally:
            self._applying = False
        self.rebuild()  # show what the model holds now (and the error, if any)
        return ok

    def _set(self, item_id: UUID, field: str, value: Any, text: str) -> bool:
        return self._apply(
            text, f"{item_id}:{field}", lambda m: edits.set_fields(m, item_id, **{field: value})
        )

    # -- building ------------------------------------------------------------------------

    def rebuild(self) -> None:
        self.fields = {}
        body = QWidget()
        layout = QVBoxLayout(body)
        doc, ids = self.document, self.selection.ids
        kinds = {doc.kind_of(i) for i in ids}
        if not ids or None in kinds:
            self._message(layout, self.empty_text)
        elif len(ids) == 1:
            (item_id,) = ids
            if (part := doc.part(item_id)) is not None:
                self._part_form(layout, [part])
            elif (link := doc.link(item_id)) is not None:
                self._link_form(layout, link)
            elif (joint := doc.joint(item_id)) is not None:
                self._joint_form(layout, joint)
            elif (found := doc.joint_origin(item_id)) is not None:
                self._joint_origin_form(layout, found[0], found[1])
            elif (group := doc.link_group(item_id)) is not None:
                self._link_group_form(layout, group)
            elif (loop := doc.loop_constraint(item_id)) is not None:
                self._loop_form(layout, loop)
        elif kinds == {ItemKind.PART}:
            parts = [p for p in doc.model.parts if p.id in ids]
            self._part_form(layout, parts)
        else:
            self._message(layout, f"{len(ids)} items selected. Select one item, or only parts.")
        if self.error:
            error = QLabel(self.error)
            error.setObjectName("property_error")
            error.setWordWrap(True)
            error.setStyleSheet("color: palette(highlight); font-weight: 600;")
            layout.addWidget(error)
        # A trailing stretch keeps the groups at the top. (Aligning the layout to the top
        # instead would size each group from its sizeHint, ignoring wrapped rows' heights.)
        layout.addStretch(1)
        # The edit that triggered this rebuild usually comes from a signal of a widget in the
        # old form. setWidget would delete that widget while its signal is still running
        # (a crash), so detach the old form and let Qt delete it once control returns.
        old = self.takeWidget()
        if old is not None:
            old.hide()
            old.deleteLater()
        self.setWidget(body)
        self._fit()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        """Give the form the height its wrapped rows need at the current width.

        QScrollArea sizes its widget from ``sizeHint`` and ignores height-for-width, so
        wrapped labels would keep one line of height and be cut off.
        """
        body = self.widget()
        layout = body.layout() if body is not None else None
        if body is None or layout is None:
            return
        width = self.viewport().width()
        height = layout.totalHeightForWidth(width) if layout.hasHeightForWidth() else -1
        body.setMinimumHeight(max(height, layout.totalMinimumSize().height()))

    def _message(self, layout: QVBoxLayout, text: str) -> None:
        label = QLabel(text)
        label.setObjectName("empty_state")
        label.setWordWrap(True)
        layout.addWidget(label)

    def _group(self, layout: QVBoxLayout, title: str) -> QFormLayout:
        box = QGroupBox(title)
        form = QFormLayout(box)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        layout.addWidget(box)
        return form

    def _name_row(self, form: QFormLayout, item_id: UUID, name: str) -> None:
        edit = QLineEdit(name)
        self.fields["name"] = edit

        def commit() -> None:
            new = edit.text().strip()
            if new != name:
                self._set(item_id, "name", new, f"Rename {name}")

        edit.editingFinished.connect(commit)
        form.addRow("Name:", edit)

    def _vector_row(
        self,
        form: QFormLayout,
        label: str,
        key: str,
        values: tuple[float, float, float],
        on_change: Callable[[tuple[float, float, float]], object],
        decimals: int = 4,
    ) -> None:
        row = QWidget()
        box = QHBoxLayout(row)
        box.setContentsMargins(0, 0, 0, 0)
        spins = [_spin(v, decimals=decimals) for v in values]
        for i, spin in enumerate(spins):
            # Three across a narrow dock: no arrow buttons (typing and the wheel still work).
            spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
            spin.setMinimumWidth(48)
            self.fields[f"{key}.{'xyz'[i]}"] = spin
            box.addWidget(spin)

        def changed() -> None:
            x, y, z = (s.value() for s in spins)
            on_change((x, y, z))

        for spin in spins:
            spin.valueChanged.connect(changed)
        form.addRow(label, row)

    # -- parts ---------------------------------------------------------------------------

    def _part_form(self, layout: QVBoxLayout, parts: list[Part]) -> None:
        first = parts[0]
        many = len(parts) > 1
        form = self._group(layout, f"Part ({len(parts)} selected)" if many else "Part")
        if many:
            form.addRow(_wrapped(f"Mass edits apply to all {len(parts)} parts."))
        else:
            self._name_row(form, first.id, first.name)
            source = first.source
            file_name = Path(source.original_path).name if source.original_path else source.asset
            file_label = _wrapped(file_name)
            file_label.setToolTip(f"Stored as assets/{source.asset}")
            form.addRow("File:", file_label)
            path = " / ".join(source.assembly_path) or "(single shape)"
            form.addRow("Instance:", _wrapped(path))
            link = self.document.link(first.link) if first.link else None
            form.addRow("Link:", _wrapped(link.name if link else "(unassigned)"))
            editable = self.document.part_from_single_part_file(first.id)
            frame = "link" if link else "import frame"
            self._pose_group(
                layout,
                "Placement",
                "placement",
                first.placement,
                (first.id, "placement", first.name),
                frame=f"the {frame}",
                editable=editable,
                reset="Reset" if editable else None,
                note=None
                if editable
                else "Part of a multi-part STEP assembly: its position comes from CAD. "
                "Move its link instead.",
            )
        self._mass_group(layout, parts, "Mass")
        self._export_group(layout, parts, "Export")
        if not many:
            self._override_group(layout, first.id, first.inertial_override, "part file frame")

    def _mass_group(
        self, layout: QVBoxLayout, parts: list[Part], title: str, note: str | None = None
    ) -> None:
        """One mass editor for these parts.

        Own mass sources apply to every one of them and to every other part with the same
        name (``edits.same_name_parts``). With several parts, "Measured mass, all
        together" records one measured mass for the selection (a ``MeasuredGroup``) and
        explains how it is shared; a single part in a group shows its group and its share.
        """
        first = parts[0]
        many = len(parts) > 1
        model = self.document.model
        mass = self._group(layout, title)
        if note:
            mass.addRow(_wrapped(note))
        selected = [p.id for p in parts]
        group = model.mass_group_of(first.id)
        together = many and group is not None and set(group.parts) == set(selected)
        member = not many and group is not None
        if member and group is not None:
            self._group_member_rows(mass, first, group)
        combo = QComboBox()
        if many:
            combo.addItems(["Not set", MATERIAL, DENSITY, TOGETHER, EACH, "Massless"])
            if together:
                combo.setCurrentText(TOGETHER)
            elif isinstance(first.mass, MeasuredMass):
                combo.setCurrentText(EACH)
            else:
                combo.setCurrentText(mass_source_label(first.mass))
        else:
            combo.addItems(MASS_SOURCES)
            combo.setCurrentText(mass_source_label(first.mass))
        self.fields["mass_source"] = combo
        if many and not together and len({repr(p.mass) for p in parts}) > 1:
            mass.addRow(
                _wrapped(f"The parts differ; showing {first.name}. A change applies to all.")
            )
        mass.addRow("Own source:" if member else "Source:", combo)
        ids = edits.same_name_parts(model, selected)
        others = len(ids) - len(parts)
        if others and not together:
            mass.addRow(
                _wrapped(
                    f"Also applies to {others} other part{'s' * (others != 1)} with the same name."
                )
            )
        what = f"{len(ids)} parts" if len(ids) > 1 else first.name

        def set_mass(source: MassSource | None, field: str) -> None:
            def edit(model: RobotModel) -> None:
                if many:  # a new source for the selection ends a group it formed
                    edits.leave_mass_groups(model, selected)
                for part_id in ids:
                    edits.set_fields(model, part_id, mass=source)

            self._apply(f"Set mass of {what}", f"{','.join(map(str, ids))}:{field}", edit)

        def source_changed(label: str) -> None:
            if label == TOGETHER:
                total = self._own_total(parts) or DEFAULT_GROUP_MASS
                self._apply(
                    f"Weigh {len(parts)} parts together",
                    None,
                    lambda m: edits.set_mass_group(m, selected, total),
                )
                return
            if label == MATERIAL:
                material = self._default_material(parts)
                if material is not None:
                    self._apply(
                        f"Set material of {what}",
                        None,
                        lambda m: edits.use_material(m, ids, material),
                    )
                    return
                label = DENSITY  # an empty library: a typed density
            current = first.mass.density if isinstance(first.mass, Density) else None
            source: MassSource | None = {
                DENSITY: Density(density=current or self.default_density),
                "Measured mass": MeasuredMass(mass=0.001),
                EACH: MeasuredMass(mass=0.001),
                "Massless": Massless(),
            }.get(label)
            set_mass(source, "mass_source")

        combo.currentTextChanged.connect(source_changed)
        if together and group is not None:
            self._together_rows(mass, parts, group)
            return
        if isinstance(first.mass, Density) and first.mass.material is not None:
            self._material_row(mass, parts, ids, what)
            mass.addRow(
                "Density:",
                _wrapped(f"{first.mass.density:g} kg/m³, from the material (Edit > Materials)"),
            )
        elif isinstance(first.mass, Density):
            spin = _spin(first.mass.density, 0.0, 1e6, 2, 10.0)
            self.fields["density"] = spin
            spin.valueChanged.connect(lambda v: set_mass(Density(density=v), "density"))
            mass.addRow("Density (kg/m³):", spin)
        elif isinstance(first.mass, MeasuredMass):
            spin = _spin(first.mass.mass * G, 0.0, 1e9, 3, 0.1)
            self.fields["measured_mass"] = spin
            spin.valueChanged.connect(lambda v: set_mass(MeasuredMass(mass=v / G), "measured"))
            mass.addRow("Measured mass per part (g):" if many else "Measured mass (g):", spin)
        self._cad_hint(mass, parts, ids, what)
        self._derived_mass_row(mass, parts)

    def _default_material(self, parts: list[Part]) -> UUID | None:
        """The material to start from when the source becomes Material: the library
        material named like the parts' CAD material, else the first in the library."""
        materials = self.document.model.materials
        cad = self._shared_cad_material(parts)
        if cad is not None:
            match = _library_match(materials, cad.name)
            if match is not None:
                return match.id
        return materials[0].id if materials else None

    def _shared_cad_material(self, parts: list[Part]) -> CadMaterial | None:
        """The CAD material all these parts share, if they share one."""
        found = {self.document.cad_material(p.id) for p in parts}
        return found.pop() if len(found) == 1 else None

    def _cad_hint(self, form: QFormLayout, parts: list[Part], ids: list[UUID], what: str) -> None:
        """What the STEP file says the parts are made of (M2 task 21), and buttons to use it.

        No library material of that name: "Use it" adds one from the file and links to it.
        One with the same density: "Use it" links to it. One with a different density (the
        brass insert says 8490, the Brass preset is 8500; user report): the hint says so and
        offers both, linking to the library material or typing the file's density, so
        neither value is lost and the library is never changed behind the user's back.
        Buttons that would change nothing are left out.
        """
        cad = self._shared_cad_material(parts)
        if cad is None:
            return
        materials = self.document.model.materials
        match = _library_match(materials, cad.name)
        sources = {repr(p.mass) for p in parts}
        linked = match is not None and sources == {
            repr(Density(density=match.density, material=match.id))
        }
        text = f"The CAD file says {cad_material_text(cad)}."
        density = cad.density
        differs = match is not None and density is not None and match.density != density
        if differs and match is not None:
            text += f" The library's {match.name} is {match.density:g} kg/m³."
        hint = _wrapped(text)
        hint.setToolTip("As the STEP file gives it: CAD defaults, not checked values")
        # The hint on a row of its own: a wrapped label beside a button in one row was cut
        # short, since the panel sizes the form by height-for-width (user report).
        form.addRow(hint)
        if density is None:
            return
        buttons: list[QPushButton] = []
        if not linked:
            if match is None:
                label, tip = (
                    "Use it",
                    f"Add {cad.name} ({density:g} kg/m³) to the library and set it as the material",
                )
            elif differs:
                label = f"Use library {match.name} ({match.density:g})"
                tip = f"Set the material to {match.name} from the library, followed when it changes"
            else:
                label, tip = "Use it", f"Set the material to {match.name} from the library"
            link = QPushButton(label)
            link.setToolTip(tip)
            self.fields["cad.use"] = link

            def use() -> None:
                def edit(m: RobotModel) -> None:
                    found = _library_match(m.materials, cad.name)
                    material = found or edits.add_material(
                        m, cad.name, density, "From the CAD file"
                    )
                    edits.use_material(m, ids, material.id)

                self._apply(f"Use CAD material for {what}", None, edit)

            link.clicked.connect(lambda _c=False: use())
            buttons.append(link)
        if differs and sources != {repr(Density(density=density))}:
            typed = QPushButton(f"Use {density:g} kg/m³")
            typed.setToolTip(
                "Type the CAD file's density for these parts (not linked to the library)"
            )
            self.fields["cad.use_density"] = typed

            def use_density() -> None:
                def edit(m: RobotModel) -> None:
                    edits.leave_mass_groups(m, ids)
                    for part_id in ids:
                        edits.set_fields(m, part_id, mass=Density(density=density))

                self._apply(f"Use CAD density for {what}", None, edit)

            typed.clicked.connect(lambda _c=False: use_density())
            buttons.append(typed)
        for button in buttons:  # one per row: two long buttons would not fit a narrow dock
            row = QHBoxLayout()
            row.addWidget(button)
            row.addStretch(1)
            form.addRow(row)

    def _material_row(
        self, form: QFormLayout, parts: list[Part], ids: list[UUID], what: str
    ) -> None:
        """With the Material source: which library material, followed when its density
        changes (Edit > Materials; M2 task 20)."""
        model = self.document.model
        linked = {p.mass.material for p in parts if isinstance(p.mass, Density)}
        combo = QComboBox()
        # Item data are id strings: Qt cannot match UUID objects in findData.
        for material in model.materials:
            combo.addItem(f"{material.name} ({material.density:g} kg/m³)", str(material.id))
            if material.note:
                combo.setItemData(combo.count() - 1, material.note, Qt.ItemDataRole.ToolTipRole)
        if len(linked) > 1:
            combo.insertItem(0, "(mixed)", "mixed")
            combo.setCurrentIndex(0)
        else:
            (current,) = linked or {None}
            index = combo.findData(str(current) if current else "")
            if index < 0:  # linked to a material that is gone: say so
                combo.insertItem(0, "(not in the library)", "missing")
                index = 0
            combo.setCurrentIndex(index)
        combo.setToolTip("A library material: these parts follow its density (Edit > Materials)")
        self.fields["material"] = combo

        def chosen(_index: int) -> None:
            data = combo.currentData()
            if data in ("mixed", "missing"):
                return
            material_id = UUID(str(data))
            self._apply(
                f"Set material of {what}",
                None,
                lambda m: edits.use_material(m, ids, material_id),
            )

        combo.currentIndexChanged.connect(chosen)
        form.addRow("Material:", combo)

    # -- measured groups -----------------------------------------------------------------

    def _own_total(self, parts: list[Part]) -> float | None:
        return own_total(self.document, parts)

    def _shares(self, group: MeasuredGroup) -> tuple[dict[UUID, float], dict[UUID, float]] | str:
        return group_shares(self.document, group)

    def _together_rows(self, form: QFormLayout, parts: list[Part], group: MeasuredGroup) -> None:
        selected = [p.id for p in parts]
        spin = _spin(group.mass * G, 0.0, 1e9, 3, 0.1)
        self.fields["group_mass"] = spin

        def set_total(grams: float) -> None:
            if grams <= 0.0:
                return
            self._apply(
                f"Set measured mass of {group.name}",
                f"{group.id}:mass",
                lambda m: edits.set_mass_group(m, selected, grams / G, group.share),
            )

        spin.valueChanged.connect(set_total)
        form.addRow("Together they weigh (g):", spin)
        share = QComboBox()
        for value, label in SHARE_LABELS.items():
            share.addItem(label, value)
        share.setCurrentText(SHARE_LABELS[group.share])
        self.fields["mass_share"] = share

        def set_share(index: int) -> None:
            value = MassShare(share.itemData(index))
            self._apply(
                f"Share the mass of {group.name}",
                None,
                lambda m: edits.set_mass_group(m, selected, group.mass, value),
            )

        share.currentIndexChanged.connect(set_share)
        form.addRow("Share it by:", share)
        explain = _wrapped(self._share_text(group))
        explain.setObjectName("group_explain")
        self.fields["group_explain"] = explain
        form.addRow(explain)

    def _share_text(self, group: MeasuredGroup) -> str:
        """A sentence or two saying how the group's mass is shared, with the numbers."""
        result = self._shares(group)
        if isinstance(result, str):
            return result
        densities, volumes = result
        grams = f"{group.mass * G:.3f} g"
        count = len(densities)
        overridden = len(group.parts) - count
        tail = (
            f" {overridden} part{'s' * (overridden != 1)} with an inertial override keep "
            "it and are not counted."
            if overridden
            else ""
        )
        if group.share == MassShare.SAME_DENSITY:
            density = next(iter(densities.values()))
            cm3 = sum(volumes.values()) * 1e6
            return (
                f"Every part gets {density:.1f} kg/m³ ({grams} ÷ {cm3:.3f} cm³, their total "
                f"volume), so each part's share follows its size.{tail}"
            )
        factor = next(
            densities[pid] / d
            for pid in densities
            if (p := self.document.part(pid)) is not None
            and (d := own_density(p, volumes[pid])) is not None
        )
        return (
            f"Each part keeps its own density, multiplied by {factor:.3f}, so the {count} "
            f"parts add up to {grams}. Select one part to see or change its own density."
            f"{tail}"
        )

    def _group_member_rows(self, form: QFormLayout, part: Part, group: MeasuredGroup) -> None:
        how = SHARE_LABELS[group.share].lower()
        form.addRow(
            _wrapped(
                f"Weighed together with {len(group.parts) - 1} other parts as "
                f"{group.name!r}: {group.mass * G:.3f} g in total, shared by {how}."
            )
        )
        result = self._shares(group)
        if isinstance(result, str):
            share_text = result
        elif part.id in result[0]:
            density = result[0][part.id]
            share_text = f"{density * result[1][part.id] * G:.3f} g at {density:.1f} kg/m³"
        else:
            share_text = "its inertial override (not shared)"
        label = QLabel(share_text)
        label.setWordWrap(True)
        self.fields["group_share"] = label
        form.addRow("Its share:", label)
        if group.share == MassShare.SAME_DENSITY:
            hint = "Its own source below is not used while it is in the group."
        else:
            hint = "Its own source below sets its share: its density, before scaling."
        form.addRow(_wrapped(hint))
        leave = QPushButton("Leave the group")
        leave.setObjectName("leave_group")
        self.fields["leave_group"] = leave
        leave.clicked.connect(
            lambda: self._apply(
                f"Take {part.name} out of {group.name}",
                None,
                lambda m: edits.leave_mass_groups(m, [part.id]),
            )
        )
        form.addRow(leave)

    def _derived_mass_row(self, form: QFormLayout, parts: list[Part]) -> None:
        """The other half of the mass source, read-only: the mass a density gives, or the
        density a measured mass implies, from the parts' geometric volume."""
        first = parts[0]
        if not isinstance(first.mass, Density | MeasuredMass):
            return
        if any(p.inertial_override is not None for p in parts):
            form.addRow(_wrapped("An inertial override sets the mass instead."))
            return
        volumes = [self.document.part_volume(p.id) for p in parts]
        if any(v is None for v in volumes):
            text = "unknown (geometry not loaded)"
        elif isinstance(first.mass, Density):
            total = sum(
                p.mass.density * v  # type: ignore[union-attr,operator]
                for p, v in zip(parts, volumes, strict=True)
                if isinstance(p.mass, Density)
            )
            text = f"{total * G:.3f}"
        else:
            densities = sorted(
                p.mass.mass / v  # type: ignore[union-attr,operator]
                for p, v in zip(parts, volumes, strict=True)
                if isinstance(p.mass, MeasuredMass)
            )
            low, high = densities[0], densities[-1]
            text = f"{low:.1f}" if high - low < 0.05 else f"{low:.1f} to {high:.1f}"
        many = len(parts) > 1
        if isinstance(first.mass, Density):
            label = f"Mass of the {len(parts)} parts (g):" if many else "Mass (g):"
            key = "computed_mass"
        else:
            label = "Density (kg/m³):"
            key = "computed_density"
        value = QLabel(text)
        value.setObjectName(key)
        value.setToolTip("Computed from the geometry's volume; not stored")
        form.addRow(label, value)
        self.fields[key] = value

    def _export_group(self, layout: QVBoxLayout, parts: list[Part], title: str) -> None:
        """Whether these parts' meshes go into the exported visual and collision geometry.

        Mixed values show a partial tick; clicking sets every part.
        """
        form = self._group(layout, title)
        ids = [p.id for p in parts]
        what = f"{len(parts)} parts" if len(parts) > 1 else parts[0].name
        for field, label in (("visual", "Visual mesh"), ("collision", "Collision mesh")):
            box = QCheckBox(label)
            values = {bool(getattr(p, field)) for p in parts}
            if len(values) > 1:
                box.setTristate(True)
                box.setCheckState(Qt.CheckState.PartiallyChecked)
            else:
                box.setChecked(values.pop())
            self.fields[f"export.{field}"] = box

            def clicked(_checked: bool, key: str = field, widget: QCheckBox = box) -> None:
                value = widget.checkState() != Qt.CheckState.Unchecked

                def edit(model: RobotModel) -> None:
                    for part_id in ids:
                        edits.set_fields(model, part_id, **{key: value})

                state = "on" if value else "off"
                self._apply(f"Turn {key} mesh {state} for {what}", f"{ids}:{key}", edit)

            box.clicked.connect(clicked)
            form.addRow(box)
        self._collision_rows(form, parts, ids, what)
        form.addRow(_wrapped("Mass is set separately: a part can add mass without a mesh."))

    def _switch_collision(
        self, text: str, merge_key: str | None, edit: Callable[[RobotModel], Any]
    ) -> None:
        """A new collision shape or threshold; then the results no part uses any more are
        deleted, so a switched part reads as not computed (only the chosen shape exports)."""
        if self._apply(text, merge_key, edit) and collision_view.clear_unused(
            self.document.project_dir, self.document.model.parts
        ):
            self.rebuild()

    def _collision_rows(
        self, form: QFormLayout, parts: list[Part], ids: list[UUID], what: str
    ) -> None:
        """The collision shape (M3 task 4): mesh, hull or coacd pieces, its threshold, the
        computed state, and Compute. Mixed values show "(mixed)"; a choice sets every part."""
        shapes = {p.collision_shape for p in parts}
        combo = QComboBox()
        if len(shapes) > 1:
            combo.addItem("(mixed)", None)
        for shape, label in collision_view.SHAPE_LABELS.items():
            combo.addItem(label, shape.value)
            combo.setItemData(
                combo.count() - 1, collision_view.SHAPE_TIPS[shape], Qt.ItemDataRole.ToolTipRole
            )
        if len(shapes) == 1:
            combo.setCurrentIndex(combo.findData(next(iter(shapes)).value))
        combo.setEnabled(any(p.collision for p in parts))
        self.fields["collision.shape"] = combo

        def shape_chosen(_index: int) -> None:
            value = combo.currentData()
            if value is None:
                return
            shape = CollisionShape(value)
            label = collision_view.SHAPE_LABELS[shape]
            self._switch_collision(
                f"Collide {what} as {label.lower()}", None, collision_view.set_shape(ids, shape)
            )

        combo.currentIndexChanged.connect(shape_chosen)
        form.addRow("Collision shape:", combo)
        pieces = [p for p in parts if p.collision_shape is CollisionShape.PIECES]
        threshold = _spin(
            pieces[0].collision_threshold if pieces else DEFAULT_COLLISION_THRESHOLD,
            MIN_COLLISION_THRESHOLD,
            MAX_COLLISION_THRESHOLD,
            3,
            0.01,
        )
        threshold.setToolTip(collision_view.THRESHOLD_TIP)
        threshold.setEnabled(bool(pieces) and combo.isEnabled())
        self.fields["collision.threshold"] = threshold
        piece_ids = [p.id for p in pieces]
        threshold.valueChanged.connect(
            lambda v: self._switch_collision(
                f"Set the collision threshold of {what}",
                f"{piece_ids}:collision_threshold",
                collision_view.set_threshold(piece_ids, v),
            )
        )
        form.addRow("Concavity threshold:", threshold)
        project = self.document.project_dir
        state = _wrapped(collision_view.summary(project, parts))
        state.setObjectName("collision_state")
        self.fields["collision.state"] = state
        form.addRow(state)
        wanted = collision_view.to_compute(project, parts)
        compute = QPushButton("Compute")
        compute.setObjectName("collision_compute")
        compute.setEnabled(bool(wanted) and project is not None)
        compute.setToolTip(
            "Compute the convex hull or pieces now, in the background"
            if project is not None
            else "Save the project first: computed shapes are kept in its cache"
        )
        self.fields["collision.compute"] = compute
        compute.clicked.connect(lambda: self.compute_collisions.emit(list(wanted)))
        form.addRow(compute)

    # -- links ---------------------------------------------------------------------------

    def _link_group_form(self, layout: QVBoxLayout, group: LinkGroup) -> None:
        """A link group (M2 task 26): its name and links, then the shared mass and export
        editors for every part of its links, so a whole leg is edited at once."""
        doc = self.document
        form = self._group(layout, "Link group")
        self._name_row(form, group.id, group.name)
        names = [doc.display_name(i) for i in group.links]
        form.addRow("Links:", _wrapped(", ".join(names) or "none"))
        form.addRow(
            _wrapped(
                "A folder in the project tree. It does not change the exports; select it to "
                "duplicate, hide or isolate its links together."
            )
        )
        parts = [p for p in doc.model.parts if p.link in set(group.links)]
        if parts:
            self._mass_group(layout, parts, f"Mass of its {len(parts)} parts", None)
            self._export_group(layout, parts, f"Export of its {len(parts)} parts")

    def _link_form(self, layout: QVBoxLayout, link: Link) -> None:
        form = self._group(layout, "Link")
        self._name_row(form, link.id, link.name)
        parts = self.document.parts_of_link(link.id)
        form.addRow("Parts:", QLabel(str(len(parts))))
        parent_joint = next((j for j in self.document.model.joints if j.child == link.id), None)
        if parent_joint is None:
            self._pose_group(
                layout,
                "Placement",
                "placement",
                link.placement,
                (link.id, "placement", link.name),
                frame="the world",
                reset="Reset",
                note="Moves the link, its parts and everything jointed below it.",
            )
        else:
            note = self._group(layout, "Placement")
            note.addRow(
                _wrapped(
                    f"Placed by joint {parent_joint.name}. Select the joint to change where "
                    "this link sits; deleting the joint returns it to its own placement."
                )
            )
        if parts:
            self._orient_group(layout, link)
        if parts:
            note = (
                "The override below is set, so these part masses are not used for this link."
                if link.inertial_override is not None
                else None
            )
            self._mass_group(layout, parts, f"Mass of its {len(parts)} parts", note)
            self._export_group(layout, parts, f"Export of its {len(parts)} parts")
        self._override_group(layout, link.id, link.inertial_override, "link frame")

    def _orient_group(self, layout: QVBoxLayout, link: Link) -> None:
        """How the link's geometry sits inside the link, relative to its import (CAD).

        The fields show and set that rotation and shift; the buttons turn it by 90 degrees,
        centre it, or reset it to CAD. The link frame (axes, placement, joints) never moves.
        """
        doc = self.document
        offset = doc.link_geometry_offset(link.id)
        cad = doc.cad_placements(link.id)

        def move_by(delta: NDArray[np.float64], what: str, merge: str | None = None) -> None:
            if np.allclose(delta, np.eye(4), atol=1e-12):
                return  # nothing to do: no undo step either
            self._apply(
                f"{what} {link.name} geometry",
                merge,
                lambda m: edits.reorient_link_geometry(m, link.id, delta),
            )

        def centre() -> None:
            bounds = doc.link_geometry_bounds(link.id)
            if bounds is None:
                return
            t = np.eye(4)
            t[:3, 3] = -(bounds[0] + bounds[1]) / 2
            move_by(t, "Centre")

        def reset() -> None:
            current = {p.id: matrix_from_pose(p.placement) for p in doc.parts_of_link(link.id)}
            if all(np.allclose(current[k], cad[k], atol=1e-12) for k in cad):
                return
            self._apply(
                f"Reset {link.name} geometry to CAD",
                None,
                lambda m: edits.set_part_placements(m, cad),
            )

        title = "Orient geometry"
        note = (
            "Turns or shifts all of this link's parts inside the link, relative to where they "
            "were imported (CAD). Turns are about the link origin. The link's axes, placement "
            "and joints stay where they are."
        )
        extra: list[tuple[str, str, Callable[[], object], bool]] = [
            ("Centre on link origin", "orient.centre", centre, True),
            ("Reset to CAD", "orient.reset", reset, bool(cad)),
        ]
        if offset is None:
            note += (
                " The parts were moved separately, so there is no single value to show; "
                "Reset to CAD puts every part back."
                if cad
                else " The geometry is not loaded."
            )
            current = np.eye(4)
        else:
            current = offset
        self._frame_editor(
            layout,
            title,
            "orient",
            current,
            lambda target, what, group: move_by(
                target @ np.linalg.inv(current),
                what,
                f"{link.id}:orient:{group}" if group else None,
            ),
            frame="the link (from CAD)",
            note=note,
            show_fields=offset is not None,  # no single value: the buttons still work
            turn_about_origin=True,
            extra=extra,
        )

    def _frame_editor(
        self,
        layout: QVBoxLayout,
        title: str,
        key: str,
        current: NDArray[np.float64],
        on_set: Callable[[NDArray[np.float64], str, str | None], object],
        *,
        frame: str,
        note: str | None = None,
        editable: bool = True,
        show_fields: bool = True,
        turn_about_origin: bool = False,
        reset: tuple[str, NDArray[np.float64] | None, str] | None = None,
        extra: Sequence[tuple[str, str, Callable[[], object], bool]] = (),
    ) -> None:
        """The one editor for every frame or offset in the panel (M2 task 17).

        A group titled ``title`` with an optional note, then Position (mm) and Rotation
        (roll, pitch, yaw about x, y, z in deg) of ``current`` relative to ``frame``, then
        X/Y/Z +90 and -90 degree turn buttons, then any reset and ``extra`` buttons. Read-only
        frames show the same fields, disabled, and no buttons; ``show_fields`` false leaves
        out the fields but keeps the buttons (when there is no single value to show).

        ``on_set(target, what, merge_key_suffix)`` gets the new 4x4: typing gives the whole
        transform from the fields ("Move" or "Rotate", with the field group as suffix, so
        stepping a field is one undo step); a turn gives ``turn @ current`` with the
        position kept ("Rotate", in place about the frame's own origin) or, with
        ``turn_about_origin``, the position turned too (about the origin of ``frame``).
        ``reset`` is (button text, target or ``None`` to disable, tooltip); it is disabled
        when already there. Setting the value it already has is the caller's no-op.
        """
        box = QGroupBox(title)
        outer = QVBoxLayout(box)
        layout.addWidget(box)
        if note:
            outer.addWidget(_wrapped(note))
        form = QFormLayout()
        # Labels above the three fields, so x, y and z each get a third of the dock's width.
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        outer.addLayout(form)
        values = {
            "xyz": [float(v) * MM for v in current[:3, 3]],
            "rpy": [math.degrees(v) for v in rpy_from_rotation(current[:3, :3])],
        }
        spins: dict[str, list[QDoubleSpinBox]] = {"xyz": [], "rpy": []}
        rows = (
            ("xyz", f"Position in {frame} (mm)", "Along x, y, z"),
            ("rpy", f"Rotation in {frame} (deg)", "Roll, pitch, yaw about x, y, z"),
        )
        for group, label, tip in rows if show_fields else ():
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            for axis, value in zip("xyz", values[group], strict=True):
                spin = _spin(value, -1e6, 1e6, 3)
                # Three across a narrow dock: no arrow buttons (typing and the wheel work).
                spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
                spin.setMinimumWidth(48)
                spin.setToolTip(tip)
                spin.setEnabled(editable)
                if editable:
                    self.fields[f"{key}.{group}.{axis}"] = spin
                spins[group].append(spin)
                line.addWidget(spin)
            form.addRow(label, row)
        if not editable:
            return

        def typed(group: str) -> None:
            target = np.eye(4)
            target[:3, :3] = rotation_from_rpy(*(math.radians(x.value()) for x in spins["rpy"]))
            target[:3, 3] = [x.value() / MM for x in spins["xyz"]]
            on_set(target, "Move" if group == "xyz" else "Rotate", group)

        for group in ("xyz", "rpy"):
            for spin in spins[group]:
                spin.valueChanged.connect(lambda _v, g=group: typed(g))

        def turned(rotation: NDArray[np.float64]) -> None:
            target = rotation @ current
            if not turn_about_origin:
                target[:3, 3] = current[:3, 3]
            on_set(target, "Rotate", None)

        grid = QGridLayout()
        for row_index, degrees in enumerate((90, -90)):
            for column, axis in enumerate("xyz"):
                button = QPushButton(f"{axis.upper()} {degrees:+d}\u00b0")
                about = f"the origin of {frame}" if turn_about_origin else "its own origin"
                button.setToolTip(
                    f"Turn {degrees:+d} degrees about the {axis} axis of {frame}, about {about}"
                )
                self.fields[f"{key}.{axis}{degrees:+d}"] = button
                rpy = [0.0, 0.0, 0.0]
                rpy["xyz".index(axis)] = math.radians(degrees)
                turn = np.eye(4)
                turn[:3, :3] = rotation_from_rpy(*rpy)
                button.clicked.connect(lambda _c=False, m=turn: turned(m))
                grid.addWidget(button, row_index, column)
        outer.addLayout(grid)

        buttons = list(extra)
        if reset is not None:
            text, target, tip = reset
            at = target is not None and np.allclose(current, target, atol=1e-12)

            def do_reset(target: NDArray[np.float64] | None = target) -> None:
                if target is not None:
                    on_set(target, "Reset", None)

            buttons.append((text, f"{key}.reset", do_reset, target is not None and not at))
            reset_tip = tip
        else:
            reset_tip = ""
        if buttons:
            line = QHBoxLayout()
            for text, field_key, slot, enabled in buttons:
                button = QPushButton(text)
                button.setEnabled(enabled)
                if field_key == f"{key}.reset":
                    button.setToolTip(reset_tip)
                button.setObjectName(field_key.replace(".", "_"))
                self.fields[field_key] = button
                button.clicked.connect(lambda _c=False, f=slot: f())
                line.addWidget(button)
            outer.addLayout(line)

    # -- inertia override ----------------------------------------------------------------

    def _override_group(
        self, layout: QVBoxLayout, item_id: UUID, current: InertialOverride | None, frame: str
    ) -> None:
        box = QGroupBox("Override mass properties")
        box.setCheckable(True)
        box.setChecked(current is not None)
        self.fields["override"] = box
        form = QFormLayout(box)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        layout.addWidget(box)

        def set_override(value: InertialOverride | None, field: str) -> None:
            self._apply(
                "Edit inertia override",
                f"{item_id}:override:{field}",
                lambda m: edits.set_fields(m, item_id, inertial_override=value),
            )

        def toggled(on: bool) -> None:
            if on and current is None:
                start = InertialOverride(
                    mass=0.001,
                    com=(0.0, 0.0, 0.0),
                    inertia=InertiaTensor(ixx=1e-9, iyy=1e-9, izz=1e-9),
                )
                set_override(start, "toggle")
            elif not on and current is not None:
                set_override(None, "toggle")

        box.toggled.connect(toggled)
        if current is None:
            form.addRow(_wrapped("Uses the computed mass, CoM and inertia of the geometry."))
            return
        form.addRow(_wrapped(f"CoM and tensor in the {frame}, about the CoM."))
        mass = _spin(current.mass * G, 0.0, 1e9, 4, 0.1)
        self.fields["override.mass"] = mass
        mass.valueChanged.connect(
            lambda v: set_override(current.model_copy(update={"mass": v / G}), "mass")
        )
        form.addRow("Mass (g):", mass)
        com = tuple(v * MM for v in current.com)
        self._vector_row(
            form,
            "CoM (mm):",
            "override.com",
            (com[0], com[1], com[2]),
            lambda v: set_override(
                current.model_copy(update={"com": tuple(c / MM for c in v)}), "com"
            ),
        )
        tensor = current.inertia
        names = ("ixx", "iyy", "izz", "ixy", "ixz", "iyz")
        for name in names:
            spin = _spin(getattr(tensor, name) * G_MM2, -1e12, 1e12, 4, 1.0)
            self.fields[f"override.{name}"] = spin

            def changed(value: float, key: str = name) -> None:
                values = {n: getattr(tensor, n) for n in names}
                values[key] = value / G_MM2
                set_override(current.model_copy(update={"inertia": InertiaTensor(**values)}), key)

            spin.valueChanged.connect(changed)
            form.addRow(f"{name.upper()} (g·mm²):", spin)
        source = QLineEdit(current.source or "")
        self.fields["override.source"] = source

        def source_done() -> None:
            text = source.text().strip() or None
            if text != current.source:
                set_override(current.model_copy(update={"source": text}), "source")

        source.editingFinished.connect(source_done)
        form.addRow("Source note:", source)

    # -- joints --------------------------------------------------------------------------

    def _joint_form(self, layout: QVBoxLayout, joint: Joint) -> None:
        doc = self.document
        form = self._group(layout, "Joint")
        self._name_row(form, joint.id, joint.name)
        form.addRow(
            "Links:", QLabel(f"{doc.display_name(joint.parent)} → {doc.display_name(joint.child)}")
        )
        type_box = QComboBox()
        for joint_type in JointType:
            type_box.addItem(joint_type.value, joint_type)
        type_box.setCurrentIndex(type_box.findData(joint.type))
        self.fields["type"] = type_box

        def type_changed(_index: int) -> None:
            new = JointType(type_box.currentData())
            limits = limits_for_type(new, joint.limits, self.joint_defaults)
            self._apply(
                f"Set {joint.name} type",
                f"{joint.id}:type",
                lambda m: edits.set_fields(m, joint.id, type=new, limits=limits),
            )

        type_box.currentIndexChanged.connect(type_changed)
        form.addRow("Type:", type_box)
        if joint.type != JointType.FIXED:
            self._axis_rows(form, joint)
        self._parent_origin_row(form, joint)
        parent_origin = self._origin_name(joint.parent_origin)
        child_origin = self._origin_name(joint.child_origin)
        self._pose_group(
            layout,
            "Origin (joint frame on the parent)",
            "origin",
            joint.origin,
            (joint.id, "origin", joint.name),
            frame="the parent link",
            editable=parent_origin is None,
            note=(
                f"Follows joint origin {parent_origin}: edit that joint origin to move it."
                if parent_origin
                else None
            ),
        )
        self._pose_group(
            layout,
            "Child anchor (joint frame on the child)",
            "anchor",
            joint.child_anchor,
            (joint.id, "child_anchor", f"{joint.name} anchor"),
            frame="the child link",
            editable=child_origin is None,
            note=(
                f"Follows joint origin {child_origin}: edit that joint origin to move the child."
                if child_origin
                else "Where the joint sits on the child. Changing it moves the child."
            ),
        )

        if joint.type in (JointType.REVOLUTE, JointType.PRISMATIC) and joint.limits:
            self._limits_group(layout, joint, joint.limits)
        if joint.type != JointType.FIXED:
            self._dynamics_group(layout, joint)

    def _parent_origin_row(self, form: QFormLayout, joint: Joint) -> None:
        """Parent origin: which of the parent link's joint origins the joint sits on (it then
        follows it), or none (its numeric origin). Moving a duplicated leg to another mount
        on the body is one choice here (M2 task 22)."""
        parent = next((lk for lk in self.document.model.links if lk.id == joint.parent), None)
        if parent is None:
            return
        combo = QComboBox()
        combo.addItem(NO_PARENT_ORIGIN, "")
        for origin in parent.joint_origins:
            combo.addItem(origin.name, str(origin.id))  # str: Qt cannot findData a UUID
        index = combo.findData(str(joint.parent_origin)) if joint.parent_origin else 0
        if index < 0:  # a reference to an origin that is gone or elsewhere
            combo.insertItem(0, "(not on the parent link)", "missing")
            index = 0
        combo.setCurrentIndex(index)
        combo.setEnabled(bool(parent.joint_origins) or joint.parent_origin is not None)
        combo.setToolTip(
            f"Which of {parent.name}'s joint origins the joint sits on; it follows that origin"
        )
        self.fields["parent_origin"] = combo

        def chosen(_index: int) -> None:
            data = combo.currentData()
            if data == "missing":
                return
            origin_id = UUID(str(data)) if data else None
            self._apply(
                f"Move {joint.name}",
                None,
                lambda m: edits.set_joint_parent_origin(m, joint.id, origin_id),
            )

        combo.currentIndexChanged.connect(chosen)
        form.addRow("Parent origin:", combo)

    def _origin_name(self, origin_id: UUID | None) -> str | None:
        found = find_joint_origin(self.document.model, origin_id) if origin_id else None
        return found[1].name if found is not None else None

    # -- loop constraints (M3 task 8) ------------------------------------------------------

    def _loop_form(self, layout: QVBoxLayout, loop: LoopConstraint) -> None:
        """Name, kind (connect or weld), its two links, and how far apart its frames are with
        the joints at zero (they should meet; validation warns otherwise)."""
        doc = self.document
        form = self._group(layout, "Loop constraint")
        self._name_row(form, loop.id, loop.name)
        kind = QComboBox()
        for value, label in LOOP_KIND_LABELS.items():
            kind.addItem(label, value.value)
        kind.setCurrentIndex(kind.findData(loop.type.value))
        kind.setToolTip(
            "Connect joins the two frames' points (a ball joint); weld joins the whole frames"
        )
        self.fields["loop.type"] = kind
        kind.currentIndexChanged.connect(
            lambda _i: self._set(
                loop.id,
                "type",
                LoopConstraintType(kind.currentData()),
                f"Set {loop.name} to {kind.currentText().lower()}",
            )
        )
        form.addRow("Kind:", kind)
        form.addRow(
            "Links:",
            _wrapped(f"{doc.display_name(loop.link_a)} and {doc.display_name(loop.link_b)}"),
        )
        world = link_world_transforms(doc.model)
        if loop.link_a in world and loop.link_b in world:
            a = world[loop.link_a] @ matrix_from_pose(loop.frame_a)
            b = world[loop.link_b] @ matrix_from_pose(loop.frame_b)
            gap = float(np.linalg.norm(a[:3, 3] - b[:3, 3])) * 1000
            gap_label = _wrapped(f"{gap:.3f} mm with the joints at zero")
            gap_label.setObjectName("loop_gap")
            self.fields["loop.gap"] = gap_label
            form.addRow("Gap:", gap_label)
        form.addRow(
            _wrapped(
                "Exported to MJCF (an equality), SDF and USD (extra joints). URDF cannot hold "
                "a loop: its export warns and leaves it out. The joint sliders do not solve it."
            )
        )

    # -- joint origins (task 10) ----------------------------------------------------------

    def _joint_origin_form(self, layout: QVBoxLayout, link: Link, origin: JointOrigin) -> None:
        """Name, offset along and turn about the snapped frame, flip, and Reset to snap.

        Joints made from this origin follow these edits.
        """
        form = self._group(layout, "Joint origin")
        edit = QLineEdit(origin.name)
        self.fields["name"] = edit
        oid = origin.id

        def change(text: str, key: str | None, **changes: Any) -> None:
            self._apply(text, key, lambda m: edits.edit_joint_origin(m, oid, **changes))

        def commit_name() -> None:
            new = edit.text().strip()
            if new != origin.name:
                change(f"Rename {origin.name}", None, name=new)

        edit.editingFinished.connect(commit_name)
        form.addRow("Name:", edit)
        form.addRow("Link:", _wrapped(link.name))
        if origin.snap_hint is not None:
            form.addRow("Snapped to:", _wrapped(origin.snap_hint.feature))
        users = [
            j.name for j in self.document.model.joints if oid in (j.parent_origin, j.child_origin)
        ]
        form.addRow("Used by:", _wrapped(", ".join(users) if users else "no joint"))

        current = matrix_from_pose(origin.adjust)

        def set_adjust(target: NDArray[np.float64], what: str, group: str | None) -> None:
            if np.allclose(target, current, atol=1e-12):
                return  # nothing to do: no undo step either
            key = f"{oid}:adjust:{group}" if group else None
            change(f"{what} {origin.name}", key, adjust=pose_from_matrix(target))

        self._frame_editor(
            layout,
            "Orient",
            "adjust",
            current,
            set_adjust,
            frame="the snapped frame",
            note="Turns or shifts the joint origin relative to where it snapped. Joints made "
            "from it follow.",
            reset=("Reset to Snap", np.eye(4), "Put the joint origin back where it snapped"),
        )
        self._pose_group(
            layout,
            "Frame",
            "frame",
            pose_from_matrix(joint_origin_frame(origin)),
            None,
            frame="the link",
            editable=False,
        )

    def _axis_rows(self, form: QFormLayout, joint: Joint) -> None:
        """Axis choice (mate axis, joint x, joint y or custom) and reverse, as in the dialog."""
        choice, reverse = axis_choice(joint.axis)
        if joint.id in self._custom_axis:
            choice, reverse = "custom", False
        box = QComboBox()
        for label, key in AXIS_LABELS:
            box.addItem(label, key)
        box.setCurrentIndex(box.findData(choice))
        self.fields["axis_choice"] = box
        form.addRow("Axis:", box)
        reverse_box = QCheckBox("Reverse")
        reverse_box.setChecked(reverse)
        reverse_box.setEnabled(choice != "custom")
        self.fields["axis_reverse"] = reverse_box
        form.addRow("", reverse_box)

        def set_axis(new_choice: str, new_reverse: bool) -> None:
            if new_choice == "custom":
                self._custom_axis.add(joint.id)
                if joint.axis == joint_axis("custom", joint.axis):
                    self.rebuild()  # same direction: just show the custom fields
                    return
            else:
                self._custom_axis.discard(joint.id)
            axis = joint_axis(new_choice, joint.axis, new_reverse)
            self._set(joint.id, "axis", axis, f"Set {joint.name} axis")

        box.currentIndexChanged.connect(
            lambda _i: set_axis(str(box.currentData()), reverse_box.isChecked())
        )
        reverse_box.clicked.connect(lambda on: set_axis(str(box.currentData()), on))
        if choice == "custom":
            self._vector_row(
                form,
                "Custom axis:",
                "axis",
                joint.axis,
                lambda v: self._set(joint.id, "axis", v, f"Set {joint.name} axis"),
            )

    def _pose_group(
        self,
        layout: QVBoxLayout,
        title: str,
        key: str,
        pose: Pose,
        target_field: tuple[UUID, str, str] | None,
        *,
        frame: str,
        editable: bool = True,
        note: str | None = None,
        reset: str | None = None,
    ) -> None:
        """A pose field of a model item (``(id, field, name)``; ``None`` for read-only)
        edited with ``_frame_editor``; ``reset`` names a Reset button to the identity.

        Typing in one field group merges into one undo step; a turn or reset is its own."""
        current = matrix_from_pose(pose)

        def set_pose(target: NDArray[np.float64], what: str, group: str | None) -> None:
            if target_field is None or np.allclose(target, current, atol=1e-12):
                return
            item_id, field, name = target_field
            value = pose_from_matrix(target)
            self._apply(
                f"{what} {name}",
                f"{item_id}:{field}:{group}" if group else None,
                lambda m: edits.set_fields(m, item_id, **{field: value}),
            )

        self._frame_editor(
            layout,
            title,
            key,
            current,
            set_pose,
            frame=frame,
            note=note,
            editable=editable,
            reset=(reset, np.eye(4), f"Put it at the origin of {frame}, unturned")
            if reset
            else None,
        )

    def _limits_group(self, layout: QVBoxLayout, joint: Joint, limits: JointLimits) -> None:
        form = self._group(layout, "Limits")
        revolute = joint.type == JointType.REVOLUTE
        scale = (180.0 / math.pi) if revolute else MM
        unit = "deg" if revolute else "mm"

        def set_limits(field: str, value: float) -> None:
            new = limits.model_copy(update={field: value})
            self._set(joint.id, "limits", new, f"Set {joint.name} limits")

        for field, label in (("lower", f"Lower ({unit}):"), ("upper", f"Upper ({unit}):")):
            spin = _spin(getattr(limits, field) * scale, decimals=3)
            self.fields[f"limits.{field}"] = spin
            spin.valueChanged.connect(lambda v, f=field: set_limits(f, v / scale))
            form.addRow(label, spin)
        effort_unit = "N·m" if revolute else "N"
        velocity_unit = "rad/s" if revolute else "m/s"
        for field, label in (
            ("effort", f"Effort ({effort_unit}):"),
            ("velocity", f"Velocity ({velocity_unit}):"),
        ):
            spin = _spin(getattr(limits, field) or 0.0, 0.0, 1e9, 4, 0.1)
            self.fields[f"limits.{field}"] = spin
            spin.valueChanged.connect(lambda v, f=field: set_limits(f, v))
            form.addRow(label, spin)

    def _dynamics_group(self, layout: QVBoxLayout, joint: Joint) -> None:
        form = self._group(layout, "Dynamics")
        dynamics = joint.dynamics or JointDynamics()

        def set_dynamics(field: str, value: float) -> None:
            new = dynamics.model_copy(update={field: value})
            self._set(joint.id, "dynamics", new, f"Set {joint.name} dynamics")

        for field in ("damping", "friction"):
            spin = _spin(getattr(dynamics, field), 0.0, 1e9, 4, 0.01)
            self.fields[f"dynamics.{field}"] = spin
            spin.valueChanged.connect(lambda v, f=field: set_dynamics(f, v))
            form.addRow(f"{field.capitalize()}:", spin)


def _library_match(materials: list[Material], name: str) -> Material | None:
    """The library material with this name, ignoring case."""
    key = name.casefold()
    return next((m for m in materials if m.name.casefold() == key), None)
