"""Document, selection model and project tree (M2 task 4), headless."""

from pathlib import Path
from uuid import uuid4

import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QModelIndex, Qt
from pytestqt.qtbot import QtBot

from rigidforge.core.model import Joint, JointType, Link
from rigidforge.core.project import ASSETS_DIR
from rigidforge.core.store import FolderStore, shared_assets_dir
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
    (asset,) = doc.asset_files  # untitled: a copy in the shared asset folder until saved
    assert doc.asset_files[asset].parent == shared_assets_dir()
    assert doc.model.parts[0].source.asset == asset
    assert doc.model.parts[0].source.sha256 == servo.sha256
    displays = doc.part_displays()
    assert [d.part_id for d in displays] == ids
    for display, leaf in zip(displays, servo.leaves, strict=True):
        assert np.allclose(display.transform, leaf.transform, atol=1e-12)
        assert display.mesh is servo.product_of(leaf).mesh


def test_import_into_a_project_copies_the_asset(tmp_path: Path, servo: LoadedStep) -> None:
    doc = ProjectDocument(FolderStore(tmp_path))
    doc.add_step(servo, HEXAPOD / "xl330-Body.step")
    asset = doc.model.parts[0].source.asset
    assert (tmp_path / ASSETS_DIR / asset).is_file()  # a folder: into its assets/ at once
    assert doc.asset_files == {asset: tmp_path.resolve() / ASSETS_DIR / asset}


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
    arm_row = model.index(1, 0, links)
    # one file only: no file level under the link, the tooltip names the file
    assert model.index(0, 0, arm_row).data() == "XL330_DC15_A01_CASE_M:1"
    assert "xl330-Body.step" in arm_row.data(Qt.ItemDataRole.ToolTipRole)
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
    file_node = model.index(0, 0, unassigned)
    tree.selectionModel().select(
        model.index(3, 0, file_node), tree.selectionModel().SelectionFlag.Select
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


def _children(tree: ProjectTree, index: QModelIndex) -> list[str]:
    model = tree.model()
    return [model.index(r, 0, index).data() for r in range(model.rowCount(index))]


def test_unassigned_parts_are_grouped_by_file_and_assembly(qtbot: QtBot, servo: LoadedStep) -> None:
    doc, _, tree = _tree(qtbot, servo)
    doc.add_step(load_step(HEXAPOD / "coxa-frame.step"), HEXAPOD / "coxa-frame.step")
    model = tree.model()
    unassigned = model.index(2, 0)
    assert _children(tree, unassigned) == ["xl330-Body.step (16)", "coxa-frame.step (1)"]
    servo_node = model.index(0, 0, unassigned)
    rows = _children(tree, servo_node)
    assert rows[:3] == [
        "XL330_DC15_A01_CASE_M:1",
        "XL330_DC15_A01_CASE_F:1",
        "XL330_DC15_A01_CASE_B:1",
    ]
    assert rows[-2:] == ["XL330_B3B_EH:1 (4)", "XL330_B3B_EH:2 (4)"]
    connector = model.index(len(rows) - 2, 0, servo_node)
    assert _children(tree, connector) == ["shell:1", "pin:1", "pin:2", "pin:3"]
    assert tree.isExpanded(servo_node) and not tree.isExpanded(connector)
    coxa = model.index(1, 0, unassigned)
    assert _children(tree, coxa) == [doc.model.parts[-1].name]  # single shape: no instance path


def test_selecting_a_node_selects_all_its_parts(qtbot: QtBot, servo: LoadedStep) -> None:
    doc, selection, tree = _tree(qtbot, servo)
    model = tree.model()
    servo_node = model.index(0, 0, model.index(2, 0))
    flag = tree.selectionModel().SelectionFlag.ClearAndSelect
    tree.selectionModel().select(servo_node, flag)
    assert selection.ids == {p.id for p in doc.model.parts}
    assert tree.selected_ids() == selection.ids  # shown as the 16 part rows
    assert not tree.selectionModel().isSelected(servo_node)
    connector = model.index(model.rowCount(servo_node) - 1, 0, servo_node)
    tree.selectionModel().select(connector, flag)
    assert selection.ids == {p.id for p in doc.model.parts[-4:]}
    assert tree.isExpanded(connector)  # its parts are revealed


def test_selection_from_the_view_reveals_collapsed_parts(qtbot: QtBot, servo: LoadedStep) -> None:
    doc, selection, tree = _tree(qtbot, servo)
    pin = doc.model.parts[-1]
    selection.set({pin.id})
    assert tree.selected_ids() == {pin.id}
    (item,) = tree._items[pin.id]
    assert tree.isExpanded(item.parent().index())


def test_user_expansion_survives_rebuild(qtbot: QtBot, servo: LoadedStep) -> None:
    doc, _, tree = _tree(qtbot, servo)
    model = tree.model()
    servo_node = model.index(0, 0, model.index(2, 0))
    connector = model.index(model.rowCount(servo_node) - 1, 0, servo_node)
    tree.expand(connector)
    tree.collapse(servo_node)
    doc.changed.emit()
    servo_node = model.index(0, 0, model.index(2, 0))
    connector = model.index(model.rowCount(servo_node) - 1, 0, servo_node)
    assert not tree.isExpanded(servo_node)
    assert tree.isExpanded(connector)


def test_empty_links_are_marked(qtbot: QtBot, servo: LoadedStep) -> None:
    from rigidforge.core import edits

    doc, _, tree = _tree(qtbot, servo)
    first = doc.model.parts[0].id
    full = doc.execute("make", lambda m: edits.make_link_from_parts(m, [first], "full"))
    doc.execute("add", lambda m: edits.add_link(m, "tool"))
    model = tree.model()
    links = model.index(0, 0)
    assert _children(tree, links) == ["full", "tool (empty)"]
    assert "no mass" in model.index(1, 0, links).data(Qt.ItemDataRole.ToolTipRole)
    doc.execute("move", lambda m: edits.assign_parts(m, [first], None))
    assert _children(tree, model.index(0, 0)) == ["full (empty)", "tool (empty)"]
    assert full.name == "full"


def test_a_link_keeps_the_file_hierarchy(qtbot: QtBot, servo: LoadedStep) -> None:
    from rigidforge.core import edits

    doc, selection, tree = _tree(qtbot, servo)
    parts = [p.id for p in doc.model.parts]
    link = doc.execute("make", lambda m: edits.make_link_from_parts(m, parts))
    model = tree.model()
    link_row = model.index(0, 0, model.index(0, 0))
    assert link_row.data() == "xl330-Body"  # named after the file, which is not repeated
    rows = _children(tree, link_row)
    assert rows[:3] == [
        "XL330_DC15_A01_CASE_M:1",
        "XL330_DC15_A01_CASE_F:1",
        "XL330_DC15_A01_CASE_B:1",
    ]
    assert rows[-2:] == ["XL330_B3B_EH:1 (4)", "XL330_B3B_EH:2 (4)"]
    connector = model.index(len(rows) - 1, 0, link_row)
    assert tree.isExpanded(link_row) and not tree.isExpanded(connector)
    tree.selectionModel().select(connector, tree.selectionModel().SelectionFlag.ClearAndSelect)
    assert selection.ids == set(parts[-4:])
    assert all(doc.part(p).link == link.id for p in parts)  # type: ignore[union-attr]
    tree.expand(connector)  # remembered across rebuilds
    doc.changed.emit()
    link_row = model.index(0, 0, model.index(0, 0))
    assert tree.isExpanded(model.index(model.rowCount(link_row) - 1, 0, link_row))


def test_a_mixed_link_from_a_script_still_shows_without_file_rows(
    qtbot: QtBot, servo: LoadedStep
) -> None:
    from rigidforge.core import edits

    doc, _, tree = _tree(qtbot, servo)
    doc.add_step(load_step(HEXAPOD / "coxa-frame.step"), HEXAPOD / "coxa-frame.step")
    every = [p.id for p in doc.model.parts]
    doc.execute("make", lambda m: edits.make_link_from_parts(m, every, "coxa"))  # core allows it
    model = tree.model()
    link_row = model.index(0, 0, model.index(0, 0))
    rows = _children(tree, link_row)
    assert not any(r.endswith(".step (16)") or r.endswith(".step (1)") for r in rows)
    assert "XL330_B3B_EH:1 (4)" in rows and len(rows) == 11  # 8 + 2 connectors + coxa frame
    tip = link_row.data(Qt.ItemDataRole.ToolTipRole)
    assert "xl330-Body.step" in tip and "coxa-frame.step" in tip


def test_group_headings_use_the_heading_weight(qtbot: QtBot, servo: LoadedStep) -> None:
    """M4 task 9, item 3: the tree's headings take the panel titles' weight, and the tree's
    own family and size."""
    from rigidforge.ui.style import HEADING_WEIGHT

    _doc, _sel, tree = _tree(qtbot, servo)
    model = tree.model()
    for row in range(model.rowCount()):
        font = model.index(row, 0).data(Qt.ItemDataRole.FontRole)
        assert font.weight() == HEADING_WEIGHT
        resolved = font.resolve(tree.font())
        assert resolved.family() == tree.font().family()
        assert resolved.pointSizeF() == tree.font().pointSizeF()
