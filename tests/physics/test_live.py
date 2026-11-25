"""Whole-model mass properties from cached unit results (M2 task 11)."""

import numpy as np
import pytest

from rigidforge.core import edits
from rigidforge.core.model import (
    Density,
    MirrorPlane,
    Part,
    PartSource,
    RobotModel,
    SourceKind,
)
from rigidforge.core.transforms import pose_from_matrix
from rigidforge.core.validation import IssueCode
from rigidforge.physics.inertia import solid_box
from rigidforge.physics.live import equivalent_ellipsoid, model_mass_properties, unit_key
from rigidforge.physics.mass import InertiaMethod, UnitMassProperties

SIZE = (0.04, 0.02, 0.01)


def box_inertia(mass: float, x: float, y: float, z: float) -> np.ndarray:
    return solid_box(mass, (x, y, z)).inertia


def _unit_box() -> UnitMassProperties:
    volume = SIZE[0] * SIZE[1] * SIZE[2]
    return UnitMassProperties(
        volume, np.zeros(3), box_inertia(volume, *SIZE), InertiaMethod.BREP_EXACT
    )


def _model() -> tuple[RobotModel, Part, Part]:
    model = RobotModel(name="m")
    link = edits.add_link(model, "body")
    source = PartSource(kind=SourceKind.STEP, asset="box.step", sha256="0" * 64)
    shift = np.eye(4)
    shift[0, 3] = 0.1
    a = Part(name="a", source=source, link=link.id, mass=Density(density=1000.0))
    b = Part(
        name="b",
        source=source,
        link=link.id,
        mass=Density(density=1000.0),
        placement=pose_from_matrix(shift),
    )
    model.parts.extend([a, b])
    return model, a, b


def test_two_boxes_merge_about_their_common_com() -> None:
    model, a, _b = _model()
    result = model_mass_properties(model, {unit_key(a): _unit_box()})
    assert result.issues == ()
    mass = 1000.0 * SIZE[0] * SIZE[1] * SIZE[2]
    (link,) = result.links.values()
    assert link.props.mass == pytest.approx(2 * mass)
    assert link.props.com == pytest.approx((0.05, 0.0, 0.0))
    single = box_inertia(mass, *SIZE)
    expected = 2 * single
    expected[1, 1] += 2 * mass * 0.05**2  # parallel axis along x shifts Iyy and Izz
    expected[2, 2] += 2 * mass * 0.05**2
    assert link.props.inertia == pytest.approx(expected)
    assert result.total_mass == pytest.approx(2 * mass)


def test_missing_and_failed_geometry_become_issues_on_the_part() -> None:
    model, a, b = _model()
    result = model_mass_properties(model, {})
    assert {i.code for i in result.issues} == {IssueCode.GEOMETRY_NOT_LOADED}
    assert {i.subject for i in result.issues} == {a.id, b.id}
    assert result.links == {}  # no extra link issue for a part already reported
    result = model_mass_properties(model, {}, {unit_key(a): "no solids"})
    assert all(i.code is IssueCode.MASS_PROPERTIES_FAILED for i in result.issues)
    b.mirror = MirrorPlane(normal=(1.0, 0.0, 0.0))  # a different key: not loaded
    result = model_mass_properties(model, {unit_key(a): _unit_box()})
    (issue,) = result.issues
    assert issue.subject == b.id and "mirrored" in issue.message


def test_a_bad_density_is_reported_and_unassigned_parts_ignored() -> None:
    model, a, b = _model()
    b.mass = Density(density=-1.0)
    loose = Part(name="loose", source=a.source)
    model.parts.append(loose)
    result = model_mass_properties(model, {unit_key(a): _unit_box()})
    (issue,) = result.issues
    assert issue.subject == b.id and issue.code is IssueCode.MASS_PROPERTIES_FAILED
    assert str(b.id) not in issue.message and "density" in issue.message
    assert loose.id not in result.parts
    b.mass = None
    (issue,) = model_mass_properties(model, {unit_key(a): _unit_box()}).issues
    assert "no mass source" in issue.message


