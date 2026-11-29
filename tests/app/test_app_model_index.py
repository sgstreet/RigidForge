"""Id lookups and snapshots that stay fast on large models (M4 task 5)."""

from rigidforge.app.document import Document
from rigidforge.app.model_index import ModelIndex
from rigidforge.app.undo import snapshot
from rigidforge.app.visibility import Visibility
from rigidforge.core import edits
from rigidforge.core.model import Extensions
from rigidforge.testing.models import two_mount_leg


def test_the_index_follows_the_model() -> None:
    model = two_mount_leg()
    index = ModelIndex()
    part, link, joint = model.parts[0], model.links[0], model.joints[0]
    assert index.part(model, part.id) is part
    assert index.link(model, link.id) is link and index.joint(model, joint.id) is joint
    added = edits.add_link(model)  # grown in place
    assert index.link(model, added.id) is added
    model.parts = model.parts[1:]  # a list replaced
    assert index.part(model, part.id) is None
    other = snapshot(model)  # another model object
    assert index.link(other, added.id) is other.links[-1]


def test_document_lookups_after_edits_and_undo() -> None:
    doc = Document()
    doc.set_model(two_mount_leg())
    link = doc.execute("add", lambda m: edits.add_link(m))
    assert doc.link(link.id) is doc.model.links[-1]
    doc.undo_stack.undo()
    assert doc.link(link.id) is None
    doc.undo_stack.redo()
    assert doc.link(link.id) is doc.model.links[-1]
    part = doc.model.parts[0]
    assert doc.part(part.id) is part


def test_snapshot_is_equal_and_independent() -> None:
    model = two_mount_leg()
    model.extensions = Extensions.model_validate({"future": {"a": [1, 2]}})
    copy = snapshot(model)
    assert copy == model and copy is not model
    assert copy.parts[0] is not model.parts[0] and copy.parts[0].placement is not None
    copy.parts[0].name = "changed"
    assert model.parts[0].name != "changed"


def test_visibility_without_a_search_per_part() -> None:
    model = two_mount_leg()
    vis = Visibility()
    shown = {p.id for p in model.parts}
    assert vis.visible_parts(model) == shown
    part = model.parts[0]
    vis.set_hidden([part.id])
    assert not vis.is_shown(model, part.id) and vis.visible_parts(model) == shown - {part.id}
    link = next(p.link for p in model.parts if p.link is not None)
    vis.set_hidden([link])
    hidden = {p.id for p in model.parts if p.link == link}
    assert vis.visible_parts(model) == shown - hidden
    assert all(not vis.is_shown(model, pid) for pid in hidden)
