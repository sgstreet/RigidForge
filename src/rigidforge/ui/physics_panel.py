"""The Physics dock (M2 task 11): mass, centre of mass and inertia, live.

Shows the model's total mass, then for the selection: a link (or the link of a selected
part, or the child link of a selected joint) in the link frame, and a selected part in its
own file frame, with where its numbers come from. Units: g, mm, g·mm². The inertia is
about the centre of mass. Mass problems are listed under the item they belong to.

What the rows hold is worked out in ``rigidforge.app.physics_view``; this draws them. A
right click on a value offers Copy Value and Copy All, elsewhere in the tab Copy All
(issue 18).
"""

from uuid import UUID

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QFormLayout,
    QGroupBox,
    QLabel,
    QMenu,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from rigidforge.app.physics_view import Group, Row, copy_all_text, physics_groups, selected_link
from rigidforge.physics.live import ModelMass
from rigidforge.ui.document import ProjectDocument
from rigidforge.ui.menus import popup
from rigidforge.ui.selection import SelectionModel


class PhysicsPanel(QScrollArea):
    def __init__(
        self,
        document: ProjectDocument,
        selection: SelectionModel,
        empty_text: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("physics_panel")
        self.setWidgetResizable(True)
        self._document = document
        self._selection = selection
        self._empty_text = empty_text
        self.mass = ModelMass()
        self.groups: list[Group] = []
        self.fields: dict[str, QLabel] = {}
        """Value labels by key (``model.mass``, ``link.mass``, ``part.com`` ...), for tests."""
        self.rows: dict[str, Row] = {}
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(
            lambda pos: popup(self.context_menu(None), self.mapToGlobal(pos))
        )
        self.refresh()

    def set_mass(self, mass: ModelMass) -> None:
        self.mass = mass
        self.refresh()

    def selected_link(self) -> UUID | None:
        """The link the selection is about: a link, a part's link or a joint's child."""
        return selected_link(self._document, self._selection.ids)

    def refresh(self) -> None:
        self.fields = {}
        self.rows = {}
        self.groups = physics_groups(self._document, self.mass, self._selection.ids)
        body = QWidget()
        layout = QVBoxLayout(body)
        if not self.groups:
            empty = QLabel(self._empty_text)
            empty.setObjectName("empty_state")
            empty.setWordWrap(True)
            layout.addWidget(empty)
        for group in self.groups:
            box = QGroupBox(group.title)
            form = QFormLayout(box)
            layout.addWidget(box)
            for row in group.rows:
                self._row(form, row)
        layout.addStretch(1)
        self.setWidget(body)

    def _row(self, form: QFormLayout, row: Row) -> None:
        value = row.text
        text = QLabel(value)
        text.setObjectName(row.key)
        text.setWordWrap("\n" not in value and len(value) > 30)
        text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        # Our menu, not QLabel's own, so it offers the whole value and Copy All (issue 18).
        text.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        text.customContextMenuRequested.connect(
            lambda pos, key=row.key, label=text: self._value_menu(key, label, pos)
        )
        form.addRow(row.label, text)
        self.fields[row.key] = text
        self.rows[row.key] = row

    def _value_menu(self, key: str, label: QLabel, pos: QPoint) -> None:
        popup(self.context_menu(key), label.mapToGlobal(pos))

    def context_menu(self, key: str | None) -> QMenu:
        """Copy Value (for the row ``key``, if any) and Copy All."""
        menu = QMenu(self)
        menu.setObjectName("context_menu_physics")
        if key is not None and key in self.rows:
            copy = menu.addAction("Copy &Value")
            copy.setObjectName("action_copy_value")
            copy.triggered.connect(lambda _=False, k=key: self.copy_value(k))
        copy_all = menu.addAction("Copy &All")
        copy_all.setObjectName("action_copy_all")
        copy_all.setEnabled(bool(self.groups))
        copy_all.triggered.connect(lambda _=False: self.copy_all())
        return menu

    def copy_value(self, key: str) -> None:
        """Put one row's value on the clipboard (several values tab-separated)."""
        QGuiApplication.clipboard().setText(self.rows[key].copy_text)

    def copy_all(self) -> None:
        """Put everything the tab shows on the clipboard, one ``label<TAB>value`` per line."""
        QGuiApplication.clipboard().setText(copy_all_text(self.groups))