def test_equivalent_ellipsoid_of_a_sphere_and_a_turned_box() -> None:
    radius, mass = 0.03, 2.0
    sphere = np.eye(3) * 0.4 * mass * radius**2
    radii, axes = equivalent_ellipsoid(mass, sphere)
    assert radii == pytest.approx([radius] * 3)
    assert np.linalg.det(axes) == pytest.approx(1.0)
    # an ellipsoid's own tensor gives back its semi-axes, along the turned axes
    a, b, c = 0.05, 0.03, 0.01
    local = mass / 5 * np.diag([b * b + c * c, a * a + c * c, a * a + b * b])
    turn = np.array([[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]])
    radii, axes = equivalent_ellipsoid(mass, turn @ local @ turn.T)
    found = sorted(zip(radii, axes.T, strict=True), key=lambda r: -r[0])
    assert [r for r, _ in found] == pytest.approx([a, b, c])
    assert abs(float(found[0][1] @ turn[:, 0])) == pytest.approx(1.0)


def _grouped_model() -> tuple[RobotModel, Part, Part, dict[str, UnitMassProperties]]:
    """Two parts of different size (volume V and 2V) in one link."""
    model = RobotModel(name="m")
    link = edits.add_link(model, "servo")
    small = Part(
        name="small",
        source=PartSource(kind=SourceKind.STEP, asset="s.step", sha256="0" * 64),
        link=link.id,
    )
    big = Part(
        name="big",
        source=PartSource(
            kind=SourceKind.STEP, asset="s.step", sha256="0" * 64, assembly_path=["big"]
        ),
        link=link.id,
    )
    model.parts.extend([small, big])
    unit = _unit_box()
    double = UnitMassProperties(2 * unit.volume, unit.com, 2 * unit.inertia, unit.method)
    return model, small, big, {unit_key(small): unit, unit_key(big): double}


def test_a_group_shares_its_mass_by_volume_or_by_scaled_densities() -> None:
    from rigidforge.core.model import Massless, MassShare, MeasuredMass
    from rigidforge.physics.mass import MassSourceKind

    model, small, big, units = _grouped_model()
    small.mass = Massless()  # its own source does not matter with one density for all
    group = edits.set_mass_group(model, [small.id, big.id], 0.009)
    result = model_mass_properties(model, units)
    assert result.issues == ()
    assert result.parts[small.id].props.mass == pytest.approx(0.003)  # V of 3V
    assert result.parts[big.id].props.mass == pytest.approx(0.006)
    assert result.parts[big.id].provenance.source is MassSourceKind.MEASURED_GROUP
    assert result.total_mass == pytest.approx(0.009)
    # scaling: own densities 1000 and 3000 give 1000V and 6000V, so 1/7 and 6/7
    small.mass = Density(density=1000.0)
    big.mass = MeasuredMass(mass=3000.0 * 2 * units[unit_key(small)].volume)
    edits.set_mass_group(model, [small.id, big.id], 0.007, MassShare.SCALE_DENSITIES)
    assert model.mass_groups == [group] and group.share is MassShare.SCALE_DENSITIES
    result = model_mass_properties(model, units)
    assert result.parts[small.id].props.mass == pytest.approx(0.001)
    assert result.parts[big.id].props.mass == pytest.approx(0.006)


def test_a_group_that_cannot_be_shared_is_reported_once_on_the_group() -> None:
    from rigidforge.core.model import MassShare

    model, small, big, units = _grouped_model()
    group = edits.set_mass_group(model, [small.id, big.id], 0.009, MassShare.SCALE_DENSITIES)
    (issue,) = model_mass_properties(model, units).issues
    assert issue.subject == group.id and "density of its own" in issue.message
    del units[unit_key(big)]
    edits.set_mass_group(model, [small.id, big.id], 0.009)
    (issue,) = model_mass_properties(model, units).issues
    assert issue.subject == group.id and "not loaded" in issue.message
