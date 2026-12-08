"""What the Physics tab shows, worked out without Qt (M2 task 11; headless since issue 18).

``physics_groups`` turns the model's mass properties and the selection into groups of rows
(Model, the link the selection is about, a selected part), each value as text in the units
the panel shows: g, mm, g·mm². The inertia is about the centre of mass. A front end draws
the rows; ``Row.copy_text`` and ``copy_all_text`` give what Copy Value and Copy All put on
the clipboard (issue 18): the values as shown, a row's several values (CoM x, y, z, the
principal moments) separated by tabs, and Copy All one ``label<TAB>value`` line per row
under each group's title, so it pastes into a spreadsheet as columns.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from uuid import UUID

import numpy as np

from rigidforge.app.document import Document, ItemKind
from rigidforge.core.validation import Severity
from rigidforge.physics.inertia import MassProperties
from rigidforge.physics.live import ModelMass
from rigidforge.physics.mass import MassProvenance, MassSourceKind

G_MM2 = 1e9
"""kg·m² to g·mm²."""


def number(value: float, decimals: int = 3) -> str:
    """A value as the panel shows it (no ``-0.000``)."""
    return f"{round(value, decimals) + 0.0:.{decimals}f}"


@dataclass(frozen=True)
class Row:
    key: str
    """``model.mass``, ``link.com``, ``part.source`` ...: stable, for front ends and tests."""
    label: str
    values: tuple[str, ...]
    separator: str = ", "
    """How the panel joins several values (a new line for the principal moments)."""

    @property
    def text(self) -> str:
        """The value as the panel shows it."""
        return self.separator.join(self.values)

    @property
    def copy_text(self) -> str:
        """The value as Copy Value puts it on the clipboard: several values tab-separated."""
        return "\t".join(v.replace("\n", " ") for v in self.values)


@dataclass(frozen=True)
class Group:
    title: str
    rows: tuple[Row, ...]


def copy_all_text(groups: Iterable[Group]) -> str:
    """Every group's title, then one ``label<TAB>value`` line per row; a blank line between
    groups. Ends with a new line."""
    blocks = [
        "\n".join([group.title, *(f"{row.label}\t{row.copy_text}" for row in group.rows)])
        for group in groups
    ]
    return "\n\n".join(blocks) + "\n" if blocks else ""


def source_text(prov: MassProvenance) -> str:
    match prov.source:
        case MassSourceKind.OVERRIDE:
            return f"inertial override{f' ({prov.note})' if prov.note else ''}"
        case MassSourceKind.MEASURED_MASS:
            return f"measured mass (effective density {number(prov.density or 0.0, 1)} kg/m³)"
        case MassSourceKind.DENSITY:
            return f"density {number(prov.density or 0.0, 1)} kg/m³"
        case MassSourceKind.MEASURED_GROUP:
            return (
                f"its share of measured group {prov.note!r} "
                f"(density {number(prov.density or 0.0, 1)} kg/m³)"
            )


def selected_link(doc: Document, ids: Iterable[UUID]) -> UUID | None:
    """The link the selection is about: a link, a part's link or a joint's child."""
    for item_id in sorted(ids, key=str):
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


def _props_rows(prefix: str, props: MassProperties) -> list[Row]:
    t = props.inertia * G_MM2
    rows = [
        Row(f"{prefix}.mass", "Mass (g)", (number(props.mass * 1000.0),)),
        Row(
            f"{prefix}.com", "CoM x, y, z (mm)", tuple(number(float(x) * 1000.0) for x in props.com)
        ),
    ]
    for key, label, value in (
        ("ixx", "Ixx", t[0, 0]),
        ("iyy", "Iyy", t[1, 1]),
        ("izz", "Izz", t[2, 2]),
        ("ixy", "Ixy", t[0, 1]),
        ("ixz", "Ixz", t[0, 2]),
        ("iyz", "Iyz", t[1, 2]),
    ):
        rows.append(Row(f"{prefix}.{key}", f"{label} (g·mm²)", (number(float(value)),)))
    moments = np.linalg.eigvalsh(props.inertia) * G_MM2
    rows.append(
        Row(
            f"{prefix}.principal",
            "Principal (g·mm²)",
            tuple(number(float(m)) for m in moments),
            separator="\n",
        )
    )
    return rows


def _issue_rows(mass: ModelMass, prefix: str, subjects: set[UUID]) -> list[Row]:
    notes = [i for i in mass.issues if i.subject in subjects]
    if not notes:
        return []
    lines = tuple(
        f"{'Error' if i.severity is Severity.ERROR else 'Warning'}: {i.message}" for i in notes
    )
    return [Row(f"{prefix}.issues", "Problems", lines, separator="\n")]


def physics_groups(doc: Document, mass: ModelMass, ids: Iterable[UUID]) -> list[Group]:
    """The Physics tab's groups for this selection; none for an empty project."""
    model = doc.model
    if not model.parts and not model.links:
        return []
    ids = list(ids)
    groups = [
        Group(
            "Model",
            (
                Row("model.mass", "Total mass (g)", (number(mass.total_mass * 1000.0),)),
                Row("model.links", "Links with mass", (str(len(mass.links)),)),
            ),
        )
    ]
    link_id = selected_link(doc, ids)
    link = doc.link(link_id) if link_id is not None else None
    if link is not None:
        result = mass.links.get(link.id)
        parts = {p.id for p in doc.parts_of_link(link.id)}
        rows: list[Row] = []
        if result is None:
            rows.append(Row("link.mass", "Mass (g)", ("unknown",)))
        else:
            rows += _props_rows("link", result.props)
            n = len(result.parts)
            source = (
                source_text(result.override)
                if result.override is not None
                else f"{n} part{'s' * (n != 1)}"
            )
            rows.append(Row("link.source", "From", (source,)))
        rows += _issue_rows(mass, "link", {link.id, *parts})
        groups.append(Group(f"Link {link.name} (link frame)", tuple(rows)))
    selected_parts = [i for i in ids if doc.kind_of(i) == ItemKind.PART]
    part = doc.part(selected_parts[0]) if len(selected_parts) == 1 else None
    if part is not None:
        result = mass.parts.get(part.id)
        rows = []
        if result is None:
            why = "not in a link" if part.link is None else "unknown"
            rows.append(Row("part.mass", "Mass (g)", (why,)))
        else:
            rows += _props_rows("part", result.props)
            prov = result.provenance
            rows.append(Row("part.source", "From", (source_text(prov),)))
            if prov.volume is not None:
                rows.append(Row("part.volume", "Volume (mm³)", (number(prov.volume * 1e9),)))
            rows.append(Row("part.method", "Method", (prov.method.value.replace("_", " "),)))
        rows += _issue_rows(mass, "part", {part.id})
        groups.append(Group(f"Part {part.name} (its file frame)", tuple(rows)))
    return groups
