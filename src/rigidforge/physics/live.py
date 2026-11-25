"""Mass properties of a whole model from cached geometry results (M2 task 11).

The GUI recomputes these after every edit, so this must be cheap: the expensive part, each
product's unit-density B-Rep integration, runs once in the import worker and is cached by
``geometry_cache_key`` (source hash, assembly path, scale, mirror, method, calc version).
Applying densities, overrides and placements and merging per link is plain numpy.

``model_mass_properties(model, units)`` returns every computable part and link result
and, instead of raising, one issue per part or link that cannot be computed, with its
subject, so the validation list can show it next to ``core.validation``'s issues.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from uuid import UUID

import numpy as np
import numpy.typing as npt

from rigidforge.core.model import Massless, MeasuredGroup, Part, RobotModel
from rigidforge.core.validation import Issue, IssueCode, Severity
from rigidforge.physics.mass import (
    LinkMassProperties,
    MassPropertiesError,
    PartMassProperties,
    UnitMassProperties,
    geometry_cache_key,
    group_densities,
    group_part_mass_properties,
    link_mass_properties,
    part_mass_properties,
)

__all__ = ["ModelMass", "equivalent_ellipsoid", "model_mass_properties", "unit_key"]

_ID = re.compile(r" \([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\)")


def _readable(error: MassPropertiesError) -> str:
    """The error without the item's UUID (the issue's subject carries it)."""
    return _ID.sub("", str(error))


@dataclass(frozen=True)
class ModelMass:
    parts: dict[UUID, PartMassProperties] = field(default_factory=dict[UUID, PartMassProperties])
    """Parts in links, in their own file frame."""
    links: dict[UUID, LinkMassProperties] = field(default_factory=dict[UUID, LinkMassProperties])
    """Links with a mass, in the link frame."""
    issues: tuple[Issue, ...] = ()

    @property
    def total_mass(self) -> float:
        return sum(link.props.mass for link in self.links.values())


def unit_key(part: Part) -> str:
    """The cache key of a part's unit-density geometry result."""
    return geometry_cache_key(part.source, part.mirror)


def _counts(model: RobotModel, part: Part) -> bool:
    """Whether a part contributes to its link's mass."""
    if part.link is None:
        return False
    return not (
        isinstance(part.mass, Massless)
        and part.inertial_override is None
        and model.mass_group_of(part.id) is None
    )


def _unit_issue(part: Part, key: str, unit_errors: Mapping[str, str]) -> Issue:
    if key in unit_errors:
        return Issue(
            IssueCode.MASS_PROPERTIES_FAILED,
            Severity.ERROR,
            f"part {part.name!r}: {unit_errors[key]}",
            part.id,
        )
    why = " (mirrored parts are not computed in the GUI yet)" if part.mirror else ""
    return Issue(
        IssueCode.GEOMETRY_NOT_LOADED,
        Severity.WARNING,
        f"part {part.name!r}: its geometry is not loaded, so its mass is unknown{why}",
        part.id,
    )


def _share_groups(
    model: RobotModel, units: Mapping[str, UnitMassProperties], issues: list[Issue]
) -> tuple[dict[UUID, tuple[MeasuredGroup, float]], set[UUID]]:
    """Each group member's (group, density), and the members of groups that failed (their
    problem is reported once, on the group)."""
    shares: dict[UUID, tuple[MeasuredGroup, float]] = {}
    failed: set[UUID] = set()
    by_id = {p.id: p for p in model.parts}
    for group in model.mass_groups:
        members = {
            pid: by_id[pid]
            for pid in group.parts
            if pid in by_id and by_id[pid].inertial_override is None
        }
        volumes: dict[UUID, float] = {}
        for pid, part in members.items():
            unit = units.get(unit_key(part))
            if unit is not None:
                volumes[pid] = unit.volume
        try:
            if len(volumes) < len(members):
                raise MassPropertiesError(
                    f"measured group {group.name!r}: the geometry of "
                    f"{len(members) - len(volumes)} of its parts is not loaded, so its mass "
                    "cannot be shared yet"
                )
            densities = group_densities(group, members, volumes)
        except MassPropertiesError as exc:
            issues.append(
                Issue(IssueCode.MASS_PROPERTIES_FAILED, Severity.ERROR, _readable(exc), group.id)
            )
            failed.update(members)
            continue
        for pid, density in densities.items():
            shares[pid] = (group, density)
    return shares, failed


