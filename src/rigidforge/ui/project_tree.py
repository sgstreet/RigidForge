"""Project tree: links (with their parts), joints and unassigned parts (M2 task 4).

Parts are grouped by source file, then by the file's STEP assembly hierarchy
(``PartSource.assembly_path``), under each link and under Unassigned parts alike, and each
part row shows its instance name. Selecting a file
or sub-assembly node selects all the parts under it, so a whole imported assembly is one
click (for "Make link from selection" in task 6).

The tree is rebuilt from the document on every change (models are small: hundreds of items),
keeping what the user expanded or collapsed. Selection is two-way with ``SelectionModel``:
selecting rows sets the shared selection, and a selection made elsewhere (the viewport)
selects the matching part rows and reveals them.

Link groups (M2 task 26) are folders in the Links section, before the ungrouped links;
selecting one selects the group (its id), which the window expands into its links where
an action acts on links. A group's checkbox shows and sets its links' visibility.

Link, part, joint and joint origin rows have a checkbox for visibility (``ViewState``);
unticking hides the item in the viewport (a joint's triad and axis line, a joint origin's
sphere). A link's joint origins are listed under it in a "Joint origins" group. Parts hidden
only because their link is hidden are drawn greyed.
"""

from pathlib import Path
from uuid import UUID

from PySide6.QtCore import (
    QEvent,
    QItemSelection,
    QItemSelectionModel,
    QModelIndex,
    QPoint,
    Qt,
    Signal,
)
from PySide6.QtGui import QIcon, QMouseEvent, QPalette, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QStyle,
    QStyleOptionViewItem,
    QTreeView,
    QWidget,
)

from rigidforge.app.text import cad_material_text
from rigidforge.core.model import Link, Part
from rigidforge.ui.document import ItemKind, ProjectDocument
from rigidforge.ui.selection import SelectionModel
from rigidforge.ui.style import HEADING_WEIGHT
from rigidforge.ui.view_state import ViewState

ID_ROLE = Qt.ItemDataRole.UserRole + 1
"""Item UUID as a string (groups have none)."""
KIND_ROLE = Qt.ItemDataRole.UserRole + 2
"""``ItemKind`` value, ``"group"``, or ``"assembly"`` (a file or sub-assembly node)."""
PARTS_ROLE = Qt.ItemDataRole.UserRole + 3
"""For assembly nodes: the UUID strings of every part under the node."""
ASSEMBLY = "assembly"
FILE_ROLE = Qt.ItemDataRole.UserRole + 4
"""True on file nodes (the top of a file's grouping), False on sub-assembly nodes."""

GROUP_LINKS = "links"
GROUP_JOINTS = "joints"
GROUP_UNASSIGNED = "unassigned"
GROUP_LOOPS = "loops"


