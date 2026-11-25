"""The Validation dock (M2 task 11): every problem with the model, live.

``set_issues`` shows ``core.validation``'s report plus the mass-property issues from
``physics.live``, errors first. Clicking an issue selects its subject (a link, joint, part
or joint origin) when it still exists.
"""

from collections.abc import Callable, Iterable
from uuid import UUID

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from rigidforge.core.validation import Issue, Severity
from rigidforge.ui.selection import SelectionModel

EMPTY_TEXT = "No problems found."
_SUBJECT = Qt.ItemDataRole.UserRole


class ValidationPanel(QWidget):
    count_changed = Signal(int, int)
    """(errors, warnings) after each update."""

    def __init__(
        self,
        selection: SelectionModel,
        exists: Callable[[UUID], bool],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("validation_panel")
        self._selection = selection
        self._exists = exists
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.list = QListWidget()
        self.list.setObjectName("validation_list")
        self.list.setWordWrap(True)
        self.list.itemClicked.connect(self._on_clicked)
        layout.addWidget(self.list)
        self.issues: tuple[Issue, ...] = ()
        self.set_issues(())

    def set_issues(self, issues: Iterable[Issue]) -> None:
        ordered = sorted(issues, key=lambda i: i.severity is not Severity.ERROR)
        self.issues = tuple(ordered)
        self.list.clear()
        if not ordered:
            item = QListWidgetItem(EMPTY_TEXT)
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(item)
        for issue in ordered:
            label = "Error" if issue.severity is Severity.ERROR else "Warning"
            item = QListWidgetItem(f"{label}: {issue.message}")
            item.setData(_SUBJECT, issue.subject)
            item.setToolTip(f"{issue.code.value}\nClick to select the item it is about.")
            self.list.addItem(item)
        errors = sum(1 for i in ordered if i.severity is Severity.ERROR)
        self.count_changed.emit(errors, len(ordered) - errors)

    def _on_clicked(self, item: QListWidgetItem) -> None:
        subject = item.data(_SUBJECT)
        if isinstance(subject, UUID) and self._exists(subject):
            self._selection.set({subject})
