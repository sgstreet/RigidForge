"""Edit actions: Qt ``QAction``s over the headless edit commands (task 6; split in task 27).

``rigidforge.app.commands`` holds the commands (``EDIT_COMMANDS``, ``EditCommands``): what
each does to the selection, and when it is enabled. ``EditActions`` is those commands with a
``QAction`` for each (``self.undo``, ``self.make_link`` and so on), enabled from the
selection and the undo stack, plus the Qt dialogs that ask for a name and for what to
duplicate.
"""

from collections.abc import Callable
from uuid import UUID

from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QInputDialog, QMenu, QWidget

from rigidforge.app.commands import (
    EDIT_COMMANDS,
    EDIT_MENU,
    CommandSpec,
    DuplicateRequest,
    EditCommands,
)
from rigidforge.core.model import RobotModel
from rigidforge.ui.document import ProjectDocument
from rigidforge.ui.duplicate_dialog import DuplicateDialog
from rigidforge.ui.selection import SelectionModel


def key_sequence(spec: CommandSpec) -> QKeySequence | None:
    if spec.standard_key is not None:
        return QKeySequence(getattr(QKeySequence.StandardKey, spec.standard_key))
    return QKeySequence(spec.shortcut) if spec.shortcut is not None else None


class EditActions(EditCommands):
    undo: QAction
    redo: QAction
    add_link: QAction
    make_link: QAction
    unassign: QAction
    rename: QAction
    remove: QAction
    duplicate: QAction
    group_links: QAction
    ungroup: QAction
    link_frame_origin: QAction

    def __init__(
        self,
        document: ProjectDocument,
        selection: SelectionModel,
        report: Callable[[str], None],
        parent: QWidget,
    ) -> None:
        super().__init__(document, selection, report, self._ask_duplicate, self._ask_name)
        self._widget = parent
        self.actions: dict[str, QAction] = {}
        for spec in EDIT_COMMANDS:
            action = QAction(spec.label, parent)
            action.setObjectName(spec.object_name)
            keys = key_sequence(spec)
            if keys is not None:
                action.setShortcut(keys)
            if spec.tooltip:
                action.setToolTip(spec.tooltip)
            run: Callable[[], object] = getattr(self, f"do_{spec.id}")
            action.triggered.connect(lambda _checked=False, run=run: run())
            self.actions[spec.id] = action
            setattr(self, spec.id, action)
        selection.changed.connect(self.update_enabled)
        document.changed.connect(self.update_enabled)
        document.undo_stack.on_changed.connect(self.update_enabled)
        self.update_enabled()

    def update_enabled(self, *_: object) -> None:
        for command, on in self.enabled().items():
            self.actions[command].setEnabled(on)
        stack = self.document.undo_stack
        for command, text in (("undo", stack.undo_text()), ("redo", stack.redo_text())):
            label = next(s.label for s in EDIT_COMMANDS if s.id == command)
            self.actions[command].setText(f"{label} {text}" if text else label)

    # -- Qt dialogs ----------------------------------------------------------------------

    def _ask_duplicate(self, model: RobotModel, links: list[UUID]) -> DuplicateRequest | None:
        dialog = DuplicateDialog(model, links, self._widget)
        return dialog.request() if dialog.exec() == DuplicateDialog.DialogCode.Accepted else None

    def _ask_name(self, old: str) -> str | None:
        new_name, ok = QInputDialog.getText(self._widget, "Rename", "Name:", text=old)
        return new_name if ok else None

    # -- menus ---------------------------------------------------------------------------

    def fill_edit_menu(self, menu: QMenu) -> None:
        for command in EDIT_MENU:
            if command is None:
                menu.addSeparator()
            else:
                menu.addAction(self.actions[command])
