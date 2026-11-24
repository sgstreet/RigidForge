"""Main window: 3D viewport, dock layout, imports, and ``workspace.json`` load/save.

The docks hold empty-state text until their tasks fill them in:
physics and validation (task 11). The project tree, property panel and log dock are live.
"""

import math
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from uuid import UUID

import numpy as np
from numpy.typing import NDArray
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
from rigidforge.core.joint_origins import joint_origin_frame
from rigidforge.core.kinematics import link_world_transforms
from rigidforge.core.mating import face_to_face, joint_axis, joint_frame, mate_motion
from rigidforge.core.model import RobotModel, SnapHint
from rigidforge.core.transforms import frame_from_axis
from rigidforge.importers.faces import FaceInfo, SnapTarget, SurfaceKind, snap_target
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
from rigidforge.viewport.widget import OriginPick, Pick, Viewport

LAYOUT_VERSION = 1
"""Passed to ``saveState``/``restoreState``. Bump it when the dock set changes, so an old
saved layout is ignored instead of being half applied."""

APP_NAME = "RigidForge"


@dataclass(frozen=True)
class MatePick:
    """One side of a joint being made: the picked part (or joint origin), its link and the
    snapped feature."""

    part: UUID | None
    link: UUID
    target: SnapTarget
    origin: UUID | None = None
    """The joint origin picked, if this side is a joint origin (task 10)."""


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
        self.joint_mode = False
        """True between Ctrl+J and the child pick (or Esc)."""
        self.origin_mode: str | None = None
        """``"face"`` or ``"between"`` while a joint origin is being placed."""
        self._origin_first: Pick | None = None
        self._mate_parent: MatePick | None = None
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
        self.add_joint_action = QAction("Add &Joint...", self)
        self.add_joint_action.setObjectName("action_add_joint")
        self.add_joint_action.setShortcut(QKeySequence("Ctrl+J"))
        self.add_joint_action.setToolTip("Pick a face on the parent link, then one on the child")
        self.add_joint_action.triggered.connect(self.start_joint)
        self.add_joint_action.setEnabled(False)
        edit_menu.addAction(self.add_joint_action)
        self.add_origin_action = QAction("Add Joint &Origin...", self)
        self.add_origin_action.setObjectName("action_add_joint_origin")
        self.add_origin_action.setShortcut(QKeySequence("Ctrl+Shift+J"))
        self.add_origin_action.setToolTip(
            "Click a face on a part in a link to place a joint origin"
        )
        self.add_origin_action.triggered.connect(lambda: self.start_joint_origin("face"))
        edit_menu.addAction(self.add_origin_action)
        self.add_origin_between_action = QAction("Add Joint Origin &Between Faces...", self)
        self.add_origin_between_action.setObjectName("action_add_joint_origin_between")
        self.add_origin_between_action.triggered.connect(lambda: self.start_joint_origin("between"))
        edit_menu.addAction(self.add_origin_between_action)
        self.cancel_joint_action = QAction("Cancel Joint", self)
        self.cancel_joint_action.setShortcut(QKeySequence("Escape"))
        self.cancel_joint_action.triggered.connect(self.cancel_joint)
        self.cancel_joint_action.setEnabled(False)  # Esc is only taken while making a joint
        self.addAction(self.cancel_joint_action)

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
        self.joint_origins_action = QAction("Show &Joint Origins", self)
        self.joint_origins_action.setObjectName("action_joint_origins")
        self.joint_origins_action.setCheckable(True)
        self.joint_origins_action.setChecked(True)
        self.joint_origins_action.toggled.connect(self.viewport.set_show_joint_origins)
        view_menu.addAction(self.joint_origins_action)
        self.link_origins_action = QAction("Show &Link Origins", self)
        self.link_origins_action.setObjectName("action_link_origins")
        self.link_origins_action.setCheckable(True)
        self.link_origins_action.setShortcut(QKeySequence("O"))
        self.link_origins_action.setToolTip("A small x/y/z triad at each link's frame")
        self.link_origins_action.toggled.connect(self.viewport.set_show_link_origins)
        view_menu.addAction(self.link_origins_action)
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
        self.add_joint_action.setEnabled(len(self.document.model.links) >= 2)
        self.viewport.sync(self.document.part_displays())
        self.selection.prune(self.document.all_ids())
        self.view_state.prune(self.document.all_ids())
        self._on_view_state_changed()
        self._update_link_origins()
        self._sync_joint_origins()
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
        self._update_link_origins()
        self._sync_joint_origins()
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

    def _on_viewport_clicked(self, pick: Pick | OriginPick | None, additive: bool) -> None:
        if self.origin_mode is not None:  # placing a joint origin: clicks pick faces
            if isinstance(pick, Pick):
                self._origin_click(pick)
            return
        if self.joint_mode:  # Ctrl+J: clicks pick the parent side, then the child side
            if pick is not None:
                self._joint_click(pick)
            return
        if isinstance(pick, OriginPick):
            self._set_picked_face(None)
            if additive:
                self.selection.toggle(pick.origin_id)
            else:
                self.selection.set({pick.origin_id})
            return
        self._select_click(pick, additive)

    def _select_click(self, pick: Pick | None, additive: bool) -> None:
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
        kinds = (ItemKind.LINK, ItemKind.PART, ItemKind.JOINT, ItemKind.JOINT_ORIGIN)
        return {i for i in self.selection.ids if doc.kind_of(i) in kinds}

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

    def _update_link_origins(self) -> None:
        """Link frames for the origin triads: links not hidden; selected ones thicker."""
        hidden = self.view_state.hidden
        frames = {
            link_id: frame
            for link_id, frame in link_world_transforms(self.document.model).items()
            if link_id not in hidden
        }
        self.viewport.set_link_origins(frames, self.selection.ids)

    def _on_view_state_changed(self) -> None:
        visible = self.view_state.visible_parts(self.document.model)
        self.viewport.set_visible(visible)
        self._sync_joint_origins()
        hidden = self.view_state.hidden
        self.viewport.sync_joints(
            [d for d in self.document.joint_displays() if d.joint_id not in hidden]
        )
        self._update_link_origins()
        if self.picked_face is not None and self.picked_face[0] not in visible:
            self._set_picked_face(None)

    # -- joints ----------------------------------------------------------------------------

    def start_joint(self) -> None:
        """Ctrl+J: the next clicks pick a face on the parent link, then one on the child.

        A face already picked on a part in a link counts as the parent pick.
        """
        self._set_joint_mode(True)
        if self.picked_face is not None:
            part_id, face_id, info = self.picked_face
            point = info.origin if info.origin is not None else info.centroid
            self._joint_click(Pick(part_id, face_id, point))
            if self._mate_parent is not None:
                return
        self.statusBar().showMessage(
            "Add joint: pick a joint origin or a face on the parent link (Esc cancels)"
        )

    def cancel_joint(self) -> None:
        """Esc: leave joint mode or joint origin placement."""
        if self.joint_mode:
            self._set_joint_mode(False)
            self._set_picked_face(None)
            self.statusBar().showMessage("Add joint cancelled", 3000)
        if self.origin_mode is not None:
            self._set_origin_mode(None)
            self._set_picked_face(None)
            self.statusBar().showMessage("Add joint origin cancelled", 3000)

    def _set_joint_mode(self, on: bool) -> None:
        self.joint_mode = on
        self._mate_parent = None
        self.cancel_joint_action.setEnabled(on or self.origin_mode is not None)

    def mate_pick(self, pick: Pick | OriginPick) -> MatePick | None:
        """The snapped feature for a pick on a part in a link, or a joint origin's frame (its
        z axis as the feature axis and normal), or ``None`` (logged)."""
        doc = self.document
        if isinstance(pick, OriginPick):
            found = doc.joint_origin(pick.origin_id)
            world = doc.joint_origin_world(pick.origin_id)
            if found is None or world is None:
                return None
            z = (float(world[0, 2]), float(world[1, 2]), float(world[2, 2]))
            point = (float(world[0, 3]), float(world[1, 3]), float(world[2, 3]))
            target = SnapTarget(-1, point, z, f"joint origin {found[1].name}", z)
            return MatePick(None, found[0].id, target, origin=pick.origin_id)
        part = doc.part(pick.part_id)
        if part is None or part.link is None or doc.link(part.link) is None:
            self.log("Add joint: that part is not in a link (use Make Link from Selection)")
            return None
        target = snap_target(doc.faces_world(pick.part_id), pick.face_id, pick.point)
        if target is None:
            self.log("Add joint: that face gives no axis; pick a flat face, bore or shaft")
            return None
        return MatePick(pick.part_id, part.link, target)

    def _joint_click(self, pick: Pick | OriginPick) -> None:
        chosen = self.mate_pick(pick)
        if chosen is None:
            return
        if isinstance(pick, Pick):
            info = self.document.face_info(pick.part_id, pick.face_id)
            if info is not None:
                self.viewport.show_face(pick.part_id, pick.face_id, info)
        if self._mate_parent is None:
            self._mate_parent = chosen
            name = self.document.display_name(chosen.link)
            self.statusBar().showMessage(
                f"Add joint: parent {name} ({chosen.target.feature}); now pick a joint origin "
                "or a face on the child link (Esc cancels)"
            )
            return
        parent = self._mate_parent
        problem = self._mate_problem(parent, chosen)
        if problem:
            self.log(f"Add joint: {problem}")
            return
        self._set_joint_mode(False)
        self.add_joint_by_mate(parent, chosen)

    def _mate_problem(self, parent: MatePick, child: MatePick) -> str | None:
        doc = self.document
        if parent.link == child.link:
            return "pick the child on a different link from the parent"
        if any(j.child == child.link for j in doc.model.joints):
            return f"{doc.display_name(child.link)} already has a parent joint"
        if edits.is_ancestor(doc.model, child.link, parent.link):
            return "that joint would make a loop"
        return None

    def _mate_edit(
        self, parent: MatePick, child: MatePick, spec: JointSpec
    ) -> Callable[[RobotModel], UUID]:
        """The edit that adds the joint (tasks 9 and 10): both anchors, nothing rewritten.

        Two joint origins: the joint sits on the parent's origin and the child's origin
        meets it with its z axis opposed (Flip makes them aligned), turned by Rotate and
        moved by Offset along z. Otherwise the features mate (face to face or coaxial),
        with a parent joint origin's own frame as the joint frame. Joint origin sides are
        linked: the joint follows later edits to them.
        """
        doc = self.document
        world = link_world_transforms(doc.model)
        parent_world, child_world = world[parent.link], world[child.link]
        parent_frame = self._origin_frame(parent.origin)
        child_frame = self._origin_frame(child.origin)
        if parent_frame is not None and child_frame is not None:
            adjust = np.eye(4)
            adjust[2, 3] = spec.offset
            c, s_ = math.cos(spec.angle), math.sin(spec.angle)
            turn = np.eye(4)
            turn[:2, :2] = [[c, -s_], [s_, c]]
            oppose = np.eye(4) if spec.flip else np.diag([1.0, -1.0, -1.0, 1.0])
            origin = parent_frame
            anchor = child_frame @ np.linalg.inv(adjust @ turn @ oppose)
        else:
            parent_feature = parent.target.mate_feature()
            child_feature = child.target.mate_feature()
            frame = (
                parent_world @ parent_frame
                if parent_frame is not None
                else joint_frame(parent_feature)
            )
            moved = (
                mate_motion(
                    parent_feature,
                    child_feature,
                    flip=spec.flip,
                    angle=spec.angle,
                    offset=spec.offset,
                )
                @ child_world
            )
            origin = np.linalg.inv(parent_world) @ frame
            anchor = np.linalg.inv(moved) @ frame
        axis = joint_axis(spec.axis_choice, spec.custom_axis, spec.reverse)

        def hint(side: MatePick) -> SnapHint | None:
            if side.part is None:
                return None
            target = side.target
            return SnapHint(part=side.part, face_index=target.face_index, feature=target.feature)

        hints = (hint(parent), hint(child))

        def edit(model: RobotModel) -> UUID:
            joint = edits.add_joint_frames(
                model,
                spec.parent,
                spec.child,
                spec.type,
                origin,
                anchor,
                axis,
                spec.limits,
                spec.name,
                parent_origin=parent.origin,
                child_origin=child.origin,
            )
            joint.snap_hint = hints[0]
            joint.child_snap_hint = hints[1]
            return joint.id

        return edit

    def _origin_frame(self, origin_id: UUID | None) -> NDArray[np.float64] | None:
        """A joint origin's frame in its link, or ``None``."""
        if origin_id is None:
            return None
        found = self.document.joint_origin(origin_id)
        return joint_origin_frame(found[1]) if found is not None else None

    # -- joint origins (task 10) ----------------------------------------------------------

    def start_joint_origin(self, mode: str = "face") -> None:
        """Place a joint origin: ``"face"`` (one click on a face; snaps like Ctrl+J) or
        ``"between"`` (two parallel flat faces; the origin is midway between them)."""
        self._set_joint_mode(False)
        self._set_origin_mode(mode)
        if mode == "face":
            self.statusBar().showMessage(
                "Add joint origin: click a face (a bore, shaft or flat face) on a part in a "
                "link (Esc cancels)"
            )
        else:
            self.statusBar().showMessage(
                "Add joint origin between faces: click the first flat face (Esc cancels)"
            )

    def _set_origin_mode(self, mode: str | None) -> None:
        self.origin_mode = mode
        self._origin_first = None
        self.cancel_joint_action.setEnabled(mode is not None or self.joint_mode)

    def _origin_click(self, pick: Pick) -> None:
        doc = self.document
        part = doc.part(pick.part_id)
        if part is None or part.link is None or doc.link(part.link) is None:
            self.log("Add joint origin: that part is not in a link (use Make Link from Selection)")
            return
        faces = doc.faces_world(pick.part_id)
        info = faces[pick.face_id] if 0 <= pick.face_id < len(faces) else None
        if info is not None:
            self.viewport.show_face(pick.part_id, pick.face_id, info)
        if self.origin_mode == "face":
            target = snap_target(faces, pick.face_id, pick.point)
            if target is None:
                self.log(
                    "Add joint origin: that face gives no axis; pick a flat face, bore or shaft"
                )
                return
            feature = target.mate_feature()
            frame = frame_from_axis(feature.origin, feature.axis)
            hint = SnapHint(part=part.id, face_index=target.face_index, feature=target.feature)
            self._create_joint_origin(part.link, frame, hint)
            return
        if info is None or info.kind != SurfaceKind.PLANE or info.direction is None:
            self.log("Add joint origin between faces: pick flat faces")
            return
        if self._origin_first is None:
            self._origin_first = pick
            self.statusBar().showMessage(
                "Add joint origin between faces: now click the parallel face opposite (Esc cancels)"
            )
            return
        first = self._origin_first
        first_part = doc.part(first.part_id)
        first_info = doc.face_info(first.part_id, first.face_id)
        if first_part is None or first_info is None or first_info.direction is None:
            return
        if first_part.link != part.link:
            self.log("Add joint origin between faces: both faces must be on the same link")
            return
        normal = np.asarray(first_info.direction)
        if abs(float(np.dot(normal, np.asarray(info.direction)))) < 0.9995:
            self.log("Add joint origin between faces: the faces are not parallel")
            return
        start = np.asarray(first.point)
        gap = float(np.dot(np.asarray(info.centroid) - start, normal))
        centre = start + 0.5 * gap * normal
        frame = frame_from_axis(centre, normal)
        hint = SnapHint(part=first_part.id, face_index=first.face_id, feature="between faces")
        self._create_joint_origin(part.link, frame, hint)

    def _create_joint_origin(
        self, link_id: UUID, frame_world: NDArray[np.float64], hint: SnapHint
    ) -> None:
        doc = self.document
        link_world = link_world_transforms(doc.model)[link_id]
        snapped = np.linalg.inv(link_world) @ frame_world
        try:
            origin = doc.execute(
                "Add joint origin",
                lambda m: edits.add_joint_origin(m, link_id, snapped, hint=hint),
            )
        except edits.EditError as exc:
            self.log(f"Add joint origin: {exc}")
            return
        self._set_origin_mode(None)
        self._set_picked_face(None)
        self.selection.set({origin.id})
        self.statusBar().showMessage(f"Added joint origin {origin.name}", 5000)

    def _sync_joint_origins(self) -> None:
        hidden = self.view_state.hidden
        frames = {k: v for k, v in self.document.joint_origin_frames().items() if k not in hidden}
        self.viewport.sync_joint_origins(frames, self.selection.ids)

    def add_joint_by_mate(
        self, parent: MatePick, child: MatePick, spec: JointSpec | None = None
    ) -> UUID | None:
        """Join the child to the parent so the child's feature meets the parent's (task 9).

        Without ``spec`` a dialog asks for the joint settings and previews the mate live
        (on a copy of the model). The joint stores both anchors; the child's geometry is
        not rewritten, so deleting the joint returns the child to its own placement.
        """
        doc = self.document
        problem = self._mate_problem(parent, child)
        if problem:
            self.log(f"Add joint: {problem}")
            return None
        if spec is None:
            if parent.origin is not None and child.origin is not None:
                rule = "joint origins meet (z axes opposed; Flip aligns them)"
            elif face_to_face(parent.target.mate_feature(), child.target.mate_feature()):
                rule = "face to face"
            else:
                rule = "coaxial"
            dialog = JointDialog(
                (parent.link, doc.display_name(parent.link)),
                (child.link, doc.display_name(child.link)),
                parent.target.feature,
                child.target.feature,
                rule,
                f"{doc.display_name(child.link)}_joint",
                self,
            )

            def preview() -> None:
                trial = doc.model.model_copy(deep=True)
                try:
                    self._mate_edit(parent, child, dialog.spec())(trial)
                except (edits.EditError, ValueError):
                    return
                self.viewport.sync(doc.part_displays(trial))

            dialog.preview_changed.connect(preview)
            preview()
            accepted = dialog.exec() == JointDialog.DialogCode.Accepted
            self.viewport.sync(doc.part_displays())
            self.viewport.clear_face()
            if not accepted:
                return None
            spec = dialog.spec()
        try:
            joint_id = doc.execute(f"Add joint {spec.name}", self._mate_edit(parent, child, spec))
        except (edits.EditError, ValueError) as exc:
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
                "show_link_origins": self.link_origins_action.isChecked(),
                "show_joint_origins": self.joint_origins_action.isChecked(),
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
        self.link_origins_action.setChecked(workspace.show_link_origins)
        self.joint_origins_action.setChecked(workspace.show_joint_origins)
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
