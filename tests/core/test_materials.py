"""Material library (M2 task 20): presets, linked densities, validation."""

import pytest

from rigidforge.core import edits
from rigidforge.core.materials import PRESETS, preset_id, preset_materials
from rigidforge.core.model import (
    Density,
    MeasuredMass,
    Part,
    PartSource,
    RobotModel,
    SourceKind,
)
from rigidforge.core.validation import IssueCode, validate


def _model() -> RobotModel:
    source = PartSource(kind=SourceKind.STEP, asset="a.step", sha256="0" * 64)
    parts = [Part(name=f"p{i}", source=source) for i in range(3)]
    return RobotModel(name="m", parts=parts, materials=preset_materials())


def test_presets_have_fixed_ids_and_solid_densities() -> None:
    first, second = preset_materials(), preset_materials()
    assert first == second and first is not second
    assert [m.name for m in first] == [name for name, _, _ in PRESETS]
    petg = next(m for m in first if m.name == "PETG")
    assert petg.id == preset_id("PETG") and petg.density == 1270.0
    assert len({m.id for m in first}) == len(first)


def test_parts_follow_their_material() -> None:
    model = _model()
    petg = next(m for m in model.materials if m.name == "PETG")
    a, b, c = (p.id for p in model.parts)
    edits.use_material(model, [a, b], petg.id)
    assert model.parts[0].mass == Density(density=1270.0, material=petg.id)
    model.parts[2].mass = Density(density=1270.0)  # typed: not linked
    edits.set_material(model, petg.id, density=1000.0)  # 25 % infill, say
    assert model.parts[0].mass == Density(density=1000.0, material=petg.id)
    assert model.parts[1].mass == Density(density=1000.0, material=petg.id)
    assert model.parts[2].mass == Density(density=1270.0)
    assert edits.material_users(model, petg.id) == [a, b]
    edits.remove_material(model, petg.id)  # users keep the value, unlinked
    assert model.parts[0].mass == Density(density=1000.0)
    assert c  # unused


def test_using_a_material_leaves_measured_groups() -> None:
    model = _model()
    ids = [p.id for p in model.parts]
    edits.set_mass_group(model, ids[:2], 0.01)
    edits.use_material(model, [ids[0]], preset_id("PLA"))
    assert model.mass_group_of(ids[0]) is None


def test_material_edits_are_checked() -> None:
    model = _model()
    pla = preset_id("PLA")
    with pytest.raises(edits.EditError, match="already exists"):
        edits.set_material(model, pla, name="PETG")
    with pytest.raises(edits.EditError, match="positive"):
        edits.set_material(model, pla, density=0.0)
    with pytest.raises(edits.EditError, match="empty"):
        edits.add_material(model, "  ", 100.0)
    added = edits.add_material(model, " TPU ", 1210.0, "flexible")
    assert added.name == "TPU" and model.materials[-1] is added
    edits.set_material(model, added.id, name="TPU 95A", note="")
    assert (added.name, added.note) == ("TPU 95A", "")
    with pytest.raises(edits.EditError, match="no material"):
        edits.remove_material(model, preset_id("nothing"))


def test_validation_flags_broken_library_entries_and_links() -> None:
    model = _model()
    assert not [i for i in validate(model).issues if i.code == IssueCode.BAD_MATERIAL]
    model.materials[1].name = model.materials[0].name
    model.materials[2].density = -1.0
    model.parts[0].mass = Density(density=900.0, material=preset_id("gone"))
    model.parts[1].mass = MeasuredMass(mass=0.001)
    found = [i for i in validate(model).issues if i.code == IssueCode.BAD_MATERIAL]
    assert len(found) == 3
    assert {i.subject for i in found} >= {model.materials[1].id, model.parts[0].id}
