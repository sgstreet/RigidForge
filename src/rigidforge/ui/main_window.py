"""Main window: 3D viewport, dock layout, imports, and ``workspace.json`` load/save.

The docks hold empty-state text until their tasks fill them in:
physics and validation (task 10). The project tree, property panel and log dock are live.
"""

import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from uuid import UUID

from PySide6.QtCore import QByteArray, QPoint, Qt
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (
    QDockWidget,
    QFileDialog,
    QLabel,
    QMainWindow,
    QPlainTextEdit,
    QProgressBar,
    QTabWidget,
    QToolButton,
    QWidget,
)

from rigidforge.core import edits
from rigidforge.core.model import RobotModel, SnapHint
from rigidforge.core.transforms import frame_from_axis
from rigidforge.importers.faces import FaceInfo, SurfaceKind, snap_target
from rigidforge.jobs import LoadedStep, load_step
from rigidforge.ui.actions import EditActions
from rigidforge.ui.document import ItemKind, ProjectDocument
from rigidforge.ui.joint_dialog import JointDialog, JointSpec
from rigidforge.ui.project_tree import ProjectTree
from rigidforge.ui.property_panel import PropertyPanel
from rigidforge.ui.selection import SelectionModel
from rigidforge.ui.text import describe_face
from rigidforge.ui.view_state import ViewState
from rigidforge.ui.worker import WorkerService
from rigidforge.ui.workspace import (
    Workspace,
    decode_blob,
    encode_blob,
    load_workspace,
    save_workspace,
)
from rigidforge.viewport.widget import Pick, Viewport

LAYOUT_VERSION = 1
"""Passed to ``saveState``/``restoreState``. Bump it when the dock set changes, so an old
saved layout is ignored instead of being half applied."""

APP_NAME = "RigidForge"
STEP_FILTER = "STEP files (*.step *.stp *.STEP *.STP);;All files (*)"


@dataclass(frozen=True)
class DockSpec:
    key: str
    title: str
    area: Qt.DockWidgetArea
    empty_text: str


DOCKS: tuple[DockSpec, ...] = (
    DockSpec(
        "project",
        "Project",
        Qt.DockWidgetArea.LeftDockWidgetArea,
        "",
    ),
    DockSpec(
        "properties",
        "Properties",
        Qt.DockWidgetArea.RightDockWidgetArea,
        "Select a part, link or joint to edit its properties.",
    ),
    DockSpec(
        "physics",
        "Physics",
        Qt.DockWidgetArea.RightDockWidgetArea,
        "Mass, centre of mass and inertia of the selection appear here.",
    ),
    DockSpec(
        "validation",
        "Validation",
        Qt.DockWidgetArea.BottomDockWidgetArea,
        "No problems found.",
    ),
    DockSpec("log", "Log", Qt.DockWidgetArea.BottomDockWidgetArea, ""),
)

SIDE_DOCK_WIDTH = 300
BOTTOM_DOCK_HEIGHT = 160


def dock_object_name(key: str) -> str:
    """Stable object name; ``saveState`` keys the layout by it, so never rename one."""
    return f"dock_{key}"


