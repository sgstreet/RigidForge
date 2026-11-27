"""Link groups (M2 task 26): named folders of links, organisational only (schema 7)."""

import pytest

from rigidforge.core import edits
from rigidforge.core.duplicate import RenameRule, duplicate_links, plan_duplicate
from rigidforge.core.model import LinkGroup, RobotModel
from rigidforge.core.project import MIGRATIONS
from rigidforge.core.validation import IssueCode, Severity, validate
from rigidforge.testing.models import two_mount_leg


def _leg_group(model: RobotModel, name: str = "leg 1") -> LinkGroup:
    _body, coxa, femur = model.links
    return edits.add_link_group(model, [femur.id, coxa.id], name)


def test_add_link_group_keeps_model_order_and_one_group_per_link() -> None:
    model = two_mount_leg()
    body, coxa, femur = model.links
    group = _leg_group(model)
    assert group.links == [coxa.id, femur.id]  # model order, not selection order
    assert model.link_group_of(coxa.id) is group
    other = edits.add_link_group(model, [femur.id, body.id], "other")
    assert group.links == [coxa.id] and other.links == [body.id, femur.id]
    with pytest.raises(edits.EditError, match="already used"):
        edits.add_link_group(model, [body.id], "leg 1")


def test_suggested_group_names() -> None:
    model = two_mount_leg()
    _body, coxa, femur = model.links
    assert edits.suggest_group_name(model, [coxa.id, femur.id]) == "l1"
    assert edits.suggest_group_name(model, [coxa.id]) == "group"
    edits.add_link_group(model, [coxa.id, femur.id])
    assert model.link_groups[0].name == "l1"
    assert edits.suggest_group_name(model, [coxa.id, femur.id]) == "l1_2"


def test_move_and_ungroup() -> None:
    model = two_mount_leg()
    body, coxa, femur = model.links
    group = _leg_group(model)
    edits.move_to_link_group(model, [body.id], group.id)
    assert group.links == [body.id, coxa.id, femur.id]
    edits.move_to_link_group(model, [coxa.id], None)
    assert group.links == [body.id, femur.id] and model.link_group_of(coxa.id) is None


def test_deleting_a_group_keeps_its_links_and_deleting_a_link_leaves_the_group() -> None:
    model = two_mount_leg()
    _body, coxa, femur = model.links
    group = _leg_group(model)
    edits.remove_link(model, coxa.id)
    assert group.links == [femur.id]
    edits.remove_link_group(model, group.id)
    assert model.link_groups == [] and femur.id in {lk.id for lk in model.links}


def test_rename_group_through_set_fields() -> None:
    model = two_mount_leg()
    group = _leg_group(model)
    _body, coxa, _femur = model.links
    edits.add_link_group(model, [coxa.id], "other")
    edits.set_fields(model, group.id, name="front left")
    assert group.name == "front left"
    with pytest.raises(edits.EditError, match="already used"):
        edits.set_fields(model, group.id, name="other")


def test_duplicating_a_whole_group_makes_a_renamed_group() -> None:
    model = two_mount_leg()
    _body, coxa, femur = model.links
    group = _leg_group(model)
    rule = RenameRule(find="l1_", replace="r1_")
    plan = plan_duplicate(model, group.links, rule)
    assert plan.link_groups == (("leg 1", "leg 2"),)  # the rule leaves it: counted up
    ids = duplicate_links(model, group.links, rule)
    copy = model.link_groups[1]
    assert copy.name == "leg 2" and copy.id == ids[group.id]
    assert copy.links == [ids[coxa.id], ids[femur.id]]
    assert group.links == [coxa.id, femur.id]  # the original is unchanged


def test_the_rule_renames_a_group_when_it_matches() -> None:
    model = two_mount_leg()
    group = _leg_group(model, "l1_leg")
    duplicate_links(model, group.links, RenameRule(find="l1_", replace="r1_"))
    assert [g.name for g in model.link_groups] == ["l1_leg", "r1_leg"]


def test_copying_part_of_a_group_makes_no_group() -> None:
    model = two_mount_leg()
    _body, coxa, _femur = model.links
    _leg_group(model)
    duplicate_links(model, [coxa.id], RenameRule(find="l1_", replace="r1_"))
    assert len(model.link_groups) == 1 and len(model.link_groups[0].links) == 2


def test_bad_link_groups_are_warnings() -> None:
    model = two_mount_leg()
    _body, coxa, _femur = model.links
    model.link_groups = [
        LinkGroup(name="a", links=[coxa.id]),
        LinkGroup(name="a", links=[coxa.id, model.parts[0].id]),
        LinkGroup(name=" "),
    ]
    issues = [i for i in validate(model).issues if i.code == IssueCode.BAD_LINK_GROUP]
    messages = " | ".join(i.message for i in issues)
    assert "listed twice" in messages and "do not exist" in messages
    assert "in link groups 'a' and 'a'" not in messages  # same name: one complaint, above
    assert "empty name" in messages
    assert all(i.severity == Severity.WARNING for i in issues)


def test_migration_v6_to_v7_adds_no_groups() -> None:
    assert MIGRATIONS[6]({})["link_groups"] == []
