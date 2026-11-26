"""Edit > Materials: the project's material library (M2 task 20).

A table of the library's materials (name, density in kg/m³, how many parts use it, note).
Every change is applied at once as its own undoable edit (``core.edits``): renaming,
retyping a density (the parts using the material follow it), adding and removing (parts
using a removed material keep its density, unlinked). A refused change shows its reason
and the table goes back to the model. The dialog is not modal-only: it follows the
document, so undo in the main window updates it.
"""

from uuid import UUID

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from rigidforge.core import edits
from rigidforge.ui.document import ProjectDocument

COLUMNS = ("Name", "Density (kg/m³)", "Used by", "Note")
NEW_DENSITY = 1000.0
_ID_ROLE = Qt.ItemDataRole.UserRole + 1


class MaterialsDialog(QDialog):
    def __init__(self, document: ProjectDocument, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Materials")
        self.setObjectName("materials_dialog")
        self.resize(620, 380)
        self.document = document
        layout = QVBoxLayout(self)
        intro = QLabel(
            "The project's materials. A part set to a material (Properties > Mass > "
            "Material) follows its density when it changes here. Densities are of the solid "
            "material: give 3D prints with partial infill their own value."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setObjectName("materials_table")
        self.table.setHorizontalHeaderLabels(list(COLUMNS))
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table)
        self.message = QLabel()
        self.message.setObjectName("materials_message")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        row = QHBoxLayout()
        self.add_button = QPushButton("Add")
        self.add_button.clicked.connect(self.add)
        self.remove_button = QPushButton("Remove")
        self.remove_button.clicked.connect(self.remove_selected)
        row.addWidget(self.add_button)
        row.addWidget(self.remove_button)
        row.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        row.addWidget(buttons)
        layout.addLayout(row)
        self._filling = False
        self.table.itemChanged.connect(self._item_changed)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        document.changed.connect(self.refresh)
        self.refresh()

    # -- table ---------------------------------------------------------------------------

    def refresh(self) -> None:
        """Show the model's library (after every document change, undo included)."""
        model = self.document.model
        selected = self.selected_id()
        self._filling = True
        try:
            self.table.setRowCount(len(model.materials))
            for row, material in enumerate(model.materials):
                users = len(edits.material_users(model, material.id))
                cells = (
                    material.name,
                    f"{material.density:g}",
                    f"{users} part{'s' * (users != 1)}" if users else "none",
                    material.note,
                )
                for column, text in enumerate(cells):
                    item = QTableWidgetItem(text)
                    item.setData(_ID_ROLE, material.id)
                    if column == 2:
                        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    if column == 1:
                        item.setTextAlignment(
                            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                        )
                    self.table.setItem(row, column, item)
                if material.id == selected:
                    self.table.selectRow(row)
        finally:
            self._filling = False
        self._update_buttons()

    def selected_id(self) -> UUID | None:
        items = self.table.selectedItems()
        return items[0].data(_ID_ROLE) if items else None

    def _update_buttons(self) -> None:
        self.remove_button.setEnabled(self.selected_id() is not None)

    def _item_changed(self, item: QTableWidgetItem) -> None:
        if self._filling:
            return
        material_id: UUID = item.data(_ID_ROLE)
        text = item.text().strip()
        column = item.column()
        name = self._name_of(material_id)
        try:
            if column == 0:
                self._apply(f"Rename material {name}", material_id, name=text)
            elif column == 1:
                try:
                    density = float(text)
                except ValueError:
                    raise edits.EditError(f"{text!r} is not a number") from None
                self._apply(f"Set density of {name}", material_id, density=density)
            elif column == 3:
                self._apply(f"Set note of {name}", material_id, note=text)
        except (edits.EditError, ValueError) as exc:
            self.message.setText(str(exc).splitlines()[0])
            self.refresh()
            return
        self.message.clear()

    def _name_of(self, material_id: UUID) -> str:
        found = next((m for m in self.document.model.materials if m.id == material_id), None)
        return found.name if found is not None else "material"

    def _apply(self, text: str, material_id: UUID, **changes: object) -> None:
        self.document.execute(
            text,
            lambda m: edits.set_material(m, material_id, **changes),  # type: ignore[arg-type]
        )

    # -- buttons -------------------------------------------------------------------------

    def add(self) -> UUID:
        """Add a material with a unique name, select it and start editing its name."""
        taken = [m.name for m in self.document.model.materials]
        name = edits.unique_name(taken, "Material")
        material = self.document.execute(
            f"Add material {name}", lambda m: edits.add_material(m, name, NEW_DENSITY)
        )
        row = len(self.document.model.materials) - 1
        self.table.selectRow(row)
        item = self.table.item(row, 0)
        if item is not None:
            self.table.editItem(item)
        self.message.clear()
        return material.id

    def remove_selected(self) -> None:
        material_id = self.selected_id()
        if material_id is None:
            return
        name = self._name_of(material_id)
        users = len(edits.material_users(self.document.model, material_id))
        self.document.execute(
            f"Remove material {name}", lambda m: edits.remove_material(m, material_id)
        )
        self.message.setText(
            f"Removed {name}; its {users} part{'s' * (users != 1)} keep its density, "
            "unlinked (Ctrl+Z brings it back)."
            if users
            else f"Removed {name} (Ctrl+Z brings it back)."
        )