class MainWindow(QMainWindow):
    """The application window. ``project_dir`` is a ``*.rforge/`` directory or ``None``."""

    def __init__(self, project_dir: Path | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("MainWindow")
        self.project_dir = project_dir
        self.workspace = Workspace()
        self.docks: dict[str, QDockWidget] = {}
        self.document = ProjectDocument(project_dir, self)
        self.picked_face: tuple[UUID, int, FaceInfo] | None = None
        """The last picked face (part, face id, world description), for joint snapping."""
        self.selection = SelectionModel(self)
        self._imports: dict[int, tuple[Path, float]] = {}

        self.worker = WorkerService(parent=self)
        self.worker.progress.connect(self._on_job_progress)
        self.worker.finished.connect(self._on_job_finished)
        self.worker.failed.connect(self._on_job_failed)
        self.worker.cancelled.connect(self._on_job_cancelled)

        self.resize(1400, 900)
        self.setDockOptions(
            QMainWindow.DockOption.AnimatedDocks
            | QMainWindow.DockOption.AllowTabbedDocks
            | QMainWindow.DockOption.GroupedDragging
        )
        self.setTabPosition(Qt.DockWidgetArea.AllDockWidgetAreas, QTabWidget.TabPosition.North)
        self.viewport = Viewport()
        self.setCentralWidget(self.viewport)
        self.view_state = ViewState(self)
        self.view_state.changed.connect(self._on_view_state_changed)
        self.tree = ProjectTree(self.document, self.selection, self.view_state)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        self.edit_actions = EditActions(self.document, self.selection, self.log, self)
        self._dirty = False
        self.document.undo_stack.cleanChanged.connect(self._on_clean_changed)
        self.document.changed.connect(self._on_document_changed)
        self.selection.changed.connect(self._on_selection_changed)
        self.viewport.clicked.connect(self._on_viewport_clicked)

        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("log_view")
        self.log_view.setReadOnly(True)
        for spec in DOCKS:
            self._add_dock(spec)
        self.tabifyDockWidget(self.docks["properties"], self.docks["physics"])
        self.tabifyDockWidget(self.docks["validation"], self.docks["log"])
        self.docks["properties"].raise_()
        self.docks["validation"].raise_()
        self._apply_default_sizes()
        self._default_state = self.saveState(LAYOUT_VERSION)

        self._build_menus()
        self._build_status_bar()
        self.statusBar().showMessage("Ready")
        self._update_title()
        if project_dir is not None:
            self.load_workspace()

    # -- construction --------------------------------------------------------------------

    def _add_dock(self, spec: DockSpec) -> None:
        dock = QDockWidget(spec.title, self)
        dock.setObjectName(dock_object_name(spec.key))
        if spec.key == "log":
            dock.setWidget(self.log_view)
        elif spec.key == "project":
            dock.setWidget(self.tree)
        elif spec.key == "properties":
            self.properties = PropertyPanel(self.document, self.selection, spec.empty_text)
            dock.setWidget(self.properties)
        else:
            empty = QLabel(spec.empty_text)
            empty.setObjectName("empty_state")
            empty.setWordWrap(True)
            empty.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            dock.setWidget(empty)
        self.addDockWidget(spec.area, dock)
        self.docks[spec.key] = dock

    def _apply_default_sizes(self) -> None:
        side = [self.docks["project"], self.docks["properties"]]
        self.resizeDocks(side, [SIDE_DOCK_WIDTH] * 2, Qt.Orientation.Horizontal)
        self.resizeDocks([self.docks["validation"]], [BOTTOM_DOCK_HEIGHT], Qt.Orientation.Vertical)

    def _build_menus(self) -> None:
        bar = self.menuBar()
        file_menu = bar.addMenu("&File")
        import_action = QAction("&Import STEP...", self)
        import_action.setObjectName("action_import_step")
        import_action.setShortcut(QKeySequence("Ctrl+I"))
        import_action.triggered.connect(self._choose_step_file)
        file_menu.addAction(import_action)
        file_menu.addSeparator()
        quit_action = QAction("&Quit", self)
        quit_action.setObjectName("action_quit")
        quit_action.setShortcut(QKeySequence.StandardKey.Quit)
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

        edit_menu = bar.addMenu("&Edit")
        self.edit_actions.fill_edit_menu(edit_menu)
        edit_menu.addSeparator()
        self.add_joint_action = QAction("Add &Joint at Picked Face...", self)
        self.add_joint_action.setObjectName("action_add_joint")
        self.add_joint_action.setShortcut(QKeySequence("Ctrl+J"))
        self.add_joint_action.triggered.connect(lambda: self.add_joint_from_pick())
        self.add_joint_action.setEnabled(False)
        edit_menu.addAction(self.add_joint_action)

        view_menu = bar.addMenu("&View")
        self.hide_action = QAction("&Hide Selected", self)
        self.hide_action.setObjectName("action_hide")
        self.hide_action.setShortcut(QKeySequence("H"))
        self.hide_action.triggered.connect(self.hide_selected)
        self.isolate_action = QAction("&Isolate Selected", self)
        self.isolate_action.setObjectName("action_isolate")
        self.isolate_action.setShortcut(QKeySequence("Shift+H"))
        self.isolate_action.triggered.connect(self.isolate_selected)
        self.unhide_action = QAction("&Unhide", self)
        self.unhide_action.setObjectName("action_unhide")
        self.unhide_action.setShortcut(QKeySequence("Alt+H"))
        self.unhide_action.setToolTip("Unhide the selected items, or everything if none is hidden")
        self.unhide_action.triggered.connect(self.unhide_selected)
        for action in (self.hide_action, self.isolate_action, self.unhide_action):
            view_menu.addAction(action)
        view_menu.addSeparator()
        reset_camera = QAction("Reset &Camera", self)
        reset_camera.setObjectName("action_reset_camera")
        reset_camera.setShortcut(QKeySequence("Home"))
        reset_camera.triggered.connect(self.viewport.reset_camera)
        view_menu.addAction(reset_camera)
        view_menu.addSeparator()
        for spec in DOCKS:
            view_menu.addAction(self.docks[spec.key].toggleViewAction())
        view_menu.addSeparator()
        reset = QAction("&Reset Layout", self)
        reset.setObjectName("action_reset_layout")
        reset.triggered.connect(self.reset_layout)
        view_menu.addAction(reset)

    def _build_status_bar(self) -> None:
        self.progress_bar = QProgressBar()
        self.progress_bar.setObjectName("job_progress")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setMaximumWidth(220)
        self.progress_bar.setTextVisible(True)
        self.cancel_button = QToolButton()
        self.cancel_button.setObjectName("job_cancel")
        self.cancel_button.setText("Cancel")
        self.cancel_button.clicked.connect(self.cancel_imports)
        self.statusBar().addPermanentWidget(self.progress_bar)
        self.statusBar().addPermanentWidget(self.cancel_button)
        self._show_busy(False)

    def _show_busy(self, busy: bool) -> None:
        self.progress_bar.setVisible(busy)
        self.cancel_button.setVisible(busy)
        if not busy:
            self.progress_bar.setValue(0)

    def _on_clean_changed(self, clean: bool) -> None:
        # Use the signal's value: the stack also emits this while it is being destroyed.
        self._dirty = not clean
        self._update_title()

    def _update_title(self) -> None:
        """``name - RigidForge``, with ``*`` after the name while there are unsaved edits."""
        name = self.project_dir.name if self.project_dir is not None else None
        dirty = "*" if self._dirty else ""
        if name is None:
            self.setWindowTitle(f"{APP_NAME}{dirty and ' *'}")
        else:
            self.setWindowTitle(f"{name}{dirty} - {APP_NAME}")

    def _tree_menu(self, position: QPoint) -> None:
        menu = self.edit_actions.context_menu(self.tree)
        menu.addSeparator()
        for action in (self.hide_action, self.isolate_action, self.unhide_action):
            menu.addAction(action)
        menu.popup(self.tree.viewport().mapToGlobal(position))

    # -- messages ------------------------------------------------------------------------

    def log(self, message: str) -> None:
        """Append a line to the log dock and show it briefly in the status bar."""
        self.log_view.appendPlainText(message)
        self.statusBar().showMessage(message, 5000)

    # -- importing (in worker processes) --------------------------------------------------

    def _choose_step_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import STEP", "", STEP_FILTER)
        if path:
            self.import_step(Path(path))

    def import_step(self, path: Path) -> int:
        """Load and tessellate ``path`` in a worker process. Returns the job id."""
        job_id = self.worker.submit(load_step, str(path))
        self._imports[job_id] = (path, time.perf_counter())
        self.log(f"Importing {path.name}...")
        self.progress_bar.setFormat(f"{path.name}: %p%")
        self._show_busy(True)
        return job_id

    def cancel_imports(self) -> None:
        for job_id in list(self._imports):
            self.worker.cancel(job_id)

    def _finish_import(self, job_id: int) -> tuple[Path, float] | None:
        entry = self._imports.pop(job_id, None)
        if not self._imports:
            self._show_busy(False)
        return entry

    def _on_job_progress(self, job_id: int, phase: str, fraction: float) -> None:
        if job_id not in self._imports:
            return
        # Reading is one uninterruptible OCCT call: show it as the first 30 %.
        value = 0.3 * fraction if phase == "read" else 0.3 + 0.7 * fraction
        self.progress_bar.setValue(round(100 * value))

    def _on_job_finished(self, job_id: int, result: Any) -> None:
        entry = self._finish_import(job_id)
        if entry is None or not isinstance(result, LoadedStep):
            return
        path, started = entry
        first = not self.viewport.parts
        self.document.add_step(result, path)
        if first:
            self.viewport.reset_camera()
        self.log(
            f"Loaded {path.name}: {len(result.products)} parts, {len(result.leaves)} instances, "
            f"{result.triangle_count} triangles in {time.perf_counter() - started:.1f} s"
        )

    def _on_job_failed(self, job_id: int, message: str) -> None:
        entry = self._finish_import(job_id)
        if entry is not None:
            self.log(f"Import of {entry[0].name} failed: {message}")

    def _on_job_cancelled(self, job_id: int) -> None:
        entry = self._finish_import(job_id)
        if entry is not None:
            self.log(f"Import of {entry[0].name} cancelled")

    # -- model, selection and viewport ----------------------------------------------------

    def _on_document_changed(self) -> None:
        self.viewport.sync(self.document.part_displays())
        self.viewport.sync_joints(self.document.joint_displays())
        self.selection.prune(self.document.all_ids())
        self.view_state.prune(self.document.all_ids())
        self._on_view_state_changed()
        self._on_selection_changed(self.selection.ids)  # names in the status bar may change

    def _on_selection_changed(self, ids: frozenset[UUID]) -> None:
        """Highlight selected parts, and every part of a selected link."""
        parts: set[UUID] = set()
        for item_id in ids:
            if self.document.part(item_id) is not None:
                parts.add(item_id)
            elif self.document.link(item_id) is not None:
                parts.update(p.id for p in self.document.parts_of_link(item_id))
        self.viewport.highlight(parts)
        self.viewport.highlight_joints(i for i in ids if self.document.kind_of(i) == ItemKind.JOINT)
        if self.picked_face is not None and self.picked_face[0] not in parts:
            self._set_picked_face(None)
        if self.picked_face is not None:
            return  # the status bar describes the picked face
        if len(ids) == 1:
            (only,) = ids
            self.statusBar().showMessage(f"Selected {self.document.display_name(only)}")
        elif ids:
            self.statusBar().showMessage(f"{len(ids)} items selected")
        else:
            self.statusBar().clearMessage()

    def _on_viewport_clicked(self, pick: Pick | None, additive: bool) -> None:
        """Click selects a part and picks its face; Ctrl+click toggles; empty space clears."""
        if pick is None:
            if not additive:
                self._set_picked_face(None)
                self.selection.clear()
        elif additive:
            self._set_picked_face(None)
            self.selection.toggle(pick.part_id)
        else:
            info = self.document.face_info(pick.part_id, pick.face_id)
            if info is not None and info.kind == SurfaceKind.PLANE:
                # A plane's centroid can lie off the face (a frame, a ring): use the click.
                info = replace(info, origin=pick.point)
            self._set_picked_face((pick.part_id, pick.face_id, info) if info else None)
            self.selection.set({pick.part_id})
            if info is None:
                self.viewport.show_face(pick.part_id, pick.face_id)

    def _set_picked_face(self, picked: tuple[UUID, int, FaceInfo] | None) -> None:
        self.picked_face = picked
        self.add_joint_action.setEnabled(picked is not None)
        if picked is None:
            self.viewport.clear_face()
            return
        part_id, face_id, info = picked
        self.viewport.show_face(part_id, face_id, info)
        name = self.document.display_name(part_id)
        self.statusBar().showMessage(f"{name}, face {face_id}: {describe_face(info)}")

    # -- visibility ----------------------------------------------------------------------

    def _visibility_targets(self) -> set[UUID]:
        doc = self.document
        return {i for i in self.selection.ids if doc.kind_of(i) in (ItemKind.LINK, ItemKind.PART)}

    def hide_selected(self) -> None:
        """Hide the selected links and parts. The selection stays, so Unhide restores them."""
        targets = self._visibility_targets()
        if targets:
            self.view_state.hide(targets)

    def unhide_selected(self) -> None:
        """Unhide the selected links and parts (a part's hidden link too); if none of the
        selection is hidden, unhide everything."""
        targets = self._visibility_targets()
        for item_id in list(targets):
            part = self.document.part(item_id)
            if part is not None and part.link is not None:
                targets.add(part.link)
        affected = targets & self.view_state.hidden
        if affected:
            self.view_state.show(affected)
        else:
            self.view_state.show_all()

    def isolate_selected(self) -> None:
        targets = self._visibility_targets()
        if targets:
            self.view_state.isolate(self.document.model, targets)

    def _on_view_state_changed(self) -> None:
        visible = self.view_state.visible_parts(self.document.model)
        self.viewport.set_visible(visible)
        if self.picked_face is not None and self.picked_face[0] not in visible:
            self._set_picked_face(None)

    # -- joints ----------------------------------------------------------------------------

    def add_joint_from_pick(self, spec: JointSpec | None = None) -> UUID | None:
        """Add a joint whose frame snaps to the picked face (task 7).

        The child is the picked part's link; its frame becomes the joint frame, with z along
        the snapped axis. Without ``spec`` a dialog asks for the parent, type and limits.
        The frame is stored numerically; the face is kept only as a ``SnapHint``.
        """
        if self.picked_face is None:
            return None
        part_id, face_id, info = self.picked_face
        doc = self.document
        part = doc.part(part_id)
        if part is None or part.link is None or doc.link(part.link) is None:
            self.log("Add joint: put the picked part in a link first (Make Link from Selection)")
            return None
        child = part.link
        if any(j.child == child for j in doc.model.joints):
            self.log(f"Add joint: {doc.display_name(child)} already has a parent joint")
            return None
        point = info.origin if info.origin is not None else info.centroid
        target = snap_target(doc.faces_world(part_id), face_id, point)
        if target is None:
            self.log(
                f"Add joint: a {info.kind.value} face gives no axis; pick a bore, shaft or face"
            )
            return None
        parents = [
            lk.id
            for lk in doc.model.links
            if lk.id != child and not edits.is_ancestor(doc.model, child, lk.id)
        ]
        if spec is None:
            snapped = f"{target.feature}, face {target.face_index} of {part.name}"
            dialog = JointDialog(
                [(lk.id, lk.name) for lk in doc.model.links],
                child,
                parents,
                snapped,
                f"{doc.display_name(child)}_joint",
                self,
            )
            if not parents:
                self.log("Add joint: no link can be the parent (add or make another link)")
                return None
            if dialog.exec() != JointDialog.DialogCode.Accepted:
                return None
            spec = dialog.spec()
        sign = -1.0 if spec.flip else 1.0
        frame = frame_from_axis(target.origin, [sign * v for v in target.axis])
        hint = SnapHint(part=part_id, face_index=target.face_index, feature=target.feature)
        chosen = spec

        def edit(model: RobotModel) -> UUID:
            joint = edits.add_joint(
                model,
                chosen.parent,
                chosen.child,
                chosen.type,
                frame,
                (0.0, 0.0, 1.0),
                chosen.limits,
                chosen.name,
            )
            joint.snap_hint = hint
            return joint.id

        try:
            joint_id = doc.execute(f"Add joint {spec.name}", edit)
        except edits.EditError as exc:
            self.log(f"Add joint: {exc}")
            return None
        self._set_picked_face(None)
        self.selection.set({joint_id})
        return joint_id

    # -- layout and workspace ------------------------------------------------------------

    def reset_layout(self) -> None:
        self.restoreState(self._default_state, LAYOUT_VERSION)
        for dock in self.docks.values():
            dock.setFloating(False)
            dock.show()
        self.docks["properties"].raise_()
        self.docks["validation"].raise_()
        self._apply_default_sizes()

    def capture_workspace(self) -> Workspace:
        """The current workspace: this window's layout plus the state other parts keep."""
        return self.workspace.model_copy(
            update={
                "window_geometry": encode_blob(bytes(self.saveGeometry().data())),
                "window_state": encode_blob(bytes(self.saveState(LAYOUT_VERSION).data())),
                "camera": self.viewport.camera_state(),
                "hidden": sorted(self.view_state.hidden, key=str),
            }
        )

    def apply_workspace(self, workspace: Workspace) -> None:
        """Apply a workspace's layout. Bad or outdated blobs leave the default layout."""
        self.workspace = workspace
        geometry = decode_blob(workspace.window_geometry)
        if geometry is not None and not self.restoreGeometry(QByteArray(geometry)):
            self.log("Saved window geometry was not usable; using the default size")
        state = decode_blob(workspace.window_state)
        if state is not None and not self.restoreState(QByteArray(state), LAYOUT_VERSION):
            self.log("Saved panel layout is from another version; using the default layout")
        self.view_state.set_hidden(workspace.hidden)
        if workspace.camera is not None and not self.viewport.set_camera_state(workspace.camera):
            self.log("Saved camera was not usable; using the default view")

    def load_workspace(self) -> None:
        if self.project_dir is None:
            return
        workspace, warnings = load_workspace(self.project_dir)
        for warning in warnings:
            self.log(warning)
        self.apply_workspace(workspace)

    def save_workspace(self) -> bool:
        """Write ``workspace.json`` if a project directory is open. Returns whether it wrote."""
        if self.project_dir is None or not self.project_dir.is_dir():
            return False
        self.workspace = self.capture_workspace()
        try:
            save_workspace(self.project_dir, self.workspace)
        except OSError as exc:
            self.log(f"Could not save workspace.json: {exc}")
            return False
        return True

    def closeEvent(self, event: QCloseEvent) -> None:
        self.save_workspace()
        self.worker.shutdown()
        self.viewport.close_viewport()
        super().closeEvent(event)
