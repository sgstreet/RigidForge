"""Edit commands and joint making on the headless document (M2 task 27): no Qt, real STEP
geometry from the hexapod leg."""

from pathlib import Path
from uuid import UUID

import numpy as np
import pytest

from rigidforge.app.commands import (
    EDIT_COMMANDS,
    EDIT_MENU,
    DuplicateRequest,
    EditCommands,
    plain_label,
    suggested_rule,
)
from rigidforge.app.document import Document
from rigidforge.app.joints import JointSpec, limits_for
from rigidforge.app.mating import (
    NOT_IN_LINK,
    MatePick,
    add_joint_origin,
    between_faces_origin,
    face_origin,
    is_flat_face,
    mate_edit,
    mate_problem,
    mate_rule,
    pick_face,
    pick_origin,
)
from rigidforge.app.selection import Selection
from rigidforge.core.duplicate import RenameRule
from rigidforge.core.model import JointType, RobotModel
from rigidforge.importers.faces import SurfaceKind
from rigidforge.jobs import LoadedStep, load_step

HEXAPOD = Path(__file__).parent.parent / "data" / "hexapod-leg"
FILES = ("xl330-Body.step", "coxa-frame.step")


@pytest.fixture(scope="module")
def loaded() -> dict[str, LoadedStep]:
    return {name: load_step(HEXAPOD / name) for name in FILES}


class Setup:
    def __init__(self, loaded: dict[str, LoadedStep]) -> None:
        self.doc = Document()
        self.selection = Selection()
        self.reports: list[str] = []
        self.commands = EditCommands(self.doc, self.selection, self.reports.append)
        for name in FILES:
            self.doc.add_step(loaded[name], HEXAPOD / name)
        self.links: list[UUID] = []
        for stem in ("xl330", "coxa"):
            self.selection.set({p.id for p in self.doc.model.parts if stem in p.source.asset})
            link = self.commands.do_make_link()
            assert link is not None
            self.links.append(link)

    def flat(self, stem: str, up: bool = True) -> tuple[UUID, int, tuple[float, float, float]]:
        """The highest upward (or lowest downward) flat face of ``stem``'s main part."""
        doc = self.doc
        part = max(
            (p for p in doc.model.parts if stem in p.source.asset),
            key=lambda p: len(doc.faces_world(p.id)),
        )
        sign = 1.0 if up else -1.0
        faces = [
            f
            for f in doc.faces_world(part.id)
            if f.kind == SurfaceKind.PLANE
            and f.direction is not None
            and sign * f.direction[2] > 0.999
        ]
        face = max(faces, key=lambda f: (sign * f.centroid[2], f.area))
        return part.id, face.index, face.centroid


def test_command_list_is_complete_and_consistent() -> None:
    ids = [spec.id for spec in EDIT_COMMANDS]
    assert len(set(ids)) == len(ids)
    assert {c for c in EDIT_MENU if c is not None} == set(ids)
    assert all(callable(getattr(EditCommands, f"do_{i}")) for i in ids)
    keys = [s.shortcut or s.standard_key for s in EDIT_COMMANDS]
    assert len(set(keys)) == len(keys)
    assert plain_label("Re&name...") == "Rename..." and plain_label("A && B") == "A & B"
    assert suggested_rule(["l1_coxa", "l1_femur"]) == RenameRule("l1_", "l1_copy_")


def test_commands_follow_the_selection(loaded: dict[str, LoadedStep]) -> None:
    s = Setup(loaded)
    doc, commands, selection = s.doc, s.commands, s.selection
    servo, coxa = s.links
    selection.set({servo})
    on = commands.enabled()
    assert on["rename"] and on["group_links"] and on["duplicate"] and not on["make_link"]
    assert on["undo"] and not on["redo"] and not on["ungroup"]
    commands.ask_name = lambda old: f"{old}_renamed"
    commands.do_rename()
    assert doc.display_name(servo).endswith("_renamed")
    commands.do_undo()
    assert not doc.display_name(servo).endswith("_renamed")
    commands.do_redo()
    selection.set({servo, coxa})
    group = commands.do_group_links()
    assert group is not None and selection.ids == {group}
    assert commands.enabled()["ungroup"]
    asked: list[list[UUID]] = []

    def choose(model: RobotModel, links: list[UUID]) -> DuplicateRequest:
        asked.append(links)
        return DuplicateRequest(tuple(links), RenameRule(suffix="_copy"))

    commands.choose_duplicate = choose
    copies = commands.do_duplicate()
    assert asked == [[servo, coxa]] and len(copies) == 2
    assert len(doc.model.link_groups) == 2 and selection.ids == {doc.model.link_groups[1].id}
    commands.do_ungroup()
    assert len(doc.model.link_groups) == 1 and selection.ids == set(copies)
    # one STEP file per link: mixing files is refused and reported
    selection.set({p.id for p in doc.model.parts})
    commands.do_make_link()
    assert s.reports and "a link holds the parts of one STEP file" in s.reports[-1]


