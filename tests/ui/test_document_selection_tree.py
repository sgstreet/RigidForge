"""Document, selection model and project tree (M2 task 4), headless."""

from pathlib import Path
from uuid import uuid4

import numpy as np
import pytest

pytest.importorskip("PySide6")

from pytestqt.qtbot import QtBot

from rigidforge.core.model import Joint, JointType, Link
from rigidforge.core.project import ASSETS_DIR
from rigidforge.jobs import LoadedStep, load_step
from rigidforge.ui.document import ItemKind, ProjectDocument
from rigidforge.ui.project_tree import ProjectTree
from rigidforge.ui.selection import SelectionModel

pytestmark = pytest.mark.gui

HEXAPOD = Path(__file__).parent.parent / "data" / "hexapod-leg"


@pytest.fixture(scope="module")
def servo() -> LoadedStep:
    return load_step(HEXAPOD / "xl330-Body.step")


def test_import_makes_unassigned_parts_with_geometry(servo: LoadedStep) -> None:
    doc = ProjectDocument()
    changes: list[None] = []
    doc.changed.connect(lambda: changes.append(None))
    ids = doc.add_step(servo, HEXAPOD / "xl330-Body.step")
    assert len(ids) == 16 and changes == [None]
    assert all(doc.kind_of(i) == ItemKind.PART for i in ids)
    assert len(doc.unassigned_parts()) == 16
    (asset,) = doc.pending_assets  # no project dir: copied on first save
    assert doc.model.parts[0].source.asset == asset
    assert doc.model.parts[0].source.sha256 == servo.sha256
    displays = doc.part_displays()
    assert [d.part_id for d in displays] == ids
    for display, leaf in zip(displays, servo.leaves, strict=True):
        assert np.allclose(display.transform, leaf.transform, atol=1e-12)
        assert display.mesh is servo.product_of(leaf).mesh


def test_import_into_a_project_copies_the_asset(tmp_path: Path, servo: LoadedStep) -> None:
    doc = ProjectDocument(tmp_path)
    doc.add_step(servo, HEXAPOD / "xl330-Body.step")
    assert doc.pending_assets == {}
    asset = doc.model.parts[0].source.asset
    assert (tmp_path / ASSETS_DIR / asset).is_file()


def test_parts_in_links_follow_the_link_frame(servo: LoadedStep) -> None:
    doc = ProjectDocument()
    ids = doc.add_step(servo, HEXAPOD / "xl330-Body.step")
    base, arm = Link(name="base"), Link(name="arm")
    from rigidforge.core.geometry import Pose

    joint = Joint(
        name="j",
        type=JointType.FIXED,
        parent=base.id,
        child=arm.id,
        origin=Pose(xyz=(0.0, 0.0, 0.5)),
    )
    before = next(d for d in doc.part_displays() if d.part_id == ids[0]).transform
    doc.model.links += [base, arm]
    doc.model.joints.append(joint)
    doc.model.parts[0].link = arm.id
    doc.changed.emit()
    after = next(d for d in doc.part_displays() if d.part_id == ids[0]).transform
    assert np.allclose(after[:3, 3] - before[:3, 3], (0.0, 0.0, 0.5))
    assert doc.parts_of_link(arm.id)[0].id == ids[0]
    assert len(doc.unassigned_parts()) == 15


def test_selection_model_emits_only_on_change(qtbot: QtBot) -> None:
    selection = SelectionModel()
    seen: list[frozenset[object]] = []
    selection.changed.connect(seen.append)
    a, b = uuid4(), uuid4()
    selection.set([a])
    selection.set([a])
    selection.toggle(b)
    selection.toggle(a)
    selection.prune([a])
    selection.clear()
    assert seen == [frozenset({a}), frozenset({a, b}), frozenset({b}), frozenset()]


def _tree(qtbot: QtBot, servo: LoadedStep) -> tuple[ProjectDocument, SelectionModel, ProjectTree]:
    doc = ProjectDocument()
    selection = SelectionModel()
    tree = ProjectTree(doc, selection)
    qtbot.addWidget(tree)
    doc.add_step(servo, HEXAPOD / "xl330-Body.step")
    return doc, selection, tree


def _group_titles(tree: ProjectTree) -> list[str]:
    model = tree.model()
    return [model.index(r, 0).data() for r in range(model.rowCount())]


def test_tree_lists_groups_and_items(qtbot: QtBot, servo: LoadedStep) -> None:
    doc, _, tree = _tree(qtbot, servo)
    assert _group_titles(tree) == ["Links (0)", "Joints (0)", "Unassigned parts (16)"]
    base, arm = Link(name="base"), Link(name="arm")
    doc.model.links += [base, arm]
    doc.model.joints.append(Joint(name="j", type=JointType.FIXED, parent=base.id, child=arm.id))
    doc.model.parts[0].link = arm.id
    doc.changed.emit()
    assert _group_titles(tree) == ["Links (2)", "Joints (1)", "Unassigned parts (15)"]
    model = tree.model()
    links = model.index(0, 0)
    assert model.index(1, 0, links).data() == "arm"
    assert model.index(0, 0, model.index(1, 0, links)).data() == doc.model.parts[0].name
    assert "base \u2192 arm" in model.index(0, 0, model.index(1, 0)).data()
    assert tree.isExpanded(links)


def test_tree_selection_drives_the_model_and_back(qtbot: QtBot, servo: LoadedStep) -> None:
    doc, selection, tree = _tree(qtbot, servo)
    parts = doc.model.parts
    seen: list[frozenset[object]] = []
    selection.changed.connect(seen.append)
    selection.set({parts[1].id, parts[4].id})
    assert tree.selected_ids() == {parts[1].id, parts[4].id}
    assert len(seen) == 1  # the tree did not echo it back
    tree.clearSelection()
    assert selection.ids == frozenset()
    model = tree.model()
    unassigned = model.index(2, 0)
    tree.selectionModel().select(
        model.index(3, 0, unassigned), tree.selectionModel().SelectionFlag.Select
    )
    assert selection.ids == {parts[3].id}
    group_flags = model.flags(unassigned)
    assert not group_flags & group_flags.ItemIsSelectable


def test_rebuild_keeps_selection_and_collapsed_groups(qtbot: QtBot, servo: LoadedStep) -> None:
    doc, selection, tree = _tree(qtbot, servo)
    target = doc.model.parts[7].id
    selection.set({target})
    tree.collapse(tree.model().index(1, 0))  # the user collapses "Joints"
    doc.changed.emit()
    assert tree.selected_ids() == {target}
    assert not tree.isExpanded(tree.model().index(1, 0))
    assert tree.isExpanded(tree.model().index(2, 0))
