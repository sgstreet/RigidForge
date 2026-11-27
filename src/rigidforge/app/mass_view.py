"""What the property panel shows about mass, worked out without Qt (M2 tasks 8, 19 and 20;
headless since task 27): the names of the mass sources, the start density, and the numbers
a measured group's editor shows (what its parts weigh on their own, and each part's share).
"""

from uuid import UUID

from rigidforge.app.document import Document
from rigidforge.core.model import Density, Massless, MassSource, MeasuredGroup, MeasuredMass, Part
from rigidforge.physics.mass import MassPropertiesError, group_densities, own_density

DEFAULT_DENSITY = 1000.0
"""kg/m³ when switching a part to density (water; set the real material), unless Edit >
Settings gives another (``PropertyPanel.default_density``)."""

MATERIAL = "Material"
"""Mass source: a density from the library, followed when the material changes."""
DENSITY = "Density (typed)"
"""Mass source: a density typed for these parts only."""
MASS_SOURCES = ("Not set", MATERIAL, DENSITY, "Measured mass", "Massless")


def mass_source_label(source: MassSource | None) -> str:
    if isinstance(source, Density):
        return MATERIAL if source.material is not None else DENSITY
    if isinstance(source, MeasuredMass):
        return "Measured mass"
    if isinstance(source, Massless):
        return "Massless"
    return "Not set"


def part_volumes(doc: Document, parts: list[Part]) -> dict[UUID, float] | None:
    """Each part's volume (m³), or ``None`` if any is unknown."""
    volumes: dict[UUID, float] = {}
    for part in parts:
        volume = doc.part_volume(part.id)
        if volume is None:
            return None
        volumes[part.id] = volume
    return volumes


def own_total(doc: Document, parts: list[Part]) -> float | None:
    """What these parts weigh by their own sources (kg), if all are known."""
    volumes = part_volumes(doc, parts)
    if volumes is None:
        return None
    total = 0.0
    for part in parts:
        density = own_density(part, volumes[part.id])
        if density is None:
            return None
        total += density * volumes[part.id]
    return total if total > 0.0 else None


def group_shares(
    doc: Document, group: MeasuredGroup
) -> tuple[dict[UUID, float], dict[UUID, float]] | str:
    """(density, volume) per sharing member of a measured group, or a sentence saying why
    not."""
    members = [p for pid in group.parts if (p := doc.part(pid)) is not None]
    sharing = [p for p in members if p.inertial_override is None]
    volumes = part_volumes(doc, sharing)
    if volumes is None:
        return "The parts' geometry is not loaded yet, so their shares are not known."
    try:
        densities = group_densities(group, {p.id: p for p in sharing}, volumes)
    except MassPropertiesError as exc:
        text = str(exc).split(": ", 1)[-1]
        return text[:1].upper() + text[1:] + "."
    return densities, volumes