def model_mass_properties(
    model: RobotModel,
    units: Mapping[str, UnitMassProperties],
    unit_errors: Mapping[str, str] | None = None,
) -> ModelMass:
    """Mass properties of every part in a link and every link with mass.

    ``units`` maps ``unit_key(part)`` to the part's unit-density result; ``unit_errors``
    maps a key to why its geometry has none (for example no solids). A part whose geometry
    is not in either is reported as not loaded. Members of a measured group share its mass
    (``physics.mass.group_densities``) instead of using their own mass source; a group that
    cannot be shared is reported once, on the group. Links without parts or an override
    are skipped here (``core.validation`` warns about them).
    """
    unit_errors = unit_errors or {}
    issues: list[Issue] = []
    parts: dict[UUID, PartMassProperties] = {}
    shares, failed = _share_groups(model, units, issues)
    for part in model.parts:
        if not _counts(model, part) or part.id in failed:
            continue
        unit: UnitMassProperties | None = None
        if part.inertial_override is None:
            key = unit_key(part)
            unit = units.get(key)
            if unit is None:
                issues.append(_unit_issue(part, key, unit_errors))
                continue
        try:
            if part.id in shares and unit is not None:
                group, density = shares[part.id]
                parts[part.id] = group_part_mass_properties(part, unit, density, group)
                continue
            if part.mass is None and part.inertial_override is None:
                issues.append(
                    Issue(
                        IssueCode.MASS_PROPERTIES_FAILED,
                        Severity.ERROR,
                        f"part {part.name!r} has no mass source: set a density or a measured "
                        "mass in its properties (or its link's)",
                        part.id,
                    )
                )
                continue
            parts[part.id] = part_mass_properties(part, unit)
        except MassPropertiesError as exc:
            issues.append(
                Issue(IssueCode.MASS_PROPERTIES_FAILED, Severity.ERROR, _readable(exc), part.id)
            )
    with_parts = {p.link for p in model.parts if _counts(model, p)}
    links: dict[UUID, LinkMassProperties] = {}
    for link in model.links:
        if link.inertial_override is None and link.id not in with_parts:
            continue
        try:
            links[link.id] = link_mass_properties(model, link.id, parts)
        except MassPropertiesError as exc:
            missing = any(p.id not in parts for p in model.parts_of(link.id) if _counts(model, p))
            if not missing:  # a missing part is already reported on the part itself
                issues.append(
                    Issue(IssueCode.MASS_PROPERTIES_FAILED, Severity.ERROR, _readable(exc), link.id)
                )
    return ModelMass(parts, links, tuple(issues))


def equivalent_ellipsoid(
    mass: float, inertia: npt.ArrayLike
) -> tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]]:
    """The uniform solid ellipsoid with this mass and inertia about its centre.

    Returns ``(radii, axes)``: the semi-axes (m, each ≥ 0) and a rotation whose columns are
    the matching principal axes. For semi-axes a, b, c the moments are m(b²+c²)/5 and so
    on, so a² = 5 (I₂ + I₃ - I₁) / (2m).
    """
    moments, axes = np.linalg.eigh(np.asarray(inertia, dtype=np.float64))
    i1, i2, i3 = (float(v) for v in moments)
    squares = np.array([i2 + i3 - i1, i1 + i3 - i2, i1 + i2 - i3]) * 5.0 / (2.0 * mass)
    if np.linalg.det(axes) < 0.0:
        axes[:, 2] = -axes[:, 2]
    return np.sqrt(np.clip(squares, 0.0, None)), axes
