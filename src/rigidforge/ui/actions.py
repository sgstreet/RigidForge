"""Edit actions: undo/redo and the model commands behind the Edit menu and tree menu (task 6).

Each action turns the current selection into one undoable ``ProjectDocument.execute`` call
built on ``rigidforge.core.edits``. Actions enable themselves from the selection. An edit the
model refuses (``EditError``) is reported through ``report`` and changes nothing.
"""

from collections.abc import Callable
from uuid import UUID

from PySide6.QtCore import QObject
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QInputDialog, QMenu, QWidget

from rigidforge.core import edits
from rigidforge.core.duplicate import duplicate_links
from rigidforge.core.model import RobotModel
from rigidforge.ui.document import ItemKind, ProjectDocument
from rigidforge.ui.duplicate_dialog import DuplicateDialog, DuplicateRequest
from rigidforge.ui.selection import SelectionModel


class EditActions(QObject):
    def __init__(
        self,
        document: ProjectDocument,
        selection: SelectionModel,
        report: Callable[[str], None],
        parent: QWidget,
    ) -> None:
        super().__init__(parent)
        self.document = document
        self.selection = selection
        self.report = report
        self._widget = parent
        stack = document.undo_stack
        self.undo = stack.createUndoAction(self, "&Undo")
        self.undo.setShortcut(QKeySequence.StandardKey.Undo)
        self.undo.setObjectName("action_undo")
        self.redo = stack.createRedoAction(self, "&Redo")
        self.redo.setShortcut(QKeySequence.StandardKey.Redo)
        self.redo.setObjectName("action_redo")
        self.add_link = self._action(
            "Add &Link", "action_add_link", self.do_add_link, "Ctrl+Shift+L"
        )
        self.make_link = self._action(
            "&Make Link from Selection", "action_make_link", self.do_make_link, "Ctrl+L"
        )
        self.unassign = self._action(
            "&Unassign Parts", "action_unassign", self.do_unassign, "Ctrl+U"
        )
        self.rename = self._action("Re&name...", "action_rename", self.do_rename, "F2")
        self.remove = self._action(
            "&Delete", "action_remove", self.do_remove, QKeySequence.StandardKey.Delete
        )
        self.duplicate = self._action(
            "D&uplicate...", "action_duplicate", self.do_duplicate, "Ctrl+D"
        )
        self.duplicate.setToolTip(
            "Copy the selected links with their joints, joint origins and parts, renamed"
        )
        self.group_links = self._action(
            "&Group Links", "action_group_links", self.do_group_links, "Ctrl+G"
        )
        self.group_links.setToolTip(
            "Put the selected links in a new link group, a folder in the tree (rename it with F2)"
        )
        self.ungroup = self._action("Ung&roup", "action_ungroup", self.do_ungroup, "Ctrl+Shift+G")
        self.ungroup.setToolTip(
            "Delete the selected link groups, keeping their links, or take the selected "
            "links out of their groups"
        )
        self.choose_duplicate: Callable[[RobotModel, list[UUID]], DuplicateRequest | None] = (
            self._ask_duplicate
        )
        """Shows the dialog; tests replace it."""
        selection.changed.connect(self.update_enabled)
        document.changed.connect(self.update_enabled)
        self.update_enabled()

    def _action(
        self,
        text: str,
        name: str,
        slot: Callable[[], object],
        shortcut: str | QKeySequence.StandardKey | None = None,
    ) -> QAction:
        action = QAction(text, self)
        action.setObjectName(name)
        if shortcut is not None:
            action.setShortcut(QKeySequence(shortcut))
        action.triggered.connect(lambda: slot())
        return action

    # -- selection helpers ---------------------------------------------------------------

    def _of_kind(self, kind: ItemKind, expand: bool = False) -> list[UUID]:
        """Selected items of one kind, in model order. With ``expand``, a selected link
        group stands for its links (task 26)."""
        doc = self.document
        m = doc.model
        origins = [o.id for link in m.links for o in link.joint_origins]
        ordered = [x.id for x in (*m.links, *m.joints, *m.parts, *m.link_groups)]
        ordered += origins
        chosen = doc.expand_groups(self.selection.ids) if expand else self.selection.ids
        return [i for i in ordered if i in chosen and doc.kind_of(i) == kind]

    def _grouped_links(self) -> list[UUID]:
        """Selected links that are in a link group."""
        model = self.document.model
        return [i for i in self._of_kind(ItemKind.LINK) if model.link_group_of(i) is not None]

    def update_enabled(self, *_: object) -> None:
        parts = self._of_kind(ItemKind.PART)
        self.make_link.setEnabled(bool(parts))
        assigned = [p for p in parts if (part := self.document.part(p)) and part.link]
        self.unassign.setEnabled(bool(assigned))
        self.remove.setEnabled(bool(self.selection.ids))
        self.rename.setEnabled(len(self.selection.ids) == 1)
        self.duplicate.setEnabled(bool(self._of_kind(ItemKind.LINK, expand=True)))
        self.group_links.setEnabled(bool(self._of_kind(ItemKind.LINK)))
        self.ungroup.setEnabled(bool(self._of_kind(ItemKind.LINK_GROUP) or self._grouped_links()))

    def _run[T](self, text: str, edit: Callable[[RobotModel], T]) -> T | None:
        try:
            return self.document.execute(text, edit)
        except edits.EditError as exc:
            self.report(f"{text}: {exc}")
            return None

    # -- actions -------------------------------------------------------------------------

    def do_add_link(self) -> UUID | None:
        link = self._run("Add link", lambda m: edits.add_link(m))
        if link is not None:
            self.selection.set({link.id})
            return link.id
        return None

    def _files_of(self, part_ids: list[UUID], link_id: UUID | None = None) -> set[str]:
        """The source files (by content) of these parts, plus those already in ``link_id``."""
        doc = self.document
        parts = [p for i in part_ids if (p := doc.part(i)) is not None]
        if link_id is not None:
            parts += doc.parts_of_link(link_id)
        return {f"{p.source.sha256}:{p.source.asset}" for p in parts}

    def _refuse_mixed(self, what: str, files: set[str]) -> bool:
        """The GUI keeps one STEP file per link (decided 2026-11-23); scripts and the core
        model still allow mixing. Returns True (and reports) when the edit would mix."""
        if len(files) <= 1:
            return False
        self.report(
            f"{what}: the parts come from {len(files)} files, and a link holds the parts of one "
            "STEP file. Combine them in CAD into one file, or make one link per file."
        )
        return True

    def do_make_link(self) -> UUID | None:
        parts = self._of_kind(ItemKind.PART)
        if self._refuse_mixed("Make link", self._files_of(parts)):
            return None
        link = self._run("Make link from selection", lambda m: edits.make_link_from_parts(m, parts))
        if link is not None:
            self.selection.set({link.id})
            return link.id
        return None

    def do_move_to_link(self, link_id: UUID) -> None:
        parts = self._of_kind(ItemKind.PART)
        name = self.document.display_name(link_id)
        if self._refuse_mixed(f"Move to {name}", self._files_of(parts, link_id)):
            return
        self._run(f"Move to {name}", lambda m: edits.assign_parts(m, parts, link_id))

    def do_unassign(self) -> None:
        parts = self._of_kind(ItemKind.PART)
        self._run("Unassign parts", lambda m: edits.assign_parts(m, parts, None))

    def do_remove(self) -> None:
        joints = self._of_kind(ItemKind.JOINT)
        links = self._of_kind(ItemKind.LINK)
        parts = self._of_kind(ItemKind.PART)
        origins = self._of_kind(ItemKind.JOINT_ORIGIN)
        groups = self._of_kind(ItemKind.LINK_GROUP)  # their links stay
        if not (joints or links or parts or origins or groups):
            return

        def edit(model: RobotModel) -> None:
            for group in groups:
                edits.remove_link_group(model, group)
            for origin in origins:  # before their links, which would take them along
                edits.remove_joint_origin(model, origin)
            for joint in joints:
                edits.remove_joint(model, joint)
            for link in links:
                edits.remove_link(model, link)
            edits.remove_parts(model, parts)

        count = len(joints) + len(links) + len(parts) + len(origins) + len(groups)
        self._run(f"Delete {count} item{'s' if count != 1 else ''}", edit)

    def do_rename(self, new_name: str | None = None) -> None:
        if len(self.selection.ids) != 1:
            return
        (item_id,) = self.selection.ids
        old = self.document.display_name(item_id)
        if new_name is None:
            new_name, ok = QInputDialog.getText(self._widget, "Rename", "Name:", text=old)
            if not ok:
                return
        new_name = new_name.strip()
        if new_name == old:
            return
        if self.document.kind_of(item_id) == ItemKind.JOINT_ORIGIN:
            self._run(f"Rename {old}", lambda m: edits.edit_joint_origin(m, item_id, name=new_name))
            return
        self._run(f"Rename {old}", lambda m: edits.set_fields(m, item_id, name=new_name))

    def _ask_duplicate(self, model: RobotModel, links: list[UUID]) -> DuplicateRequest | None:
        dialog = DuplicateDialog(model, links, self._widget)
        return dialog.request() if dialog.exec() == DuplicateDialog.DialogCode.Accepted else None

    def do_duplicate(self) -> list[UUID]:
        """Edit > Duplicate: copy the selected links (a selected link group stands for its
        links; optionally those below them too) as one undo step, then select the copies (a
        copied group rather than its links). Returns the new links."""
        links = self._of_kind(ItemKind.LINK, expand=True)
        if not links:
            return []
        request = self.choose_duplicate(self.document.model, links)
        if request is None:
            return []
        count = len(request.links)
        ids = self._run(
            f"Duplicate {count} link{'s' * (count != 1)}",
            lambda m: duplicate_links(m, request.links, request.rule),
        )
        if ids is None:
            return []
        copies = [ids[old] for old in request.links]
        model = self.document.model
        new_groups = {g.id for g in model.link_groups if g.id in set(ids.values())}
        in_new_group = {lid for g in model.link_groups if g.id in new_groups for lid in g.links}
        self.selection.set(new_groups | {c for c in copies if c not in in_new_group})
        return copies

    def do_group_links(self) -> UUID | None:
        """Edit > Group Links: a new link group of the selected links, then select it."""
        links = self._of_kind(ItemKind.LINK)
        if not links:
            return None
        group = self._run("Group links", lambda m: edits.add_link_group(m, links))
        if group is None:
            return None
        self.selection.set({group.id})
        return group.id

    def do_move_to_group(self, group_id: UUID) -> None:
        links = self._of_kind(ItemKind.LINK)
        name = self.document.display_name(group_id)
        self._run(f"Move to {name}", lambda m: edits.move_to_link_group(m, links, group_id))

    def do_ungroup(self) -> None:
        """Edit > Ungroup: delete the selected groups (keeping their links, which become
        the selection) and take the selected links out of their groups."""
        groups = self._of_kind(ItemKind.LINK_GROUP)
        links = self._grouped_links()
        if not (groups or links):
            return
        doc = self.document
        freed = doc.expand_groups(groups) | set(links)

        def edit(model: RobotModel) -> None:
            for group in groups:
                edits.remove_link_group(model, group)
            edits.move_to_link_group(model, links, None)

        self._run("Ungroup", edit)
        self.selection.set(freed & doc.all_ids())

    # -- menus ---------------------------------------------------------------------------

    def fill_edit_menu(self, menu: QMenu) -> None:
        menu.addAction(self.undo)
        menu.addAction(self.redo)
        menu.addSeparator()
        menu.addAction(self.add_link)
        menu.addAction(self.make_link)
        menu.addAction(self.unassign)
        menu.addSeparator()
        menu.addAction(self.duplicate)
        menu.addAction(self.group_links)
        menu.addAction(self.ungroup)
        menu.addAction(self.rename)
        menu.addAction(self.remove)