def test_mate_two_flat_faces(loaded: dict[str, LoadedStep]) -> None:
    s = Setup(loaded)
    doc = s.doc
    servo, coxa = s.links
    parent = pick_face(doc, *s.flat("xl330"))
    child = pick_face(doc, *s.flat("coxa", up=False))
    assert isinstance(parent, MatePick) and isinstance(child, MatePick)
    assert mate_problem(doc, parent, child) is None
    assert mate_problem(doc, parent, parent) is not None
    assert mate_rule(parent, child) == "face to face"
    spec = JointSpec(
        servo, coxa, JointType.REVOLUTE, "yaw", limits_for(JointType.REVOLUTE, -90, 90, 1, 1)
    )
    joint_id = doc.execute("Add joint", mate_edit(doc, parent, child, spec))
    joint = doc.joint(joint_id)
    assert joint is not None and joint.snap_hint is not None
    assert "already has a parent joint" in (mate_problem(doc, parent, child) or "")
    # the child's bottom face now sits on the servo's top face
    top = s.flat("xl330")[2]
    bottom = s.flat("coxa", up=False)[2]
    assert bottom[2] == pytest.approx(top[2], abs=1e-9)


def test_joint_origins_by_face_and_between_faces(loaded: dict[str, LoadedStep]) -> None:
    s = Setup(loaded)
    doc = s.doc
    servo, coxa = s.links
    planned = face_origin(doc, *s.flat("xl330"))
    assert not isinstance(planned, str) and planned.link == servo
    shaft = add_joint_origin(doc, planned)
    world = doc.joint_origin_world(shaft.id)
    assert world is not None and np.allclose(world[:3, 2], (0, 0, 1))
    side = pick_origin(doc, shaft.id)
    link_side = pick_origin(doc, coxa, link=True)
    assert side is not None and side.origin == shaft.id
    assert link_side is not None and link_side.is_link_origin
    assert mate_rule(side, link_side).startswith("origins meet (axes aligned")

    top, bottom = s.flat("coxa"), s.flat("coxa", up=False)
    assert is_flat_face(doc, top[0], top[1])
    between = between_faces_origin(doc, top, bottom[:2])
    assert not isinstance(between, str) and between is not None
    assert between.frame_world[2, 3] == pytest.approx((top[2][2] + bottom[2][2]) / 2, abs=1e-9)
    assert between_faces_origin(doc, top, s.flat("xl330")[:2]) == (
        "both faces must be on the same link"
    )
    s.selection.set({top[0]})
    s.commands.do_unassign()
    assert face_origin(doc, *top) == NOT_IN_LINK
    assert pick_face(doc, *top) == NOT_IN_LINK


def test_a_link_origin_side_becomes_a_joint_origin_in_one_undo_step(
    loaded: dict[str, LoadedStep],
) -> None:
    """M4 task 9 follow-up (user, 2026-11-29): a joint made from a link origin links to a
    joint origin at the link's frame, so it shows with the other joint origins."""
    s = Setup(loaded)
    doc = s.doc
    servo, coxa = s.links
    parent = pick_origin(doc, servo, link=True)
    child = pick_face(doc, *s.flat("coxa", up=False))
    assert parent is not None and isinstance(child, MatePick)
    spec = JointSpec(servo, coxa, JointType.FIXED, "mount", None)
    joint = doc.joint(doc.execute("Add joint", mate_edit(doc, parent, child, spec)))
    assert joint is not None and joint.parent_origin is not None and joint.child_origin is None
    origins = doc.link(servo).joint_origins  # type: ignore[union-attr]
    assert [o.id for o in origins] == [joint.parent_origin]
    assert origins[0].name == f"{doc.display_name(servo)}_origin"
    doc.undo_stack.undo()  # the joint and its new joint origin go together
    assert doc.model.joints == [] and doc.link(servo).joint_origins == []  # type: ignore[union-attr]