class ProjectTree(QTreeView):
    row_clicked = Signal(QModelIndex)
    """A click on a row, but not on its visibility checkbox (PR 19 review: ticking a link's
    checkbox while making a joint must not pick the link as a side)."""

    def __init__(
        self,
        document: ProjectDocument,
        selection: SelectionModel,
        view_state: ViewState | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("project_tree")
        self.document = document
        self.selection = selection
        self.view_state = view_state or ViewState(self)
        self._model = QStandardItemModel(self)
        self.setModel(self._model)
        self.setHeaderHidden(True)
        self.setUniformRowHeights(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._items: dict[UUID, list[QStandardItem]] = {}
        self._nodes: list[QStandardItem] = []
        """File and sub-assembly rows, whose checkbox summarises their parts."""
        self._link_groups: list[tuple[QStandardItem, list[UUID]]] = []
        """Link group rows and their links: the checkbox summarises the links (task 26)."""
        self._groups: dict[str, QStandardItem] = {}
        self._collapsed: set[str] = set()
        self._expanded: set[str] = set()
        self._syncing = False
        self._press_pos: QPoint | None = None
        self._release_pos: QPoint | None = None
        selection_model = self.selectionModel()
        selection_model.selectionChanged.connect(self._on_rows_selected)
        self.collapsed.connect(lambda index: self._remember(index, collapsed=True))
        self.expanded.connect(lambda index: self._remember(index, collapsed=False))
        document.changed.connect(self.rebuild)
        selection.changed.connect(self._select_ids)
        self.view_state.changed.connect(self._refresh_checks)
        self._model.itemChanged.connect(self._on_item_changed)
        self.clicked.connect(self._on_clicked)
        self.rebuild()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        # Qt's clicked signal does not say where in the row the click was: keep the press
        # and release points.
        self._press_pos = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._release_pos = event.position().toPoint()
        super().mouseReleaseEvent(event)

    def _on_clicked(self, index: QModelIndex) -> None:
        """A click that starts or ends on the checkbox was aimed at it, even if it drifted
        off before release and so toggled nothing (PR 19 review): not a row click. Clicks
        on the expand arrow never reach here, as QTreeView emits no clicked for them."""
        points = (self._press_pos, self._release_pos)
        if not any(p is not None and self.on_check_indicator(index, p) for p in points):
            self.row_clicked.emit(index)

    def on_check_indicator(self, index: QModelIndex, pos: QPoint) -> bool:
        """Whether ``pos`` (viewport coordinates) is on the checkbox of the row ``index``."""
        if not index.flags() & Qt.ItemFlag.ItemIsUserCheckable:
            return False
        option = QStyleOptionViewItem()
        self.initViewItemOption(option)
        option.rect = self.visualRect(index)
        option.features |= QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
        rect = self.style().subElementRect(
            QStyle.SubElement.SE_ItemViewItemCheckIndicator, option, self
        )
        return rect.contains(pos)

    def changeEvent(self, event: QEvent) -> None:
        """The desktop switched light/dark: greyed rows take the new palette's grey (shown
        rows use the view's own text colour already; 2026-11-28 user report: the tree's
        text vanished after a switch, as rows kept light mode's black)."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and not getattr(self, "_syncing", True):
            self.rebuild()

    # -- building ------------------------------------------------------------------------

    def rebuild(self) -> None:
        self._syncing = True
        try:
            self._model.clear()
            self._items.clear()
            self._nodes.clear()
            self._link_groups.clear()
            self._groups.clear()
            doc = self.document
            links = self._group(GROUP_LINKS, "Links", len(doc.model.links))
            known = {link.id: link for link in doc.model.links}
            grouped: set[UUID] = set()
            for group in doc.model.link_groups:
                members = [known[i] for i in group.links if i in known and i not in grouped]
                grouped.update(lk.id for lk in members)
                row = self._item(f"{group.name} ({len(members)})", group.id, ItemKind.LINK_GROUP)
                row.setIcon(
                    QIcon.fromTheme(
                        "folder", self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon)
                    )
                )
                row.setToolTip(
                    f"Link group {group.name}: " + (", ".join(lk.name for lk in members) or "empty")
                )
                for link in members:
                    row.appendRow(self._link_row(link))
                self._link_groups.append((row, [lk.id for lk in members]))
                links.appendRow(row)
            for link in doc.model.links:
                if link.id not in grouped:
                    links.appendRow(self._link_row(link))
            joints = self._group(GROUP_JOINTS, "Joints", len(doc.model.joints))
            for joint in doc.model.joints:
                parent, child = doc.display_name(joint.parent), doc.display_name(joint.child)
                label = f"{joint.name}  ({joint.type.value}: {parent} → {child})"
                joints.appendRow(self._item(label, joint.id, ItemKind.JOINT))
            unassigned_parts = doc.unassigned_parts()
            unassigned = self._group(GROUP_UNASSIGNED, "Unassigned parts", len(unassigned_parts))
            self._add_by_file(unassigned, unassigned_parts, scope="unassigned:")
            groups = [links, joints]
            if doc.model.loop_constraints:  # M3 task 8; shown only when there are some
                loops = self._group(
                    GROUP_LOOPS, "Loop constraints", len(doc.model.loop_constraints)
                )
                for c in doc.model.loop_constraints:
                    a, b = doc.display_name(c.link_a), doc.display_name(c.link_b)
                    label = f"{c.name}  ({c.type.value}: {a} ↔ {b})"
                    loops.appendRow(self._item(label, c.id, ItemKind.LOOP_CONSTRAINT))
                groups.append(loops)
            for group in (*groups, unassigned):
                self._model.appendRow(group)
            self._restore_expansion()
        finally:
            self._syncing = False
        self._refresh_checks()
        self._select_ids(self.selection.ids)

    def _link_row(self, link: Link) -> QStandardItem:
        """A link's row, with its joint origins and parts below it."""
        doc = self.document
        parts = doc.parts_of_link(link.id)
        empty = not parts and link.inertial_override is None
        row = self._item(f"{link.name} (empty)" if empty else link.name, link.id, ItemKind.LINK)
        if empty:
            row.setForeground(QApplication.palette().brush(QPalette.ColorRole.PlaceholderText))
            row.setToolTip(
                "No parts and no inertial override: this link has no mass.\n"
                "Fine for a frame-only link; a moving link needs parts or an override."
            )
        if link.joint_origins:
            origins = QStandardItem(f"Joint origins ({len(link.joint_origins)})")
            origins.setData("group", KIND_ROLE)
            origins.setData(f"origins:{link.id}", ID_ROLE)
            origins.setFlags(Qt.ItemFlag.ItemIsEnabled)
            for origin in link.joint_origins:
                origins.appendRow(self._item(origin.name, origin.id, ItemKind.JOINT_ORIGIN))
            row.appendRow(origins)
        files = self._add_by_file(row, parts, scope=f"link:{link.id}:", file_rows=False)
        if files and not empty:
            row.setToolTip("From " + ", ".join(files))
        return row

    def _group(self, key: str, title: str, count: int) -> QStandardItem:
        item = QStandardItem(f"{title} ({count})")
        item.setData("group", KIND_ROLE)
        item.setData(key, ID_ROLE)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        font = item.font()  # only the weight is set: the tree's family and size still apply
        font.setWeight(HEADING_WEIGHT)  # as the panel titles and the selected tab
        item.setFont(font)
        self._groups[key] = item
        return item

    def _item(self, label: str, item_id: UUID, kind: ItemKind) -> QStandardItem:
        item = QStandardItem(label)
        item.setData(str(item_id), ID_ROLE)
        item.setData(kind.value, KIND_ROLE)
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        checkable = (
            ItemKind.LINK,
            ItemKind.PART,
            ItemKind.JOINT,
            ItemKind.JOINT_ORIGIN,
            ItemKind.LINK_GROUP,
        )
        if kind in checkable:
            flags |= Qt.ItemFlag.ItemIsUserCheckable
            item.setCheckState(Qt.CheckState.Checked)
        item.setFlags(flags)
        self._items.setdefault(item_id, []).append(item)
        return item

    def _part_item(self, part: Part, label: str | None = None) -> QStandardItem:
        item = self._item(label or part.name, part.id, ItemKind.PART)
        path = " / ".join(part.source.assembly_path) or part.source.asset
        lines = [part.name, path, part.source.asset]
        material = self.document.cad_material(part.id)
        if material is not None:
            lines.append(f"Material (CAD): {cad_material_text(material)}")
        item.setToolTip("\n".join(lines))
        return item

    def _add_by_file(
        self,
        parent: QStandardItem,
        parts: list[Part],
        scope: str,
        file_rows: bool = True,
    ) -> list[str]:
        """File nodes, then sub-assembly nodes, then part rows named by instance.

        Used under each link and under Unassigned parts. ``scope`` keeps node keys (and so
        remembered expansion) separate for each place a file appears. With
        ``file_rows=False`` (links) there are no file rows: the GUI keeps one file per link,
        and the link stands for it. A link mixing files (built by a script) still lists its
        sub-assemblies, which stay separate per file. Returns the file names.
        """
        nodes: dict[str, tuple[QStandardItem, list[str]]] = {}

        def node(
            key: str, label: str, under: QStandardItem, tooltip: str, is_file: bool = False
        ) -> QStandardItem:
            if key not in nodes:
                item = QStandardItem(label)
                item.setData(key, ID_ROLE)
                item.setData(ASSEMBLY, KIND_ROLE)
                item.setData(is_file, FILE_ROLE)
                item.setToolTip(tooltip)
                # Checkable like the part rows beside it, so the names line up; the tick
                # shows and sets the visibility of every part under the node.
                item.setFlags(
                    Qt.ItemFlag.ItemIsEnabled
                    | Qt.ItemFlag.ItemIsSelectable
                    | Qt.ItemFlag.ItemIsUserCheckable
                )
                item.setCheckState(Qt.CheckState.Checked)
                under.appendRow(item)
                self._nodes.append(item)
                nodes[key] = (item, [])
            return nodes[key][0]

        def file_name(part: Part) -> str:
            source = part.source
            return Path(source.original_path).name if source.original_path else source.asset

        files = list(dict.fromkeys(file_name(p) for p in parts))
        for part in parts:
            source = part.source
            file_key = f"{scope}file:{source.sha256}:{source.asset}"
            if not file_rows:
                here, chain = parent, []
            else:
                here = node(file_key, file_name(part), parent, source.asset, is_file=True)
                chain = [file_key]
            for depth in range(len(source.assembly_path) - 1):
                prefix = source.assembly_path[: depth + 1]
                key = f"{file_key}/{'/'.join(prefix)}"
                here = node(key, prefix[-1], here, " / ".join(prefix))
                chain.append(key)
            label = source.assembly_path[-1] if source.assembly_path else part.name
            here.appendRow(self._part_item(part, label))
            for key in chain:
                nodes[key][1].append(str(part.id))
        for item, ids in nodes.values():
            item.setData(ids, PARTS_ROLE)
            item.setText(f"{item.text()} ({len(ids)})")
        return files

    # -- visibility ----------------------------------------------------------------------

    def _refresh_checks(self) -> None:
        """Tick shown items, untick hidden ones, grey parts hidden through their link."""
        hidden = self.view_state.hidden
        model = self.document.model
        grey = self.palette().brush(QPalette.ColorRole.PlaceholderText)
        self._syncing = True
        try:
            for item_id, items in self._items.items():
                for item in items:
                    if not item.isCheckable() or item.data(KIND_ROLE) == ItemKind.LINK_GROUP:
                        continue
                    own = Qt.CheckState.Unchecked if item_id in hidden else Qt.CheckState.Checked
                    if item.checkState() != own:
                        item.setCheckState(own)
                    if item.data(KIND_ROLE) == ItemKind.PART.value:
                        shown = self.view_state.is_shown(model, item_id)
                        # a shown part keeps no colour of its own, so the view's text colour
                        # applies and follows a light/dark switch
                        item.setData(None if shown else grey, Qt.ItemDataRole.ForegroundRole)
            summaries = [
                (node, [UUID(str(v)) for v in node.data(PARTS_ROLE) or []]) for node in self._nodes
            ]
            for node, ids in [*summaries, *self._link_groups]:
                hidden_count = sum(1 for i in ids if i in hidden)
                if hidden_count == 0:
                    state = Qt.CheckState.Checked
                elif hidden_count == len(ids):
                    state = Qt.CheckState.Unchecked
                else:
                    state = Qt.CheckState.PartiallyChecked
                if node.checkState() != state:
                    node.setCheckState(state)
        finally:
            self._syncing = False

    def _on_item_changed(self, item: QStandardItem) -> None:
        if self._syncing or not item.isCheckable():
            return
        kind = item.data(KIND_ROLE)
        if kind in (ASSEMBLY, ItemKind.LINK_GROUP.value):
            if kind == ASSEMBLY:
                ids = {UUID(str(v)) for v in item.data(PARTS_ROLE) or []}
            else:
                ids = next((set(m) for row, m in self._link_groups if row is item), set())
            if item.checkState() == Qt.CheckState.Unchecked:
                self.view_state.hide(ids)
            else:  # ticking a partial or empty box shows them all
                self.view_state.show(ids)
            return
        item_id = UUID(str(item.data(ID_ROLE)))
        if item.checkState() == Qt.CheckState.Checked:
            self.view_state.show({item_id})
        else:
            self.view_state.hide({item_id})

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
        (self._collapsed if collapsed else self._expanded).add(key)
        (self._expanded if collapsed else self._collapsed).discard(key)

    def _restore_expansion(self) -> None:
        """Groups, links and file nodes start expanded, sub-assemblies collapsed; the user's
        choices win."""

        def walk(item: QStandardItem) -> None:
            if not item.hasChildren():
                return
            key = self._expansion_key(item.index())
            default = not (item.data(KIND_ROLE) == ASSEMBLY and not item.data(FILE_ROLE))
            if key in self._collapsed:
                default = False
            elif key in self._expanded:
                default = True
            self.setExpanded(item.index(), default)
            for row in range(item.rowCount()):
                walk(item.child(row))

        for row in range(self._model.rowCount()):
            walk(self._model.item(row))

    # -- selection -----------------------------------------------------------------------

    def selected_ids(self) -> set[UUID]:
        ids: set[UUID] = set()
        for index in self.selectionModel().selectedIndexes():
            kind = index.data(KIND_ROLE)
            if kind == ASSEMBLY:
                ids.update(UUID(str(v)) for v in index.data(PARTS_ROLE) or [])
                continue
            value = index.data(ID_ROLE)
            if value is not None and kind != "group":
                ids.add(UUID(str(value)))
        return ids

    def _on_rows_selected(self, *_: object) -> None:
        if self._syncing:
            return
        nodes = any(i.data(KIND_ROLE) == ASSEMBLY for i in self.selectionModel().selectedIndexes())
        self._syncing = True  # the selection is already shown: do not echo it back
        try:
            self.selection.set(self.selected_ids())
        finally:
            self._syncing = False
        if nodes:  # show the node's parts as selected rows, not the node itself
            self._select_ids(self.selection.ids)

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
                    parent = index.parent()
                    while parent.isValid():  # reveal it inside collapsed sub-assemblies
                        self.setExpanded(parent, True)
                        parent = parent.parent()
            flags = QItemSelectionModel.SelectionFlag.ClearAndSelect
            self.selectionModel().select(wanted, flags)
            if first is not None:
                self.scrollTo(first)
        finally:
            self._syncing = False
