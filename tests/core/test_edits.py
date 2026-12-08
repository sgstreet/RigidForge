"""Model edits behind the undoable commands (M2 task 6): nothing moves in the world."""

import itertools
import math
import uuid

import numpy as np
import pytest

from rigidforge.core import edits
from rigidforge.core.edits import EditError
from rigidforge.core.geometry import Pose
from rigidforge.core.kinematics import link_world_transforms, part_world_transform
from rigidforge.core.model import JointType, Part, PartSource, RobotModel, SourceKind
from rigidforge.core.transforms import matrix_from_pose, pose_from_matrix, quat_from_rotation
from rigidforge.core.validation import validate


def _model(n_parts: int = 4) -> RobotModel:
    source = PartSource(kind=SourceKind.STEP, asset="a.step", sha256="0" * 64)
    rng = np.random.default_rng(1)
    parts = []
    for i in range(n_parts):
        angle = float(rng.uniform(-math.pi, math.pi))
        rot = np.array(
            [
                [math.cos(angle), -math.sin(angle), 0],
                [math.sin(angle), math.cos(angle), 0],
                [0, 0, 1],
            ]
        )
        pose = Pose(xyz=tuple(rng.uniform(-0.1, 0.1, 3)), quat=quat_from_rotation(rot))
        parts.append(Part(name=f"p{i}", source=source, placement=pose))
    return RobotModel(name="m", parts=parts)


def _world(model: RobotModel) -> dict[uuid.UUID, np.ndarray]:
    links = link_world_transforms(model)
    return {p.id: part_world_transform(p, links) for p in model.parts}


def _same_world(a: dict[uuid.UUID, np.ndarray], b: dict[uuid.UUID, np.ndarray]) -> bool:
    return a.keys() == b.keys() and all(np.allclose(a[k], b[k], atol=1e-12) for k in a)


def _frame(xyz: tuple[float, float, float], angle: float = 0.0) -> np.ndarray:
    m = np.eye(4)
    m[:3, :3] = [
        [math.cos(angle), -math.sin(angle), 0],
        [math.sin(angle), math.cos(angle), 0],
        [0, 0, 1],
    ]
    m[:3, 3] = xyz
    return m


def test_unique_names() -> None:
    assert edits.unique_name(["a", "a_2"], "a") == "a_3"
    assert edits.unique_name([], "a") == "a"
    model = RobotModel(name="m")
    assert [edits.add_link(model, "base").name for _ in range(3)] == ["base", "base_2", "base_3"]


def test_make_link_from_parts_keeps_them_in_place() -> None:
    model = _model()
    before = _world(model)
    link = edits.make_link_from_parts(model, [model.parts[0].id, model.parts[2].id])
    assert link.name == "a"  # all from a.step, no shared sub-assembly: the file's name
    assert [p.link for p in model.parts] == [link.id, None, link.id, None]
    assert _same_world(before, _world(model))
    with pytest.raises(EditError):
        edits.make_link_from_parts(model, [])


def test_moving_parts_between_links_with_moved_frames_keeps_them_in_place() -> None:
    model = _model()
    before = _world(model)
    a = edits.make_link_from_parts(model, [p.id for p in model.parts[:2]])
    b = edits.add_link(model, "b")
    edits.set_fields(model, b.id, placement=pose_from_matrix(_frame((0.3, -0.2, 0.1), 0.7)))
    edits.assign_parts(model, [model.parts[0].id, model.parts[3].id], b.id)
    assert _same_world(before, _world(model))
    edits.assign_parts(model, [model.parts[0].id], None)
    assert model.parts[0].link is None and _same_world(before, _world(model))
    assert a.id in {lk.id for lk in model.links}


def test_add_joint_keeps_everything_in_place_and_sets_the_joint_frame() -> None:
    model = _model()
    before = _world(model)
    base = edits.make_link_from_parts(model, [model.parts[0].id])
    arm = edits.make_link_from_parts(model, [model.parts[1].id])
    tip = edits.make_link_from_parts(model, [model.parts[2].id])
    placements = [p.placement for p in model.parts]  # joining never rewrites geometry
    frame = _frame((0.05, 0.0, 0.02), 0.3)
    joint = edits.add_joint(model, base.id, arm.id, JointType.REVOLUTE, frame, (0.0, 0.0, 1.0))
    edits.add_joint(model, arm.id, tip.id, JointType.FIXED)
    assert _same_world(before, _world(model))
    world = link_world_transforms(model)
    assert np.allclose(matrix_from_pose(joint.origin), frame)  # base is at the identity
    # the joint frame, seen from the child's side, is the same world frame
    assert np.allclose(world[arm.id] @ matrix_from_pose(joint.child_anchor), frame)
    assert all(
        p.placement == before_parts for p, before_parts in zip(model.parts, placements, strict=True)
    )
    with pytest.raises(EditError, match="loop"):
        edits.add_joint(model, tip.id, base.id)
    with pytest.raises(EditError, match="parent joint"):
        edits.add_joint(model, base.id, arm.id)
    with pytest.raises(EditError):
        edits.add_joint(model, base.id, base.id)


