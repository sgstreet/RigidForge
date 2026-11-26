"""Duplicate links and joints with rename (M2 task 22): plain copies, remapped references."""

import numpy as np
import pytest

from rigidforge.core import edits
from rigidforge.core.duplicate import RenameRule, duplicate_links, plan_duplicate, with_subtrees
from rigidforge.core.kinematics import link_world_transforms
from rigidforge.core.model import (
    Density,
)
from rigidforge.core.validation import Severity, validate
from rigidforge.testing.models import two_mount_leg

L1 = RenameRule(find="l1_", replace="r1_")


def test_with_subtrees_adds_every_link_below() -> None:
    model = two_mount_leg()
    body, coxa, femur = model.links
    assert with_subtrees(model, [coxa.id]) == [coxa.id, femur.id]
    assert with_subtrees(model, [body.id]) == [body.id, coxa.id, femur.id]


def test_a_leg_copy_hangs_off_the_same_mount_with_new_ids() -> None:
    model = two_mount_leg()
    body, coxa, femur = model.links
    ids = duplicate_links(model, [coxa.id, femur.id], L1)
    names = [lk.name for lk in model.links]
    assert names == ["body", "l1_coxa", "l1_femur", "r1_coxa", "r1_femur"]
    hip, knee = model.joints[2], model.joints[3]
    assert (hip.name, knee.name) == ("r1_hip", "r1_knee_joint")
    assert hip.parent == body.id and hip.child == ids[coxa.id]  # same parent, same mount
    assert hip.parent_origin == body.joint_origins[0].id
    copied_knee = model.link(ids[coxa.id]).joint_origins[0]
    assert copied_knee.name == "r1_knee" and copied_knee.id == ids[coxa.joint_origins[0].id]
    assert knee.parent == ids[coxa.id] and knee.child == ids[femur.id]
    assert knee.parent_origin == copied_knee.id  # remapped into the copy
    new_parts = model.parts[4:]
    assert [p.name for p in new_parts] == ["frame", "servo", "horn"]  # names kept
    assert {p.link for p in new_parts} == {ids[coxa.id], ids[femur.id]}
    assert new_parts[0].mass == Density(density=1270.0)
    assert all(p.source.asset == "leg.step" for p in new_parts)  # same assets
    (_, group) = model.mass_groups
    assert group.name == "servo" and group.parts == [new_parts[1].id, new_parts[2].id]
    all_ids = [x.id for x in (*model.links, *model.joints, *model.parts, *model.mass_groups)]
    assert len(set(all_ids)) == len(all_ids)
    world = link_world_transforms(model)
    assert np.allclose(world[ids[femur.id]], world[femur.id])  # on top of the original
    assert not [i for i in validate(model).issues if i.severity == Severity.ERROR]


def test_moving_the_copy_to_another_mount() -> None:
    model = two_mount_leg()
    body, coxa, _femur = model.links
    ids = duplicate_links(model, [coxa.id], L1)
    hip = next(j for j in model.joints if j.child == ids[coxa.id])
    edits.set_joint_parent_origin(model, hip.id, body.joint_origins[1].id)
    world = link_world_transforms(model)
    assert world[ids[coxa.id]][:3, 3] == pytest.approx((-0.05, 0.0, 0.0))
    assert world[coxa.id][:3, 3] == pytest.approx((0.05, 0.0, 0.0))  # the original stays
    with pytest.raises(edits.EditError, match="not on the joint's parent"):
        edits.set_joint_parent_origin(model, hip.id, coxa.joint_origins[0].id)
    edits.set_joint_parent_origin(model, hip.id, None)  # unlinked: stays where it is
    assert hip.parent_origin is None
    assert link_world_transforms(model)[ids[coxa.id]][:3, 3] == pytest.approx((-0.05, 0, 0))


def test_a_link_alone_does_not_take_its_child_joint() -> None:
    model = two_mount_leg()
    _body, coxa, femur = model.links
    ids = duplicate_links(model, [coxa.id], RenameRule(prefix="copy_"))
    assert femur.id not in ids  # the femur keeps its single parent
    assert [j.name for j in model.joints] == ["l1_hip", "l1_knee_joint", "copy_l1_hip"]
    assert len(model.mass_groups) == 1  # the group's parts were not copied


def test_name_problems_block_the_copy() -> None:
    model = two_mount_leg()
    _body, coxa, femur = model.links
    plan = plan_duplicate(model, [coxa.id, femur.id], RenameRule())  # names unchanged
    assert not plan.ok and "link name 'l1_coxa' is already used" in plan.problems
    with pytest.raises(edits.EditError, match="already used"):
        duplicate_links(model, [coxa.id], RenameRule(find="nothing", replace="x"))
    assert len(model.links) == 3  # nothing changed
    plan = plan_duplicate(
        model, [coxa.id, femur.id], RenameRule(find="l1_coxa", replace="l1_femur")
    )
    assert "link name 'l1_femur' is already used" in plan.problems
    plan = plan_duplicate(model, [coxa.id, femur.id], L1)
    assert plan.ok and plan.part_count == 3
    assert plan.links == (("l1_coxa", "r1_coxa"), ("l1_femur", "r1_femur"))
    assert plan.joint_origins == (("l1_knee", "r1_knee"),)
    with pytest.raises(edits.EditError, match="at least one link"):
        duplicate_links(model, [], L1)


def test_rename_rule() -> None:
    assert RenameRule("l1", "r2", "x_", "_y").apply("l1_coxa_l1") == "x_r2_coxa_r2_y"
    assert RenameRule(prefix="b_").apply("coxa") == "b_coxa"