def test_putting_parts_in_a_link_copies_matching_mass_settings() -> None:
    """Issue 15: a repeated servo's parts take the settings of the first one's, in the
    same undo step as the link, and not when the setting is off."""
    from rigidforge.core.model import Density, Part, PartSource, SourceKind

    doc = Document()
    reports: list[str] = []
    selection = Selection()
    commands = EditCommands(doc, selection, reports.append)

    def part(leg: int, density: float | None = None) -> Part:
        path = [f"leg:{leg}", "servo:1", "horn:1"]
        source = PartSource(
            kind=SourceKind.STEP, asset="s.step", sha256="1" * 64, assembly_path=path
        )
        mass = Density(density=density) if density is not None else None
        return Part(name="horn", source=source, mass=mass)

    doc.model.parts = [part(1, 1200.0), part(2), part(3), part(4)]
    first, second, third, fourth = doc.model.parts
    selection.set({second.id})
    link = commands.do_make_link()
    assert link is not None
    assert doc.model.part(second.id).mass == Density(density=1200.0)
    assert reports and "Copied mass settings to 1 part " in reports[-1]
    doc.undo_stack.undo()  # one step: the link and the copy go together
    assert not doc.model.links and doc.model.part(second.id).mass is None
    doc.undo_stack.redo()

    selection.set({third.id})
    commands.do_move_to_link(link)
    assert doc.model.part(third.id).mass == Density(density=1200.0)

    commands.copy_matching_mass = False
    reports.clear()
    selection.set({fourth.id})
    commands.do_move_to_link(link)
    assert doc.model.part(fourth.id).mass is None and not reports
    assert first.mass == Density(density=1200.0)


def test_tree_sides_and_joint_origins_at_link_frames() -> None:
    """Issue 16: a link or joint origin picked in the tree is a joint side; Add Joint Origin
    at Link Frame makes one per selected link in one undo step, and keeps one already
    there."""
    from rigidforge.app.mating import NOT_A_TREE_SIDE, empty_links, tree_side

    doc = Document()
    selection = Selection()
    commands = EditCommands(doc, selection, [].append)
    first = commands.do_add_link()
    second = commands.do_add_link()
    assert first is not None and second is not None
    assert empty_links(doc.model) == {first, second}
    side = tree_side(doc, first)
    assert isinstance(side, MatePick) and side.is_link_origin and side.link == first
    assert tree_side(doc, UUID(int=1)) == NOT_A_TREE_SIDE

    selection.set({first, second})
    assert commands.enabled()["link_frame_origin"]
    made = commands.do_link_frame_origin()
    assert len(made) == 2 and selection.ids == set(made)
    origin = tree_side(doc, made[0])
    assert isinstance(origin, MatePick) and origin.origin == made[0] and origin.link == first
    steps = doc.undo_stack.count()
    selection.set({first})
    assert commands.do_link_frame_origin() == [made[0]]  # kept, no new edit
    assert doc.undo_stack.count() == steps
    doc.undo_stack.undo()
    assert all(not lk.joint_origins for lk in doc.model.links)


def test_length_marks_follow_the_pose_and_skip_hidden_items() -> None:
    """Issue 17: View > Show Joint Lengths draws these, labelled in mm with one decimal."""
    from rigidforge.app.joints import length_label, length_marks
    from rigidforge.core.geometry import Pose
    from rigidforge.core.model import Joint, JointLimits, Link

    links = [Link(name=n) for n in ("body", "coxa", "femur")]
    limits = JointLimits(lower=-1.0, upper=1.0, effort=1.0, velocity=1.0)
    hip = Joint(
        name="hip",
        type=JointType.REVOLUTE,
        parent=links[0].id,
        child=links[1].id,
        origin=Pose(xyz=(0.1, 0.0, 0.0)),
        limits=limits,
    )
    knee = Joint(
        name="knee",
        type=JointType.REVOLUTE,
        parent=links[1].id,
        child=links[2].id,
        origin=Pose(xyz=(0.05276, 0.0, 0.0)),
        limits=limits,
    )
    model = RobotModel(name="leg", links=links, joints=[hip, knee])
    (mark,) = length_marks(model, {})
    assert mark.label == "52.8 mm" and np.allclose(mark.start, (0.1, 0.0, 0.0))
    (posed,) = length_marks(model, {hip.id: np.pi / 2})
    assert posed.label == mark.label and np.allclose(posed.end, (0.1, 0.05276, 0.0))
    assert length_marks(model, {}, hidden={links[1].id}) == []
    assert length_marks(model, {}, hidden={knee.id}) == []
    assert length_label(0.0) == "0.0 mm" and length_label(-1e-9) == "0.0 mm"