def test_removing_joints_and_links_keeps_descendants_in_place() -> None:
    model = _model()
    before = _world(model)
    base, arm, tip = (edits.make_link_from_parts(model, [p.id]) for p in model.parts[:3])
    j1 = edits.add_joint(model, base.id, arm.id, JointType.FIXED, _frame((0.1, 0, 0), 0.5))
    edits.add_joint(model, arm.id, tip.id, JointType.FIXED, _frame((0.2, 0.1, 0), -0.4))
    edits.remove_joint(model, j1.id)
    assert _same_world(before, _world(model))
    edits.add_joint(model, base.id, arm.id, JointType.FIXED, _frame((0.0, 0.3, 0), 1.0))
    edits.remove_link(model, arm.id)
    assert _same_world(before, _world(model))
    assert model.parts[1].link is None and len(model.joints) == 0
    assert {lk.id for lk in model.links} == {base.id, tip.id}


def test_remove_parts_and_unknown_ids() -> None:
    model = _model()
    edits.remove_parts(model, [model.parts[1].id])
    assert [p.name for p in model.parts] == ["p0", "p2", "p3"]
    for call in (
        lambda: edits.remove_parts(model, [uuid.uuid4()]),
        lambda: edits.remove_link(model, uuid.uuid4()),
        lambda: edits.remove_joint(model, uuid.uuid4()),
        lambda: edits.assign_parts(model, [model.parts[0].id], uuid.uuid4()),
        lambda: edits.set_fields(model, uuid.uuid4(), name="x"),
    ):
        with pytest.raises(EditError):
            call()


def test_set_fields_validates_and_restores_on_error() -> None:
    model = _model()
    a, b = edits.add_link(model, "a"), edits.add_link(model, "b")
    edits.set_fields(model, a.id, name="renamed")
    assert model.link(a.id).name == "renamed"
    with pytest.raises(EditError, match="already used"):
        edits.set_fields(model, b.id, name="renamed")
    with pytest.raises(EditError, match="empty"):
        edits.set_fields(model, b.id, name="  ")
    with pytest.raises(EditError, match="ids"):
        edits.set_fields(model, b.id, id=uuid.uuid4())
    with pytest.raises(EditError, match="no field"):
        edits.set_fields(model, b.id, colour="red")
    part = model.parts[0]
    with pytest.raises(EditError):
        edits.set_fields(model, part.id, name="ok", placement="not a pose")
    assert model.parts[0].name == "p0"  # the valid half was rolled back too
    edits.set_fields(model, part.id, name="p0")  # part names may repeat
    edits.set_fields(model, model.parts[1].id, name="p0")


def test_a_built_chain_validates() -> None:
    model = _model(3)
    links = [edits.make_link_from_parts(model, [p.id]) for p in model.parts]
    for parent, child in itertools.pairwise(links):
        edits.add_joint(model, parent.id, child.id, JointType.FIXED)
    assert not [i for i in validate(model).issues if i.severity.value == "error"]


def test_suggest_link_name() -> None:
    def part(
        path: list[str],
        asset: str = "test-leg-link-0123456789ab.step",
        sha: str = "1" * 64,
        original: str | None = "/cad/test-leg-link.step",
    ) -> Part:
        source = PartSource(
            kind=SourceKind.STEP,
            asset=asset,
            sha256=sha,
            assembly_path=path,
            original_path=original,
        )
        return Part(name=path[-1].split(":")[0] if path else "single", source=source)

    servo = [part(["coxa-servo:1", "XL330_DC15_A01_CASE_M:1"]), part(["coxa-servo:1", "pin:2"])]
    assert edits.suggest_link_name(servo) == "coxa-servo"
    whole_file = [*servo, part(["test-fixture-frame:1"])]
    assert edits.suggest_link_name(whole_file) == "test-leg-link"
    assert edits.suggest_link_name([part(["coxa-frame:2"])]) == "coxa-frame"
    no_original = [part(["a:1"], original=None), part(["b:1"], original=None)]
    assert edits.suggest_link_name(no_original) == "test-leg-link"  # from the asset name
    other_file = part(["x:1"], asset="other-ffffffffffff.step", sha="2" * 64)
    assert edits.suggest_link_name([servo[0], other_file]) == "XL330_DC15_A01_CASE_M"
    assert edits.suggest_link_name([]) == "link"


