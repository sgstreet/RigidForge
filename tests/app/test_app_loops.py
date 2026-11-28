"""Loop constraints in the app layer (M3 task 8): the command, Delete, Rename, undo; no Qt."""

from rigidforge.app.commands import EditCommands
from rigidforge.app.document import Document, ItemKind
from rigidforge.app.selection import Selection
from rigidforge.testing.four_bar import four_bar


def test_add_rename_delete_and_undo() -> None:
    doc, selection, reports = Document(), Selection(), []
    commands = EditCommands(doc, selection, reports.append)
    model = four_bar()
    model.loop_constraints.clear()
    doc.set_model(model)
    coupler_end = model.links[2].joint_origins[0].id
    rocker_top = model.links[3].joint_origins[0].id
    selection.set({coupler_end})
    assert not commands.enabled()["add_loop"]  # needs two origins
    selection.set({coupler_end, rocker_top})
    assert commands.enabled()["add_loop"]
    loop = commands.do_add_loop()
    assert loop is not None and selection.ids == {loop}
    assert doc.kind_of(loop) == ItemKind.LOOP_CONSTRAINT and loop in doc.all_ids()
    assert doc.display_name(loop) == "coupler_rocker_loop"
    frames = doc.loop_frames_world(doc.model.loop_constraints[0])
    assert frames is not None and abs(frames[0][0, 3] - 0.4) < 1e-12  # they meet at x = 0.4
    commands.ask_name = lambda old: "close"
    commands.do_rename()
    assert doc.display_name(loop) == "close"
    commands.do_remove()
    assert doc.model.loop_constraints == []
    doc.undo_stack.undo()
    assert [c.name for c in doc.model.loop_constraints] == ["close"]
    selection.set({rocker_top, model.links[3].id})
    assert not commands.enabled()["add_loop"]  # an origin and a link
    commands.do_add_loop()
    assert reports and "two joint origins" in reports[-1]
