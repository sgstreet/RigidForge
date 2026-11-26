"""Undoable commands and edit actions (M2 task 6), headless."""

from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from pytestqt.qtbot import QtBot

from rigidforge.core import edits
from rigidforge.core.model import JointType
from rigidforge.jobs import LoadedStep, load_step
from rigidforge.ui.document import ProjectDocument

pytestmark = pytest.mark.gui

HEXAPOD = Path(__file__).parent.parent / "data" / "hexapod-leg"


@pytest.fixture(scope="module")
def servo() -> LoadedStep:
    return load_step(HEXAPOD / "xl330-Body.step")


def _doc(servo: LoadedStep) -> ProjectDocument:
    doc = ProjectDocument()
    doc.add_step(servo, HEXAPOD / "xl330-Body.step")
    return doc


def test_undo_redo_restore_model_equality(servo: LoadedStep) -> None:
    doc = _doc(servo)
    snapshots = [doc.model.model_copy(deep=True)]
    parts = [p.id for p in doc.model.parts]
    base = doc.execute("make", lambda m: edits.make_link_from_parts(m, parts[:8], "base"))
    snapshots.append(doc.model.model_copy(deep=True))
    arm = doc.execute("make", lambda m: edits.make_link_from_parts(m, parts[8:], "arm"))
    snapshots.append(doc.model.model_copy(deep=True))
    doc.execute("joint", lambda m: edits.add_joint(m, base.id, arm.id, JointType.FIXED))
    snapshots.append(doc.model.model_copy(deep=True))
    doc.execute("rename", lambda m: edits.set_fields(m, arm.id, name="forearm"))
    snapshots.append(doc.model.model_copy(deep=True))
    stack = doc.undo_stack
    assert stack.count() == 5  # the import is undoable too
    for expected in reversed(snapshots[:-1]):
        stack.undo()
        assert doc.model == expected
    stack.undo()
    assert doc.model.parts == []
    for expected in snapshots:
        stack.redo()
        assert doc.model == expected


def test_refused_edit_changes_nothing(servo: LoadedStep) -> None:
    doc = _doc(servo)
    before, count = doc.model.model_copy(deep=True), doc.undo_stack.count()
    with pytest.raises(edits.EditError):
        doc.execute("bad", lambda m: edits.make_link_from_parts(m, []))
    assert doc.model == before and doc.undo_stack.count() == count


def test_merge_key_folds_consecutive_edits(servo: LoadedStep) -> None:
    doc = _doc(servo)
    link = doc.execute("add", lambda m: edits.add_link(m, "a"))
    for name in ("b", "bc", "bcd"):
        doc.execute("rename", lambda m, n=name: edits.set_fields(m, link.id, name=n), "name")
    assert doc.undo_stack.count() == 3
    doc.undo_stack.undo()
    assert doc.link(link.id) is not None and doc.link(link.id).name == "a"  # type: ignore[union-attr]


def test_changed_fires_on_undo_and_redo(servo: LoadedStep) -> None:
    doc = _doc(servo)
    fired: list[None] = []
    doc.changed.connect(lambda: fired.append(None))
    doc.execute("add", lambda m: edits.add_link(m))
    doc.undo_stack.undo()
    doc.undo_stack.redo()
    assert len(fired) == 3


# --- through the window's actions ----------------------------------------------------------


def _window(qtbot: QtBot):  # type: ignore[no-untyped-def]
    from rigidforge.ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    window.import_step(HEXAPOD / "xl330-Body.step")
    qtbot.waitUntil(lambda: bool(window.document.model.parts), timeout=60_000)
    return window


def test_make_link_from_a_whole_file(qtbot: QtBot) -> None:
    window = _window(qtbot)
    actions, doc = window.edit_actions, window.document
    assert not actions.make_link.isEnabled()
    window.selection.set({p.id for p in doc.model.parts})
    assert actions.make_link.isEnabled() and not actions.unassign.isEnabled()
    before = {d.part_id: d.transform for d in doc.part_displays()}
    link_id = actions.do_make_link()
    assert link_id is not None and window.selection.ids == {link_id}
    assert len(doc.parts_of_link(link_id)) == 16 and doc.unassigned_parts() == []
    after = {d.part_id: d.transform for d in doc.part_displays()}
    assert all(
        (before[k] == after[k]).all() or abs(before[k] - after[k]).max() < 1e-12 for k in before
    )
    model = window.tree.model()
    assert model.index(0, 0).data() == "Links (1)"
    assert window.windowTitle() == "RigidForge *"
    actions.undo.trigger()
    assert doc.model.links == [] and len(doc.unassigned_parts()) == 16
    actions.redo.trigger()
    assert len(doc.model.links) == 1


def test_move_unassign_rename_and_delete(qtbot: QtBot) -> None:
    window = _window(qtbot)
    actions, doc = window.edit_actions, window.document
    parts = doc.model.parts
    window.selection.set({parts[0].id})
    link_a = actions.do_make_link()
    link_b = actions.do_add_link()
    assert link_a and link_b
    window.selection.set({parts[1].id, parts[2].id})
    actions.do_move_to_link(link_b)
    assert {p.id for p in doc.parts_of_link(link_b)} == {parts[1].id, parts[2].id}
    window.selection.set({parts[1].id})
    assert actions.unassign.isEnabled()
    actions.do_unassign()
    assert doc.part(parts[1].id).link is None  # type: ignore[union-attr]
    window.selection.set({link_b})
    actions.do_rename("forearm")
    assert doc.display_name(link_b) == "forearm"
    window.selection.set({link_a})
    actions.do_rename("forearm")  # taken: refused and logged
    assert "already used" in window.log_view.toPlainText()
    window.selection.set({link_b, parts[3].id})
    actions.do_remove()
    assert doc.link(link_b) is None and doc.part(parts[3].id) is None
    assert doc.part(parts[2].id).link is None  # type: ignore[union-attr]
    assert window.selection.ids == frozenset()  # pruned
    window.selection.set({parts[2].id})
    menu = window.context_menu("tree")
    assert [a.text() for a in menu.actions() if a.text()][:2] == [
        "&Make Link from Selection",
        "Move to Link",
    ]


def test_the_gui_keeps_one_file_per_link(qtbot: QtBot) -> None:
    window = _window(qtbot)
    window.import_step(HEXAPOD / "coxa-frame.step")
    qtbot.waitUntil(lambda: len(window.document.model.parts) == 17, timeout=60_000)
    doc, actions = window.document, window.edit_actions
    servo = [p.id for p in doc.model.parts if "xl330" in p.source.asset]
    coxa = [p.id for p in doc.model.parts if "coxa" in p.source.asset]
    window.selection.set({servo[0], coxa[0]})
    assert actions.do_make_link() is None
    assert doc.model.links == [] and "from 2 files" in window.log_view.toPlainText()
    window.selection.set(set(servo))
    link = actions.do_make_link()
    assert link is not None
    window.selection.set(set(coxa))
    count = doc.undo_stack.count()
    actions.do_move_to_link(link)  # would mix files: refused
    assert doc.undo_stack.count() == count
    assert all(doc.part(p).link is None for p in coxa)  # type: ignore[union-attr]
