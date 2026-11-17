"""Project tree: links (with their parts), joints and unassigned parts (M2 task 4).

The tree is rebuilt from the document on every change (models are small: hundreds of items),
keeping which groups and links were expanded. Selection is two-way with ``SelectionModel``:
selecting rows sets the shared selection, and a selection made elsewhere (the viewport)
selects the matching rows. A part can appear under its link and is selected wherever it is.
"""

from uuid import UUID

from PySide6.QtCore import QItemSelection, QItemSelectionModel, QModelIndex, Qt
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QAbstractItemView, QTreeView, QWidget

from rigidforge.core.model import Part
from rigidforge.ui.document import ItemKind, ProjectDocument
from rigidforge.ui.selection import SelectionModel

ID_ROLE = Qt.ItemDataRole.UserRole + 1
"""Item UUID as a string (groups have none)."""
KIND_ROLE = Qt.ItemDataRole.UserRole + 2
"""``ItemKind`` value, or ``"group"``."""

GROUP_LINKS = "links"
GROUP_JOINTS = "joints"
GROUP_UNASSIGNED = "unassigned"


class ProjectTree(QTreeView):
    def __init__(
        self,
        document: ProjectDocument,
        selection: SelectionModel,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("project_tree")
        self.document = document
        self.selection = selection
        self._model = QStandardItemModel(self)
        self.setModel(self._model)
        self.setHeaderHidden(True)
        self.setUniformRowHeights(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._items: dict[UUID, list[QStandardItem]] = {}
        self._groups: dict[str, QStandardItem] = {}
        self._collapsed: set[str] = set()
        self._syncing = False
        selection_model = self.selectionModel()
        selection_model.selectionChanged.connect(self._on_rows_selected)
        self.collapsed.connect(lambda index: self._remember(index, collapsed=True))
        self.expanded.connect(lambda index: self._remember(index, collapsed=False))
        document.changed.connect(self.rebuild)
        selection.changed.connect(self._select_ids)
        self.rebuild()

    # -- building ------------------------------------------------------------------------

    def rebuild(self) -> None:
        self._syncing = True
        try:
            self._model.clear()
            self._items.clear()
            self._groups.clear()
            doc = self.document
            links = self._group(GROUP_LINKS, "Links", len(doc.model.links))
            for link in doc.model.links:
                row = self._item(link.name, link.id, ItemKind.LINK)
                for part in doc.parts_of_link(link.id):
                    row.appendRow(self._part_item(part))
                links.appendRow(row)
            joints = self._group(GROUP_JOINTS, "Joints", len(doc.model.joints))
            for joint in doc.model.joints:
                parent, child = doc.display_name(joint.parent), doc.display_name(joint.child)
                label = f"{joint.name}  ({joint.type.value}: {parent} → {child})"
                joints.appendRow(self._item(label, joint.id, ItemKind.JOINT))
            unassigned_parts = doc.unassigned_parts()
            unassigned = self._group(GROUP_UNASSIGNED, "Unassigned parts", len(unassigned_parts))
            for part in unassigned_parts:
                unassigned.appendRow(self._part_item(part))
            for group in (links, joints, unassigned):
                self._model.appendRow(group)
            self._restore_expansion()
        finally:
            self._syncing = False
        self._select_ids(self.selection.ids)

    def _group(self, key: str, title: str, count: int) -> QStandardItem:
        item = QStandardItem(f"{title} ({count})")
        item.setData("group", KIND_ROLE)
        item.setData(key, ID_ROLE)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        font = item.font()
        font.setBold(True)
        item.setFont(font)
        self._groups[key] = item
        return item

    def _item(self, label: str, item_id: UUID, kind: ItemKind) -> QStandardItem:
        item = QStandardItem(label)
        item.setData(str(item_id), ID_ROLE)
        item.setData(kind.value, KIND_ROLE)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        self._items.setdefault(item_id, []).append(item)
        return item

    def _part_item(self, part: Part) -> QStandardItem:
        item = self._item(part.name, part.id, ItemKind.PART)
        path = " / ".join(part.source.assembly_path) or part.source.asset
        item.setToolTip(f"{path}\n{part.source.asset}")
        return item

    # -- expansion -----------------------------------------------------------------------

    @staticmethod
    def _expansion_key(index: QModelIndex) -> str | None:
        key = index.data(ID_ROLE)
        return str(key) if key is not None else None

    def _remember(self, index: QModelIndex, *, collapsed: bool) -> None:
        if self._syncing:
            return
        key = self._expansion_key(index)
        if key is None:
            return
        if collapsed:
            self._collapsed.add(key)
        else:
            self._collapsed.discard(key)

    def _restore_expansion(self) -> None:
        """Groups and links start expanded; ones the user collapsed stay collapsed."""
        for row in range(self._model.rowCount()):
            group = self._model.item(row)
            self._set_expanded(group.index())
            for child in range(group.rowCount()):
                if group.child(child).hasChildren():
                    self._set_expanded(group.child(child).index())

    def _set_expanded(self, index: QModelIndex) -> None:
        self.setExpanded(index, self._expansion_key(index) not in self._collapsed)

    # -- selection -----------------------------------------------------------------------

    def selected_ids(self) -> set[UUID]:
        ids: set[UUID] = set()
        for index in self.selectionModel().selectedIndexes():
            value = index.data(ID_ROLE)
            if value is not None and index.data(KIND_ROLE) != "group":
                ids.add(UUID(str(value)))
        return ids

    def _on_rows_selected(self, *_: object) -> None:
        if self._syncing:
            return
        self._syncing = True  # the selection is already shown: do not echo it back
        try:
            self.selection.set(self.selected_ids())
        finally:
            self._syncing = False

    def _select_ids(self, ids: frozenset[UUID]) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            wanted = QItemSelection()
            first: QModelIndex | None = None
            for item_id in ids:
                for item in self._items.get(item_id, []):
                    index = item.index()
                    wanted.select(index, index)
                    first = first or index
            flags = QItemSelectionModel.SelectionFlag.ClearAndSelect
            self.selectionModel().select(wanted, flags)
            if first is not None:
                self.scrollTo(first)
        finally:
            self._syncing = False
