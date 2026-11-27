"""Edit > Duplicate: copy links with their joints, joint origins and parts (M2 task 22).

The dialog collects a ``RenameRule`` (find and replace, prefix, suffix) and whether the
links below the selection come too (off by default), and previews every new name with
``plan_duplicate``.
Name clashes are listed and keep Duplicate disabled. The copy is one undo step
(``core.duplicate.duplicate_links``); a joint into the selection from outside is copied
too, so the copy hangs off the same parent, ready to be moved with the joint's Parent
origin choice. The window's ``choose_duplicate`` shows the dialog; tests replace it.
"""

from dataclasses import dataclass
from uuid import UUID

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from rigidforge.core.duplicate import RenameRule, plan_duplicate, with_subtrees
from rigidforge.core.model import RobotModel


@dataclass(frozen=True)
class DuplicateRequest:
    links: tuple[UUID, ...]
    rule: RenameRule


def suggested_rule(names: list[str]) -> RenameRule:
    """A first guess: find the names' shared prefix up to its last ``_`` (``l1_`` in
    ``l1_coxa``, ``l1_femur``) and replace it with ``l1_copy_``, ready to be edited to
    ``r1_``; without one, add a ``_copy`` suffix."""
    shared = _common_prefix(names)
    cut = shared.rfind("_")
    if cut > 0:
        prefix = shared[: cut + 1]
        return RenameRule(find=prefix, replace=prefix[:-1] + "_copy_")
    return RenameRule(suffix="_copy")


def _common_prefix(names: list[str]) -> str:
    """The characters all ``names`` start with (empty for none)."""
    if not names:
        return ""
    first, last = min(names), max(names)
    n = 0
    while n < min(len(first), len(last)) and first[n] == last[n]:
        n += 1
    return first[:n]


class DuplicateDialog(QDialog):
    def __init__(self, model: RobotModel, links: list[UUID], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Duplicate")
        self.setObjectName("duplicate_dialog")
        self.resize(460, 480)
        self.model = model
        self.selected = links
        layout = QVBoxLayout(self)
        intro = QLabel(
            "Copies the selected links, with their joint origins and parts and the joints "
            "between them (tick the option below to take the links below them too). A "
            "joint from "
            "outside the selection comes too, so the copy hangs off the same parent; then "
            "choose another Parent origin on that joint to move it."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        form = QFormLayout()
        self.below = QCheckBox("Also copy the links below the selection")
        self.below.setObjectName("duplicate_below")
        self.below.setToolTip("Every link jointed below the selected ones, for example a whole leg")
        self.below.setChecked(False)  # off: only the selection (user report, 2026-11-26)
        form.addRow(self.below)
        names = [lk.name for lk in model.links if lk.id in set(links)]
        guess = suggested_rule(names)
        self.find_edit = QLineEdit(guess.find)
        self.replace_edit = QLineEdit(guess.replace)
        self.prefix_edit = QLineEdit(guess.prefix)
        self.suffix_edit = QLineEdit(guess.suffix)
        for label, edit, name in (
            ("Find:", self.find_edit, "duplicate_find"),
            ("Replace with:", self.replace_edit, "duplicate_replace"),
            ("Add prefix:", self.prefix_edit, "duplicate_prefix"),
            ("Add suffix:", self.suffix_edit, "duplicate_suffix"),
        ):
            edit.setObjectName(name)
            edit.textChanged.connect(self.update_preview)
            form.addRow(label, edit)
        self.below.toggled.connect(self.update_preview)
        layout.addLayout(form)
        self.preview = QTreeWidget()
        self.preview.setObjectName("duplicate_preview")
        self.preview.setHeaderLabels(["Name", "Copy"])
        self.preview.setRootIsDecorated(True)
        layout.addWidget(self.preview, 1)
        self.problems = QLabel()
        self.problems.setObjectName("duplicate_problems")
        self.problems.setWordWrap(True)
        layout.addWidget(self.problems)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.ok = self.buttons.addButton("Duplicate", QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.update_preview()

    def _links(self) -> list[UUID]:
        """The selected links, plus those below them when the option is on. It is off by
        default: on by default it copied the whole robot when one root link was selected
        (user report)."""
        below = getattr(self, "below", None)
        if below is not None and below.isChecked():
            return with_subtrees(self.model, self.selected)
        return list(self.selected)

    def rule(self) -> RenameRule:
        return RenameRule(
            self.find_edit.text(),
            self.replace_edit.text(),
            self.prefix_edit.text(),
            self.suffix_edit.text(),
        )

    def request(self) -> DuplicateRequest:
        return DuplicateRequest(tuple(self._links()), self.rule())

    def update_preview(self) -> None:
        plan = plan_duplicate(self.model, self._links(), self.rule())
        self.preview.clear()
        for title, pairs in (
            ("Links", plan.links),
            ("Joints", plan.joints),
            ("Joint origins", plan.joint_origins),
            ("Link groups", plan.link_groups),
        ):
            if not pairs:
                continue
            group = QTreeWidgetItem(self.preview, [f"{title} ({len(pairs)})", ""])
            for old, new in pairs:
                QTreeWidgetItem(group, [old, new])
            group.setExpanded(True)
        QTreeWidgetItem(self.preview, [f"Parts ({plan.part_count})", "same names and files"])
        self.preview.resizeColumnToContents(0)
        self.problems.setText("\n".join(plan.problems))
        self.ok.setEnabled(plan.ok)
