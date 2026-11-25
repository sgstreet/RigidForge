"""The Physics dock (M2 task 11): mass, centre of mass and inertia, live.

The inertia is about the CoM, one component per row, with the principal moments.

Shows the model's total mass, then for the selection: a link (or the link of a selected
part, or the child link of a selected joint) in the link frame, and a selected part in its
own file frame, with where its numbers come from. Units: g, mm, g·mm². The inertia is
about the centre of mass. Mass problems are listed under the item they belong to.
"""

from uuid import UUID

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFormLayout, QGroupBox, QLabel, QScrollArea, QVBoxLayout, QWidget

from rigidforge.core.validation import Severity
from rigidforge.physics.inertia import MassProperties
from rigidforge.physics.live import ModelMass
from rigidforge.physics.mass import MassProvenance, MassSourceKind
from rigidforge.ui.document import ItemKind, ProjectDocument
from rigidforge.ui.selection import SelectionModel

G_MM2 = 1e9
"""kg·m² to g·mm²."""


def _num(value: float, decimals: int = 3) -> str:
    return f"{round(value, decimals) + 0.0:.{decimals}f}"


def _vector_mm(v: np.ndarray) -> str:
    return ", ".join(_num(float(x) * 1000.0) for x in v)


def _source_text(prov: MassProvenance) -> str:
    match prov.source:
        case MassSourceKind.OVERRIDE:
            return f"inertial override{f' ({prov.note})' if prov.note else ''}"
        case MassSourceKind.MEASURED_MASS:
            return f"measured mass (effective density {_num(prov.density or 0.0, 1)} kg/m³)"
        case MassSourceKind.DENSITY:
            return f"density {_num(prov.density or 0.0, 1)} kg/m³"
        case MassSourceKind.MEASURED_GROUP:
            return (
                f"its share of measured group {prov.note!r} "
                f"(density {_num(prov.density or 0.0, 1)} kg/m³)"
            )


class PhysicsPanel(QScrollArea):
    def __init__(
        self,
        document: ProjectDocument,
        selection: SelectionModel,
        empty_text: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("physics_panel")
        self.setWidgetResizable(True)
        self._document = document
        self._selection = selection
        self._empty_text = empty_text
        self.mass = ModelMass()
        self.fields: dict[str, QLabel] = {}
        """Value labels by key (``model.mass``, ``link.mass``, ``part.com`` ...), for tests."""
        self.refresh()

    def set_mass(self, mass: ModelMass) -> None:
        self.mass = mass
        self.refresh()

    def selected_link(self) -> UUID | None:
        """The link the selection is about: a link, a part's link or a joint's child."""
        doc = self._document
        for item_id in sorted(self._selection.ids, key=str):
            kind = doc.kind_of(item_id)
            if kind == ItemKind.LINK:
                return item_id
            if kind == ItemKind.PART:
                part = doc.part(item_id)
                if part is not None and part.link is not None:
                    return part.link
            if kind == ItemKind.JOINT:
                joint = doc.joint(item_id)
                if joint is not None:
                    return joint.child
        return None

    def refresh(self) -> None:
        self.fields = {}
        body = QWidget()
        layout = QVBoxLayout(body)
        model = self._document.model
        if not model.parts and not model.links:
            empty = QLabel(self._empty_text)
            empty.setObjectName("empty_state")
            empty.setWordWrap(True)
            layout.addWidget(empty)
        else:
            _, form = self._group(layout, "Model")
            self._row(form, "model.mass", "Total mass (g)", _num(self.mass.total_mass * 1000.0))
            self._row(form, "model.links", "Links with mass", str(len(self.mass.links)))
            self._link_group(layout)
            self._part_group(layout)
        layout.addStretch(1)
        self.setWidget(body)

    def _group(self, layout: QVBoxLayout, title: str) -> tuple[QGroupBox, QFormLayout]:
        group = QGroupBox(title)
        form = QFormLayout(group)
        layout.addWidget(group)
        return group, form

    def _row(self, form: QFormLayout, key: str, label: str, value: str) -> None:
        text = QLabel(value)
        text.setObjectName(key)
        text.setWordWrap("\n" not in value and len(value) > 30)
        text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        form.addRow(label, text)
        self.fields[key] = text

    def _props_rows(self, form: QFormLayout, prefix: str, props: MassProperties) -> None:
        self._row(form, f"{prefix}.mass", "Mass (g)", _num(props.mass * 1000.0))
        self._row(form, f"{prefix}.com", "CoM x, y, z (mm)", _vector_mm(props.com))
        t = props.inertia * G_MM2
        for key, label, value in (
            ("ixx", "Ixx", t[0, 0]),
            ("iyy", "Iyy", t[1, 1]),
            ("izz", "Izz", t[2, 2]),
            ("ixy", "Ixy", t[0, 1]),
            ("ixz", "Ixz", t[0, 2]),
            ("iyz", "Iyz", t[1, 2]),
        ):
            self._row(form, f"{prefix}.{key}", f"{label} (g·mm²)", _num(float(value)))
        moments = np.linalg.eigvalsh(props.inertia) * G_MM2
        self._row(
            form,
            f"{prefix}.principal",
            "Principal (g·mm²)",
            "\n".join(_num(float(m)) for m in moments),
        )

    def _issue_rows(self, form: QFormLayout, prefix: str, subjects: set[UUID]) -> None:
        notes = [i for i in self.mass.issues if i.subject in subjects]
        if notes:
            text = "\n".join(
                f"{'Error' if i.severity is Severity.ERROR else 'Warning'}: {i.message}"
                for i in notes
            )
            self._row(form, f"{prefix}.issues", "Problems", text)

    def _link_group(self, layout: QVBoxLayout) -> None:
        link_id = self.selected_link()
        link = self._document.link(link_id) if link_id is not None else None
        if link is None:
            return
        _, form = self._group(layout, f"Link {link.name} (link frame)")
        result = self.mass.links.get(link.id)
        parts = {p.id for p in self._document.parts_of_link(link.id)}
        if result is None:
            self._row(form, "link.mass", "Mass (g)", "unknown")
        else:
            self._props_rows(form, "link", result.props)
            source = (
                _source_text(result.override)
                if result.override is not None
                else f"{len(result.parts)} part{'s' * (len(result.parts) != 1)}"
            )
            self._row(form, "link.source", "From", source)
        self._issue_rows(form, "link", {link.id, *parts})

    def _part_group(self, layout: QVBoxLayout) -> None:
        doc = self._document
        parts = [i for i in self._selection.ids if doc.kind_of(i) == ItemKind.PART]
        if len(parts) != 1:
            return
        part = doc.part(parts[0])
        if part is None:
            return
        _, form = self._group(layout, f"Part {part.name} (its file frame)")
        result = self.mass.parts.get(part.id)
        if result is None:
            why = "not in a link" if part.link is None else "unknown"
            self._row(form, "part.mass", "Mass (g)", why)
        else:
            self._props_rows(form, "part", result.props)
            prov = result.provenance
            self._row(form, "part.source", "From", _source_text(prov))
            if prov.volume is not None:
                self._row(form, "part.volume", "Volume (mm³)", _num(prov.volume * 1e9))
            self._row(form, "part.method", "Method", prov.method.value.replace("_", " "))
        self._issue_rows(form, "part", {part.id})
