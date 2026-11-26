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
        self.add_link = self._action("Add &Link", "action_add_link", self.do_add_link)
        self.make_link = self._action(
            "&Make Link from Selection", "action_make_link", self.do_make_link, "Ctrl+L"
        )
        self.unassign = self._action("&Unassign Parts", "action_unassign", self.do_unassign)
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

    def _of_kind(self, kind: ItemKind) -> list[UUID]:
        doc = self.document
        origins = [o.id for link in doc.model.links for o in link.joint_origins]
        ordered = [x.id for x in (*doc.model.links, *doc.model.joints, *doc.model.parts)]
        ordered += origins
        chosen = self.selection.ids
        return [i for i in ordered if i in chosen and doc.kind_of(i) == kind]

    def update_enabled(self, *_: object) -> None:
        parts = self._of_kind(ItemKind.PART)
        self.make_link.setEnabled(bool(parts))
        assigned = [p for p in parts if (part := self.document.part(p)) and part.link]
        self.unassign.setEnabled(bool(assigned))
        self.remove.setEnabled(bool(self.selection.ids))
        self.rename.setEnabled(len(self.selection.ids) == 1)
        self.duplicate.setEnabled(bool(self._of_kind(ItemKind.LINK)))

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
        if not (joints or links or parts or origins):
            return

        def edit(model: RobotModel) -> None:
            for origin in origins:  # before their links, which would take them along
                edits.remove_joint_origin(model, origin)
            for joint in joints:
                edits.remove_joint(model, joint)
            for link in links:
                edits.remove_link(model, link)
            edits.remove_parts(model, parts)

        count = len(joints) + len(links) + len(parts) + len(origins)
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
        """Edit > Duplicate: copy the selected links (and, by default, those below them) as
        one undo step, then select the copies. Returns the new links."""
        links = self._of_kind(ItemKind.LINK)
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
        self.selection.set(set(copies))
        return copies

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
        menu.addAction(self.rename)
        menu.addAction(self.remove)

    def context_menu(self, parent: QWidget) -> QMenu:
        """The tree's right-click menu for the current selection."""
        menu = QMenu(parent)
        menu.addAction(self.make_link)
        links = self.document.model.links
        move = menu.addMenu("Move to Link")
        move.setEnabled(bool(links) and bool(self._of_kind(ItemKind.PART)))
        for link in links:
            action = move.addAction(link.name)
            action.triggered.connect(lambda _=False, lid=link.id: self.do_move_to_link(lid))
        menu.addAction(self.unassign)
        menu.addSeparator()
        menu.addAction(self.add_link)
        menu.addAction(self.duplicate)
        menu.addAction(self.rename)
        menu.addAction(self.remove)
        return menu