def test_mated_joint_moves_the_child_and_removing_it_returns_the_child() -> None:
    model = _model(2)
    base, arm = (edits.make_link_from_parts(model, [p.id]) for p in model.parts)
    before = _world(model)
    origin = _frame((0.1, 0.0, 0.0), 0.5)  # in the base link
    anchor = _frame((0.0, 0.02, 0.0), -0.2)  # in the arm link
    joint = edits.add_joint_frames(model, base.id, arm.id, JointType.REVOLUTE, origin, anchor)
    world = link_world_transforms(model)
    assert np.allclose(world[arm.id], origin @ np.linalg.inv(anchor))
    arm_part = model.parts[1].id
    assert np.allclose(
        _world(model)[arm_part], world[arm.id] @ matrix_from_pose(model.parts[1].placement)
    )
    turned = link_world_transforms(model, {joint.id: 0.3})[arm.id]
    assert np.allclose(np.linalg.inv(origin) @ turned @ anchor, joint_motion_z(0.3))
    edits.remove_joint(model, joint.id)
    assert _same_world(before, _world(model))  # back where it was imported


def joint_motion_z(q: float) -> np.ndarray:
    return _frame((0.0, 0.0, 0.0), q)


def test_link_placement_moves_the_link_and_is_ignored_while_jointed() -> None:
    model = _model(2)
    base, arm = (edits.make_link_from_parts(model, [p.id]) for p in model.parts)
    before = _world(model)
    shift = _frame((0.0, 0.0, 0.3), 0.4)
    edits.set_fields(model, arm.id, placement=pose_from_matrix(shift))
    moved = _world(model)
    assert np.allclose(moved[model.parts[1].id], shift @ before[model.parts[1].id])
    joint = edits.add_joint(model, base.id, arm.id)  # joined where it now is
    assert _same_world(moved, _world(model))
    edits.set_fields(model, arm.id, placement=pose_from_matrix(np.eye(4)))
    assert _same_world(moved, _world(model))  # the joint places it, not the placement
    edits.remove_joint(model, joint.id)
    assert _same_world(before, _world(model))  # back at its (reset) placement


def test_reorient_link_geometry_keeps_the_link_frame_and_its_joints() -> None:
    model = _model(3)
    a = edits.make_link_from_parts(model, [model.parts[0].id, model.parts[1].id])
    b = edits.make_link_from_parts(model, [model.parts[2].id])
    edits.add_joint(model, a.id, b.id, JointType.FIXED, _frame((0.05, 0.0, 0.0), 0.0))
    before_links = link_world_transforms(model)
    before = _world(model)
    turn = _frame((0.0, 0.01, 0.0), math.pi / 2)
    edits.reorient_link_geometry(model, a.id, turn)
    after_links = link_world_transforms(model)
    assert all(np.allclose(before_links[k], after_links[k]) for k in before_links)
    after = _world(model)
    for part in model.parts[:2]:  # turned inside the link (at the identity)
        assert np.allclose(after[part.id], turn @ before[part.id])
    assert np.allclose(after[model.parts[2].id], before[model.parts[2].id])  # child untouched


def test_same_name_parts_finds_namesakes_in_model_order() -> None:
    from rigidforge.core.model import Part, PartSource, RobotModel, SourceKind

    source = PartSource(kind=SourceKind.STEP, asset="a.step", sha256="0" * 64)
    names = ["screw", "frame", "screw", "nut", "screw"]
    model = RobotModel(name="m", parts=[Part(name=n, source=source) for n in names])
    ids = [p.id for p in model.parts]
    assert edits.same_name_parts(model, [ids[2]]) == [ids[0], ids[2], ids[4]]
    assert edits.same_name_parts(model, [ids[1], ids[3]]) == [ids[1], ids[3]]
    assert edits.same_name_parts(model, []) == []


def test_mass_groups_form_update_regroup_and_shrink() -> None:
    from rigidforge.core.model import MassShare, Part, PartSource, RobotModel, SourceKind
    from rigidforge.core.validation import IssueCode, validate

    source = PartSource(kind=SourceKind.STEP, asset="a.step", sha256="0" * 64)
    model = RobotModel(name="m", parts=[Part(name=f"p{i}", source=source) for i in range(4)])
    a, b, c, d = (p.id for p in model.parts)
    first = edits.set_mass_group(model, [a, b, c], 0.009)
    assert first.share is MassShare.SAME_DENSITY and model.mass_group_of(b) is first
    again = edits.set_mass_group(model, [c, b, a], 0.010, MassShare.SCALE_DENSITIES)
    assert again is first and first.mass == 0.010  # same parts: updated in place
    second = edits.set_mass_group(model, [c, d], 0.002)  # c moves to a new group
    assert first.parts == [a, b] and second.parts == [c, d]
    assert first.name != second.name
    edits.remove_parts(model, [a])
    assert first.parts == [b]
    edits.leave_mass_groups(model, [b])
    assert model.mass_groups == [second]
    with pytest.raises(edits.EditError, match="at least two"):
        edits.set_mass_group(model, [d], 0.002)
    with pytest.raises(edits.EditError, match="positive"):
        edits.set_mass_group(model, [c, d], 0.0)
    assert IssueCode.BAD_MASS_GROUP not in validate(model).codes()
    second.mass = -1.0  # a hand-edited file
    second.parts.append(a)  # a removed part
    assert IssueCode.BAD_MASS_GROUP in validate(model).codes()


# --- copying mass settings to repeated parts (issue 15) ------------------------------------


def _servo_parts() -> RobotModel:
    """Two instances of a servo's horn and case in one file, and a different file's horn."""
    from rigidforge.core.geometry import InertiaTensor
    from rigidforge.core.model import Density, InertialOverride, MeasuredMass

    def part(name: str, path: list[str], sha: str = "1" * 64, **kw: object) -> Part:
        source = PartSource(kind=SourceKind.STEP, asset="s.step", sha256=sha, assembly_path=path)
        return Part.model_validate({"name": name, "source": source, **kw})

    override = InertialOverride(
        mass=0.01, com=(0.0, 0.0, 0.0), inertia=InertiaTensor(ixx=1e-6, iyy=1e-6, izz=1e-6)
    )
    return RobotModel(
        name="m",
        parts=[
            part("horn", ["leg:1", "servo:1", "horn:1"], mass=Density(density=1200.0)),
            part("case", ["leg:1", "servo:1", "case:1"], mass=MeasuredMass(mass=0.05)),
            part("pcb", ["leg:1", "servo:1", "pcb:1"], inertial_override=override),
            part("horn", ["leg:2", "servo:1", "horn:1"]),
            part("case_2", ["leg:2", "servo:1", "case:1"]),
            part("pcb", ["leg:2", "servo:1", "pcb:1"]),
            part("horn", ["horn:1"], sha="2" * 64),  # same name, other geometry
        ],
    )


def test_copy_matching_mass_fills_repeats() -> None:
    model = _servo_parts()
    first, second = model.parts[:3], model.parts[3:6]
    link = edits.make_link_from_parts(model, [p.id for p in second])
    changed = edits.copy_matching_mass(model, [p.id for p in second])
    assert changed == [p.id for p in second]
    for original, repeat in zip(first, second, strict=True):
        assert repeat.mass == original.mass
        assert repeat.inertial_override == original.inertial_override
        assert repeat.link == link.id
    assert second[0].mass is not first[0].mass  # copied, not shared
    assert model.parts[6].mass is None  # not asked for


def test_copy_matching_mass_needs_same_geometry() -> None:
    model = _servo_parts()
    other = model.parts[6]
    assert edits.copy_matching_mass(model, [other.id]) == []
    assert other.mass is None


def test_copy_matching_mass_keeps_own_settings_and_skips_disagreement() -> None:
    from rigidforge.core.model import Density, Massless

    model = _servo_parts()
    horn2 = model.parts[3]
    horn2.mass = Massless()
    assert edits.copy_matching_mass(model, [horn2.id]) == []
    assert horn2.mass == Massless()
    # A third horn: the two with settings disagree, so it is left alone.
    third = model.parts[0].model_copy(update={"id": uuid.uuid4(), "mass": None})
    model.parts.append(third)
    assert edits.copy_matching_mass(model, [third.id]) == []
    horn2.mass = Density(density=1200.0)
    assert edits.copy_matching_mass(model, [third.id]) == [third.id]


def test_copy_matching_mass_skips_measured_group_members() -> None:
    model = _servo_parts()
    second = model.parts[3:6]
    edits.set_mass_group(model, [p.id for p in second[:2]], 0.1)
    assert edits.copy_matching_mass(model, [p.id for p in second]) == [second[2].id]
