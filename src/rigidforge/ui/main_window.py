"""Main window: 3D viewport, dock layout, imports, and ``workspace.json`` load/save.

The File menu's new/open/save/recover rules live in ``rigidforge.ui.project_files`` (task
13); the window supplies the dialogs (``ask``, ``choose_project_file``, ``choose_save_path``,
which tests replace) and loads an opened project's geometry in worker processes.

Every dock is live: the project tree, properties, physics and validation (task 11: mass
properties and the validation report recomputed after every edit), and the log.
"""

import math
import os
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from uuid import UUID

from PySide6.QtCore import QByteArray, QItemSelectionModel, QModelIndex, QPoint, Qt
from PySide6.QtGui import QAction, QCloseEvent, QCursor, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QDockWidget,
    QFileDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QTabWidget,
    QToolButton,
    QWidget,
)

from rigidforge.app import collision as collision_view
from rigidforge.app import desktop
from rigidforge.app import reimport as reimport_view
from rigidforge.app.action_log import action
from rigidforge.app.joints import JointSpec, length_marks
from rigidforge.app.mating import (
    NOT_A_TREE_SIDE,
    NOT_IN_LINK,
    MatePick,
    PlannedOrigin,
    add_joint_origin,
    between_faces_origin,
    empty_links,
    face_origin,
    is_flat_face,
    mate_edit,
    mate_problem,
    mate_rule,
    pick_face,
    pick_origin,
    tree_side,
)
from rigidforge.app.reimport import ReimportPlan
from rigidforge.app.text import describe_face, geometry_failures, import_failure
from rigidforge.app.workspace import (
    Workspace,
    decode_blob,
    encode_blob,
    load_workspace,
    save_workspace,
)
from rigidforge.core import edits
from rigidforge.core.model_diff import format_pose
from rigidforge.core.project import PROJECT_SUFFIX
from rigidforge.core.store import is_project
from rigidforge.core.transforms import pose_from_matrix
from rigidforge.core.validation import validate
from rigidforge.importers.faces import FaceInfo, SnapTarget, SurfaceKind, snap_target
from rigidforge.importers.snap_points import MeshFaces, transform_points
from rigidforge.importers.snap_points import snap_points as face_snap_points
from rigidforge.importers.tessellation import DEFAULT_ANGULAR_DEFLECTION, DEFAULT_LINEAR_DEFLECTION
from rigidforge.jobs import LoadedStep, load_step
from rigidforge.physics.live import ModelMass, equivalent_ellipsoid
from rigidforge.samples import HEXAPOD_LEG, copy_folder
from rigidforge.ui.about import AboutDialog
from rigidforge.ui.actions import EditActions
from rigidforge.ui.branding import close_splash, splash_message
from rigidforge.ui.collision import CollisionComputer
from rigidforge.ui.document import ItemKind, ProjectDocument
from rigidforge.ui.export_dialog import ExportDialog, Exporter, ExportSettings
from rigidforge.ui.file_dialogs import (
    FOLDER_FILTER,
    open_file,
    open_project,
    save_project_dialog,
)
from rigidforge.ui.joint_dialog import JointDialog
from rigidforge.ui.joint_sliders import JointSliders
from rigidforge.ui.materials_dialog import MaterialsDialog
from rigidforge.ui.menus import popup
from rigidforge.ui.physics_panel import PhysicsPanel
from rigidforge.ui.project_files import ProjectFiles
from rigidforge.ui.project_tree import (
    GROUP_JOINTS,
    GROUP_LINKS,
    GROUP_UNASSIGNED,
    ID_ROLE,
    KIND_ROLE,
    ProjectTree,
)
from rigidforge.ui.property_panel import PropertyPanel
from rigidforge.ui.reimport import ReimportChoice, ReimportDialog, Reimporter, SourceChecker
from rigidforge.ui.selection import SelectionModel
from rigidforge.ui.settings import (
    Settings,
    SettingsDialog,
    add_recent,
    clear_recent,
    load_settings,
    recent_projects,
    remove_recent,
    save_settings,
)
from rigidforge.ui.shortcuts_dialog import ShortcutsDialog, menu_actions
from rigidforge.ui.style import set_font, set_look
from rigidforge.ui.validation_panel import ValidationPanel
from rigidforge.ui.view_state import ViewState
from rigidforge.ui.worker import WorkerService
from rigidforge.viewport.widget import (
    EMPTY_HINT,
    SNAP_PICK_PX,
    Hover,
    MassMark,
    OriginPick,
    Pick,
    Viewport,
)

LAYOUT_VERSION = 2
"""Passed to ``saveState``/``restoreState``. Bump it when the dock set changes, so an old
saved layout is ignored instead of being half applied."""

APP_NAME = "RigidForge"


STEP_FILTER = "STEP files (*.step *.stp *.STEP *.STP);;All files (*)"


def _row_uuid(value: object) -> UUID | None:
    """A tree row's item id, or ``None`` for a row whose id is a key rather than a UUID:
    headings, and file and sub-assembly rows (PR 19 review)."""
    try:
        return UUID(str(value)) if value is not None else None
    except ValueError:
        return None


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
        "joints",
        "Joints",
        Qt.DockWidgetArea.RightDockWidgetArea,
        "Moving joints (revolute, continuous, prismatic) get a slider here to preview poses.",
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


DOCK_FEATURES = QDockWidget.DockWidgetFeature.NoDockWidgetFeatures
"""Panels stay where they are: no float or close button, and no dragging to another edge
(2026-11-28, at the user's request; the splitters between them still resize them). On
Wayland an app cannot move its own windows, so a floating panel landed over the main window
and could not be dragged (Qt warns "This plugin supports grabbing the mouse only for popup
windows"). Without the close feature Qt disables each panel's show and hide action, so
the View menu no longer lists them (M4 task 9); Reset Layout restores the panels."""
TABBED_DOCKS = ("properties", "physics", "joints", "validation", "log")
"""Panels shown as tabs: the tab names them, so they have no title bar of their own."""


def ask_roles(count: int) -> list[QMessageBox.ButtonRole]:
    """Roles for ``MainWindow.ask``'s buttons: the first choice accepts, the last rejects
    (Cancel), and those between are destructive (Don't Save, Discard, Open Anyway)."""
    if count == 1:
        return [QMessageBox.ButtonRole.AcceptRole]
    middle = [QMessageBox.ButtonRole.DestructiveRole] * (count - 2)
    return [QMessageBox.ButtonRole.AcceptRole, *middle, QMessageBox.ButtonRole.RejectRole]


def dock_object_name(key: str) -> str:
    """Stable object name; ``saveState`` keys the layout by it, so never rename one."""
    return f"dock_{key}"


class MainWindow(QMainWindow):
    """The application window. ``project`` is a ``*.rforge`` file or folder, or ``None``."""

    def __init__(self, project: Path | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("MainWindow")
        self.workspace = Workspace()
        self.docks: dict[str, QDockWidget] = {}
        self.document = ProjectDocument(None, self)
        self.picked_face: tuple[UUID, int, FaceInfo] | None = None
        self.joint_mode = False
        """True between Ctrl+J and the child pick (or Esc)."""
        self._logged_selection: frozenset[UUID] = frozenset()
        self.origin_mode: str | None = None
        """``"face"`` or ``"between"`` while a joint origin is being placed."""
        self._origin_first: Pick | None = None
        self._mate_parent: MatePick | None = None
        """The last picked face (part, face id, world description), for joint snapping."""
        self.selection = SelectionModel(self)
        self._imports: dict[int, tuple[Path, float]] = {}
        self._geometry_jobs: dict[int, tuple[str, str]] = {}
        self._geometry_failures: list[tuple[str, str]] = []
        """Source files of an opened project that would not load, reported together."""
        """Job id to (sha256, asset name) while an opened project's geometry loads."""

        self.materials_dialog: MaterialsDialog | None = None
        self._isolation: frozenset[UUID] | None = None
        """The hidden set Shift+H made, while it still holds (so Shift+H again ends it)."""
        self.settings = load_settings()
        """The user's settings (Edit > Settings), shared by every project."""
        self.worker = WorkerService(self.settings.workers or None, parent=self)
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
        self.tree.row_clicked.connect(self._tree_clicked)
        self.edit_actions = EditActions(self.document, self.selection, self.log, self)
        self.files = ProjectFiles(self)
        self.exporter = Exporter(self)
        self.collisions = CollisionComputer(self)
        self.reimporter = Reimporter(self)
        self.source_checker = SourceChecker(self)
        self.files.on_sources_changed.connect(self.source_checker.check)
        self._dirty = False
        self.document.undo_stack.on_clean_changed.connect(self._on_clean_changed)
        self.document.changed.connect(self._on_document_changed)
        self.document.pose_changed.connect(self._on_pose_changed)
        self.selection.changed.connect(self._on_selection_changed)
        self.viewport.clicked.connect(self._on_viewport_clicked)
        self.viewport.context_requested.connect(self._viewport_menu)
        self.viewport.hovered.connect(self._on_viewport_hovered)
        self._mesh_faces: dict[str, MeshFaces] = {}
        self._hover_snap: tuple[UUID, int, SnapTarget] | None = None
        """The snap point highlighted under the cursor while placing a joint origin on a
        face (only when the cursor is near one; otherwise a click snaps where it lands)."""

        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("log_view")
        self.log_view.setReadOnly(True)
        for spec in DOCKS:
            self._add_dock(spec)
        self.tabifyDockWidget(self.docks["properties"], self.docks["physics"])
        self.tabifyDockWidget(self.docks["physics"], self.docks["joints"])
        self.tabifyDockWidget(self.docks["validation"], self.docks["log"])
        self.docks["properties"].raise_()
        self.docks["validation"].raise_()
        self._apply_default_sizes()
        self._default_state = self.saveState(LAYOUT_VERSION)

        self.apply_settings(self.settings)
        self._build_menus()
        self._update_visibility_actions()
        self._build_status_bar()
        self._refresh_physics()
        self.statusBar().showMessage("Ready")
        self.update_title()
        if project is not None:
            splash_message(f"Opening {project.name}")
            self.files.open(project, create=True)
        else:  # an untitled project a crashed session left unsaved (M4 task 5)
            self.files.offer_untitled_recovery()

    # -- construction --------------------------------------------------------------------

    def _add_dock(self, spec: DockSpec) -> None:
        dock = QDockWidget(spec.title, self)
        dock.setObjectName(dock_object_name(spec.key))
        dock.setFeatures(DOCK_FEATURES)
        if spec.key in TABBED_DOCKS:
            dock.setTitleBarWidget(QWidget(dock))  # an empty bar: the tab is the title
        if spec.key == "log":
            dock.setWidget(self.log_view)
        elif spec.key == "project":
            dock.setWidget(self.tree)
        elif spec.key == "properties":
            self.properties = PropertyPanel(self.document, self.selection, spec.empty_text)
            self.properties.compute_collisions.connect(lambda ids: self.collisions.compute(ids))
            dock.setWidget(self.properties)
        elif spec.key == "joints":
            self.joint_sliders = JointSliders(self.document, spec.empty_text)
            dock.setWidget(self.joint_sliders)
        elif spec.key == "physics":
            self.physics = PhysicsPanel(self.document, self.selection, spec.empty_text)
            dock.setWidget(self.physics)
        elif spec.key == "validation":
            self.validation = ValidationPanel(
                self.selection, lambda i: i in self.document.all_ids()
            )
            self.validation.count_changed.connect(self._on_issue_count)
            dock.setWidget(self.validation)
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
        for text, name, shortcut, slot in (
            ("&New Project", "action_new", QKeySequence.StandardKey.New, self.files.new),
            (
                "&Open Project...",
                "action_open",
                QKeySequence.StandardKey.Open,
                self.files.open_dialog,
            ),
            ("&Save", "action_save", QKeySequence.StandardKey.Save, self.files.save),
            ("Save &As...", "action_save_as", QKeySequence.StandardKey.SaveAs, self.files.save_as),
        ):
            item = QAction(text, self)
            item.setObjectName(name)
            if shortcut is not None:
                item.setShortcut(QKeySequence(shortcut))
            item.triggered.connect(lambda _=False, slot=slot: slot())
            file_menu.addAction(item)
            if name == "action_open":
                self.recent_menu = file_menu.addMenu("Open &Recent")
                self.recent_menu.setObjectName("menu_recent")
                self.recent_menu.setToolTipsVisible(True)
                self.recent_menu.aboutToShow.connect(self._fill_recent_menu)
        file_menu.addSeparator()
        self.import_action = QAction("&Import STEP...", self)
        self.import_action.setObjectName("action_import_step")
        self.import_action.setShortcut(QKeySequence("Ctrl+I"))
        self.import_action.triggered.connect(self._choose_step_file)
        file_menu.addAction(self.import_action)
        self.reimport_action = QAction("&Re-import Source File...", self)
        self.reimport_action.setObjectName("action_reimport")
        self.reimport_action.setShortcut(QKeySequence("Ctrl+Shift+I"))
        self.reimport_action.setToolTip(
            "Replace the STEP file the selected parts come from with a changed one, keeping "
            "links, joints and settings"
        )
        self.reimport_action.triggered.connect(lambda _=False: self._reimport(refresh=False))
        file_menu.addAction(self.reimport_action)
        self.refresh_action = QAction("Re&fresh From Source File", self)
        self.refresh_action.setObjectName("action_refresh_source")
        self.refresh_action.setShortcut(QKeySequence("Ctrl+Alt+I"))
        self.refresh_action.setToolTip(
            "Re-read the selected parts' STEP file from where it was imported"
        )
        self.refresh_action.triggered.connect(lambda _=False: self._reimport(refresh=True))
        file_menu.addAction(self.refresh_action)
        self.export_action = QAction("&Export...", self)
        self.export_action.setObjectName("action_export")
        self.export_action.setShortcut(QKeySequence("Ctrl+E"))
        self.export_action.setToolTip("Write URDF, MJCF, SDF and USD files, with meshes")
        self.export_action.triggered.connect(lambda _=False: self.exporter.open_dialog())
        file_menu.addAction(self.export_action)
        file_menu.addSeparator()
        quit_action = QAction("&Quit", self)
        quit_action.setObjectName("action_quit")
        # The platform's Quit keys, or Ctrl+Q where it has none (offscreen, some desktops).
        quit_action.setShortcuts(
            QKeySequence.keyBindings(QKeySequence.StandardKey.Quit) or [QKeySequence("Ctrl+Q")]
        )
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
        self.add_origin_between_action.setShortcut(QKeySequence("Ctrl+Alt+J"))
        self.add_origin_between_action.triggered.connect(lambda: self.start_joint_origin("between"))
        edit_menu.addAction(self.add_origin_between_action)
        edit_menu.addSeparator()
        materials_action = QAction("&Materials...", self)
        materials_action.setObjectName("action_materials")
        materials_action.setShortcut(QKeySequence("Ctrl+Shift+M"))
        materials_action.setToolTip("The project's material library: names and densities")
        materials_action.triggered.connect(lambda _=False: self.open_materials())
        edit_menu.addAction(materials_action)
        settings_action = QAction("Se&ttings...", self)
        settings_action.setObjectName("action_settings")
        settings_action.setShortcut(QKeySequence("Ctrl+,"))
        settings_action.setMenuRole(QAction.MenuRole.PreferencesRole)
        settings_action.setToolTip("Viewport look, autosave and export defaults")
        settings_action.triggered.connect(lambda _=False: self.open_settings())
        edit_menu.addAction(settings_action)
        self.cancel_joint_action = QAction("Cancel Joint", self)
        self.cancel_joint_action.setShortcut(QKeySequence("Escape"))
        self.cancel_joint_action.triggered.connect(self.cancel_joint)
        self.cancel_joint_action.setEnabled(False)  # Esc is only taken while making a joint
        self.addAction(self.cancel_joint_action)

        view_menu = bar.addMenu("&View")
        # One key toggles (user request): H hides the selection or shows it again, Shift+H
        # isolates it or ends the isolation. Show All is Ctrl+Shift+H: Alt+H opens Help.
        self.hide_action = QAction("&Hide Selected", self)
        self.hide_action.setObjectName("action_hide")
        self.hide_action.setShortcut(QKeySequence("H"))
        self.hide_action.setToolTip("Hide the selection, or show it again if it is hidden")
        self.hide_action.triggered.connect(lambda _=False: self.toggle_hidden_selected())
        self.isolate_action = QAction("&Isolate Selected", self)
        self.isolate_action.setObjectName("action_isolate")
        self.isolate_action.setShortcut(QKeySequence("Shift+H"))
        self.isolate_action.setToolTip("Show only the selection; again to show everything")
        self.isolate_action.triggered.connect(lambda _=False: self.toggle_isolate())
        self.unhide_action = QAction("Show &All", self)
        self.unhide_action.setObjectName("action_show_all")
        self.unhide_action.setShortcut(QKeySequence("Ctrl+Shift+H"))
        self.unhide_action.setToolTip("Show every hidden item")
        self.unhide_action.triggered.connect(lambda _=False: self.view_state.show_all())
        for item in (self.hide_action, self.isolate_action, self.unhide_action):
            view_menu.addAction(item)
        view_menu.addSeparator()
        self.joint_origins_action = QAction("Show &Joint Origins", self)
        self.joint_origins_action.setObjectName("action_joint_origins")
        self.joint_origins_action.setCheckable(True)
        self.joint_origins_action.setChecked(True)
        self.joint_origins_action.setShortcut(QKeySequence("J"))
        self.joint_origins_action.toggled.connect(self.viewport.set_show_joint_origins)
        view_menu.addAction(self.joint_origins_action)
        self.link_origins_action = QAction("Show &Link Origins", self)
        self.link_origins_action.setObjectName("action_link_origins")
        self.link_origins_action.setCheckable(True)
        self.link_origins_action.setShortcut(QKeySequence("O"))
        self.link_origins_action.setToolTip("A small x/y/z triad at each link's frame")
        self.link_origins_action.toggled.connect(self.viewport.set_show_link_origins)
        view_menu.addAction(self.link_origins_action)
        self.mass_action = QAction("Show &Mass Properties", self)
        self.mass_action.setObjectName("action_mass_properties")
        self.mass_action.setCheckable(True)
        self.mass_action.setShortcut(QKeySequence("M"))
        self.mass_action.setToolTip(
            "Each link's centre of mass and inertia ellipsoid (the selected links, or all)"
        )
        self.mass_action.toggled.connect(lambda _on: self._update_mass_marks())
        view_menu.addAction(self.mass_action)
        self.collision_action = QAction("Show &Collision Shapes", self)
        self.collision_action.setObjectName("action_collision_shapes")
        self.collision_action.setCheckable(True)
        self.collision_action.setShortcut(QKeySequence("C"))
        self.collision_action.setToolTip(
            "Each part's computed convex hull or pieces, drawn see-through"
        )
        self.collision_action.toggled.connect(lambda _on: self.update_collision_shapes())
        view_menu.addAction(self.collision_action)
        self.lengths_action = QAction("Show Joint &Lengths", self)
        self.lengths_action.setObjectName("action_joint_lengths")
        self.lengths_action.setCheckable(True)
        self.lengths_action.setShortcut(QKeySequence("L"))
        self.lengths_action.setToolTip(
            "A line from each link's parent joint to each of its child joints, labelled with "
            "its length"
        )
        self.lengths_action.toggled.connect(lambda _on: self._update_joint_lengths())
        view_menu.addAction(self.lengths_action)
        view_menu.addSeparator()
        self.reset_camera_action = QAction("Reset &Camera", self)
        self.reset_camera_action.setObjectName("action_reset_camera")
        self.reset_camera_action.setShortcuts([QKeySequence("Home"), QKeySequence("R")])
        self.reset_camera_action.triggered.connect(self.viewport.reset_camera)
        view_menu.addAction(self.reset_camera_action)
        view_menu.addSeparator()
        reset = QAction("&Reset Layout", self)
        reset.setObjectName("action_reset_layout")
        reset.setShortcut(QKeySequence("Ctrl+Shift+R"))
        reset.triggered.connect(self.reset_layout)
        view_menu.addAction(reset)

        help_menu = bar.addMenu("&Help")
        shortcuts = QAction("&Keyboard Shortcuts", self)
        shortcuts.setObjectName("action_shortcuts")
        shortcuts.setShortcut(QKeySequence("Ctrl+?"))
        shortcuts.triggered.connect(lambda _=False: self.show_shortcuts())
        help_menu.addAction(shortcuts)
        sample = QAction("Open &Sample Project", self)
        sample.setObjectName("action_open_sample")
        sample.setToolTip("Copy the hexapod leg sample to your Documents folder and open it")
        sample.triggered.connect(lambda _=False: self.open_sample())
        help_menu.addAction(sample)
        file_type = QAction("Remove .rforge &File Type", self)
        file_type.setObjectName("action_remove_file_type")
        file_type.setToolTip(
            "Remove the .rforge file type and icons this AppImage registered for you"
        )
        file_type.triggered.connect(lambda _=False: self.remove_file_type())
        help_menu.aboutToShow.connect(
            lambda: file_type.setVisible(desktop.file_type_registered(os.environ))
        )
        file_type.setVisible(desktop.file_type_registered(os.environ))
        help_menu.addAction(file_type)
        help_menu.addSeparator()
        about = QAction("&About RigidForge", self)
        about.setObjectName("action_about")
        about.triggered.connect(lambda _=False: self.show_about())
        help_menu.addAction(about)
        self._annotate_tooltips()

    def remove_file_type(self) -> bool:
        """Help > Remove .rforge File Type: undo what an AppImage registered for the user
        (``app.desktop``). Shown only while there is something to remove."""
        try:
            removed = desktop.remove_file_type(os.environ)
        except OSError as error:  # a file the user cannot delete, say: tell, never crash
            self.log(f"Could not remove the .rforge file type: {error}")
            left = "still registered" if desktop.file_type_registered(os.environ) else "gone"
            self.ask(
                "Remove .rforge File Type",
                f"The .rforge file type could not be removed completely:\n\n{error}\n\n"
                f"Its files are {left}.",
                ["OK"],
            )
            return False
        text = (
            "The .rforge file type and its icons are removed. They come back the next time "
            "RigidForge starts from its menu entry; remove the AppImage (for example in "
            "Gear Lever) to remove them for good."
            if removed
            else "No .rforge file type was registered for you."
        )
        self.log("Removed the .rforge file type" if removed else "No .rforge file type to remove")
        self.ask("Remove .rforge File Type", text, ["OK"])
        return removed

    def _build_status_bar(self) -> None:
        self.progress_bar = QProgressBar()
        self.progress_bar.setObjectName("job_progress")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setMaximumWidth(220)
        self.progress_bar.setTextVisible(True)
        self.cancel_button = QToolButton()
        self.cancel_button.setObjectName("job_cancel")
        self.cancel_button.setText("Cancel")
        self.cancel_button.clicked.connect(self.cancel_jobs)
        self.statusBar().addPermanentWidget(self.progress_bar)
        self.statusBar().addPermanentWidget(self.cancel_button)
        self._show_busy(False)

    def show_busy(self, busy: bool) -> None:
        """Show the progress bar and its Cancel button (imports, geometry loads, exports)."""
        self._show_busy(busy)

    def _show_busy(self, busy: bool) -> None:
        self.progress_bar.setVisible(busy)
        self.cancel_button.setVisible(busy)
        if not busy:
            self.progress_bar.setValue(0)

    def _on_clean_changed(self, clean: bool) -> None:
        # Use the signal's value: the stack also emits this while it is being destroyed.
        self._dirty = not clean
        self.update_title()

    @property
    def project_path(self) -> Path | None:
        """The open project's file or folder (``None`` while untitled)."""
        return self.document.project_path

    def update_title(self) -> None:
        """``name - RigidForge``, with ``*`` after the name while there are unsaved edits and
        "(read-only)" when saving must go elsewhere."""
        path = self.project_path
        name = path.name if path is not None else None
        files = getattr(self, "files", None)  # not yet while the window is built
        dirty = "*" if self._dirty or (files is not None and files.pose_dirty) else ""
        if name is None:
            self.setWindowTitle(f"{APP_NAME}{dirty and ' *'}")
        else:
            read_only = " (read-only)" if self.document.read_only else ""
            self.setWindowTitle(f"{name}{dirty}{read_only} - {APP_NAME}")

    # -- dialogs (replaced in tests) ------------------------------------------------------

    def ask(self, title: str, text: str, choices: Sequence[str]) -> str:
        """Ask a question with one button per choice; returns the chosen label. The first
        choice is the default; closing the box picks the last (Cancel or OK).

        Each button gets a role (``ask_roles``), so the style places them in the desktop's
        order: on GNOME, Cancel left of the default, which sits on the right (M2 task 28).
        A splash screen still up at start-up closes first, so it cannot hide the question."""
        close_splash()
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(text)
        roles = ask_roles(len(choices))
        buttons = [box.addButton(c, r) for c, r in zip(choices, roles, strict=True)]
        box.setDefaultButton(buttons[0])
        box.setEscapeButton(buttons[-1])
        box.exec()
        clicked = box.clickedButton()
        return next((c for c, b in zip(choices, buttons, strict=True) if b is clicked), choices[-1])

    def choose_project_file(self, title: str, start: Path) -> Path | None:
        """A project file or a project folder (or a folder's ``project.json``)."""
        return open_project(self, title, start)

    def open_materials(self) -> MaterialsDialog:
        """Edit > Materials: one library dialog, raised if already open (not modal, so the
        Properties panel and undo stay usable beside it)."""
        if self.materials_dialog is None:
            self.materials_dialog = MaterialsDialog(self.document, self)
        self.materials_dialog.show()
        self.materials_dialog.raise_()
        self.materials_dialog.activateWindow()
        return self.materials_dialog

    def choose_settings(self, settings: Settings) -> Settings | None:
        dialog = SettingsDialog(settings, self)
        return dialog.settings() if dialog.exec() == SettingsDialog.DialogCode.Accepted else None

    def open_settings(self) -> None:
        """Edit > Settings: apply and keep what the dialog returns."""
        chosen = self.choose_settings(self.settings)
        if chosen is not None and chosen != self.settings:
            self.apply_settings(chosen)
            save_settings(chosen)
            self.log("Settings changed")

    def apply_settings(self, settings: Settings) -> None:
        self.settings = settings
        self.viewport.set_options(settings.view)
        self.files.set_autosave_interval(settings.autosave_seconds)
        self.properties.joint_defaults = settings.joints
        self.properties.default_density = settings.density
        self.edit_actions.copy_matching_mass = settings.copy_matching_mass
        self.worker.set_max_workers(settings.workers)
        app = QApplication.instance()
        if isinstance(app, QApplication):
            set_look(app, settings.look)
            set_font(app, settings.font, settings.font_family, settings.font_size)

    def choose_export_settings(
        self, settings: ExportSettings, issues: list[str], blocked: bool
    ) -> ExportSettings | None:
        dialog = ExportDialog(settings, issues, blocked, self)
        return dialog.settings() if dialog.exec() == ExportDialog.DialogCode.Accepted else None

    def choose_save_path(
        self, title: str, suggested: Path, folder: bool
    ) -> tuple[Path, bool] | None:
        """Where to save, and whether as a folder: the dialog's file type chooses (a save
        dialog either way, since a new folder need not exist)."""
        dialog = self.save_dialog(title, suggested, folder)
        if not dialog.exec() or not dialog.selectedFiles():
            return None
        return Path(dialog.selectedFiles()[0]), dialog.selectedNameFilter() == FOLDER_FILTER

    def save_dialog(self, title: str, suggested: Path, folder: bool) -> QFileDialog:
        return save_project_dialog(self, title, suggested, folder)

    def _dialog_start(self) -> Path:
        return self.files.dialog_folder()

    def _tree_menu(self, position: QPoint) -> None:
        index = self.tree.indexAt(position)
        selected = self.tree.selectionModel()
        if index.isValid() and index.data(KIND_ROLE) == "group":
            # A heading (Links, Joints, Unassigned parts, a link's Joint origins): its own
            # menu, for adding to it and hiding or showing all of it (user report).
            self.selection.clear()
            menu = self.group_menu(str(index.data(ID_ROLE)))
            popup(menu, self.tree.viewport().mapToGlobal(position))
            return
        if not index.isValid():  # empty space: what does not need a selection
            self.selection.clear()
        elif not selected.isSelected(index):
            # A row that is not selected: the menu is for it (user report), as in a file
            # manager. Selecting it goes through the tree, so a file or sub-assembly row
            # selects its parts and a group row selects nothing.
            selected.select(
                index,
                QItemSelectionModel.SelectionFlag.ClearAndSelect
                | QItemSelectionModel.SelectionFlag.Rows,
            )
            self.tree.setCurrentIndex(index)
        menu = self.context_menu("tree")
        popup(menu, self.tree.viewport().mapToGlobal(position))

    def _viewport_menu(self, pick: object) -> None:
        """Right click in the viewport: select the part or origin under the cursor (unless
        it is part of the selection already; a part's face is not picked), then show its
        menu at the cursor."""
        if self.joint_mode or self.origin_mode is not None:
            menu = QMenu(self)
            menu.addAction(self.cancel_joint_action)
            popup(menu, QCursor.pos())
            return
        if isinstance(pick, OriginPick):
            if pick.origin_id not in self.selection.ids:
                self.selection.set({pick.origin_id})
        elif isinstance(pick, Pick):
            # Select the part for the menu, but pick no face (user report): no face overlay
            # or axis, unlike a left click.
            if pick.part_id not in self._selected_part_ids():
                self._set_picked_face(None)
                self.selection.set({pick.part_id})
        else:
            self.selection.clear()
        popup(self.context_menu("viewport"), QCursor.pos())

    def _selected_part_ids(self) -> set[UUID]:
        """Parts selected directly or through a selected link."""
        doc = self.document
        ids = doc.expand_groups(self.selection.ids)
        return ids | {p.id for p in doc.model.parts if p.link in ids}

    def context_menu(self, where: str) -> QMenu:
        """The right-click menu for the current selection (M2 task 23): short, and specific
        to what is selected (user report), built from the menu bar's actions so keys and
        enabling match.

        Parts: Make Link, Move to Link, Unassign; links: Duplicate, Group Links, Move to
        Group, Ungroup; link groups: Duplicate, Ungroup (task 26); then Hide or Show,
        Isolate, Rename (one item) and Delete. Joints and joint origins: Hide or Show,
        Rename, Delete. A mixed selection: Hide or Show, Isolate, Delete. Nothing
        selected: in the tree Add Link and Import STEP, in the viewport Reset Camera and a
        Show submenu; and Show All when something is hidden.
        """
        doc = self.document
        kinds = {doc.kind_of(i) for i in self.selection.ids} - {None}
        menu = QMenu(self)
        menu.setObjectName(f"context_menu_{where}")
        e = self.edit_actions

        def section(*actions: QAction) -> None:
            shown = [a for a in actions if a.isEnabled()]
            if shown and menu.actions():
                menu.addSeparator()
            for item in shown:
                menu.addAction(item)

        single = len(self.selection.ids) == 1
        if not kinds:
            if where == "tree":
                section(e.add_link, self.import_action)
            else:
                section(self.reset_camera_action)
                show = menu.addMenu("Show")
                for item in (
                    self.joint_origins_action,
                    self.link_origins_action,
                    self.mass_action,
                    self.collision_action,
                    self.lengths_action,
                ):
                    show.addAction(item)
            section(self.unhide_action)
            return menu
        if kinds == {ItemKind.PART}:
            section(e.make_link)
            links = doc.model.links
            if links:
                move = menu.addMenu("Move to Link")
                for link in links:
                    item = move.addAction(link.name)
                    item.triggered.connect(lambda _=False, lid=link.id: e.do_move_to_link(lid))
            section(e.unassign)
        elif kinds == {ItemKind.LINK}:
            section(e.duplicate, e.group_links)
            groups = doc.model.link_groups
            if groups:
                move = menu.addMenu("Move to Group")
                move.setObjectName("menu_move_to_group")
                for group in groups:
                    item = move.addAction(group.name)
                    item.triggered.connect(lambda _=False, gid=group.id: e.do_move_to_group(gid))
            section(e.ungroup)
            section(e.link_frame_origin)
        elif kinds == {ItemKind.LINK_GROUP}:
            section(e.duplicate, e.ungroup)
        visible = kinds & {
            ItemKind.PART,
            ItemKind.LINK,
            ItemKind.JOINT,
            ItemKind.JOINT_ORIGIN,
            ItemKind.LINK_GROUP,
        }
        if visible:
            hiding: list[QAction] = [self.hide_action]
            if kinds <= {ItemKind.PART, ItemKind.LINK, ItemKind.LINK_GROUP} or len(kinds) > 1:
                hiding.append(self.isolate_action)
            section(*hiding)
        section(*([e.rename] if single else []), e.remove)
        return menu

    def group_members(self, key: str) -> list[UUID]:
        """The items a tree heading holds: ``links``, ``joints``, ``unassigned`` (parts) or
        ``origins:<link id>`` (that link's joint origins)."""
        model = self.document.model
        if key == GROUP_LINKS:
            return [lk.id for lk in model.links]
        if key == GROUP_JOINTS:
            return [j.id for j in model.joints]
        if key == GROUP_UNASSIGNED:
            return [p.id for p in self.document.unassigned_parts()]
        if key.startswith("origins:"):
            link = next((lk for lk in model.links if str(lk.id) == key[8:]), None)
            return [o.id for o in link.joint_origins] if link is not None else []
        return []

    def group_menu(self, key: str) -> QMenu:
        """The right-click menu of a tree heading: what adds to that group, then Hide All
        or Show All of it (Show All when every member is hidden)."""
        menu = QMenu(self)
        menu.setObjectName("context_menu_group")
        add: list[QAction] = {
            GROUP_LINKS: [self.edit_actions.add_link],
            GROUP_JOINTS: [self.add_joint_action],
            GROUP_UNASSIGNED: [self.import_action],
        }.get(key, [self.add_origin_action, self.add_origin_between_action])
        for item in add:  # shown even when greyed out, so the heading says what it holds
            menu.addAction(item)
        members = self.group_members(key)
        if members:
            title = {
                GROUP_LINKS: "Links",
                GROUP_JOINTS: "Joints",
                GROUP_UNASSIGNED: "Unassigned Parts",
            }.get(key, "Joint Origins")
            hidden = all(m in self.view_state.hidden for m in members)
            if menu.actions():
                menu.addSeparator()
            toggle = menu.addAction(f"{'Show' if hidden else 'Hide'} All {title}")
            toggle.setObjectName("action_group_visibility")
            toggle.triggered.connect(
                lambda _=False: (
                    self.view_state.show(members) if hidden else self.view_state.hide(members)
                )
            )
        return menu

    def _fill_recent_menu(self) -> None:
        """File > Open Recent: newest first; missing projects disabled; Clear Recent."""
        menu = self.recent_menu
        menu.clear()
        paths = recent_projects()
        for path in paths:
            item = menu.addAction(path.name.removesuffix(PROJECT_SUFFIX) or str(path))
            item.setToolTip(str(path))
            exists = is_project(path)
            item.setEnabled(exists)
            if not exists:
                item.setText(item.text() + " (not found)")
            item.triggered.connect(lambda _=False, p=path: self.open_recent(p))
        if paths:
            menu.addSeparator()
        clear = menu.addAction("Clear Recent")
        clear.setObjectName("action_clear_recent")
        clear.setEnabled(bool(paths))
        clear.triggered.connect(lambda _=False: clear_recent())

    def open_recent(self, path: Path) -> bool:
        """Open a recent project (asking to save unsaved changes first, as File > Open
        does); one that has gone is dropped from the list, with a message."""
        if not is_project(path):
            remove_recent(path)
            self.ask("Open Recent", f"{path} is no longer there; removed from the list.", ["OK"])
            return False
        return self.files.open(path)

    def note_recent(self, path: Path) -> None:
        """A project was opened or saved: put it first in File > Open Recent."""
        add_recent(path, self.settings.recent_count)

    def open_sample(self, folder: Path | None = None) -> Path | None:
        """Help > Open Sample Project: a copy of the hexapod leg, in the documents folder
        unless ``folder`` is given (M4 task 6; PR #11 review)."""
        action("open sample project")
        return self.files.open_sample(HEXAPOD_LEG, folder or copy_folder())

    def show_about(self) -> AboutDialog:
        """Help > About RigidForge: logo, version and licences (M4 task 7)."""
        dialog = AboutDialog(self)
        dialog.show()
        return dialog

    def show_shortcuts(self) -> ShortcutsDialog:
        dialog = ShortcutsDialog(self.menuBar(), self)
        dialog.show()
        return dialog

    def _annotate_tooltips(self) -> None:
        """Every menu action's tooltip ends with its keys (``(Ctrl+D)``)."""
        for _path, item in menu_actions(self.menuBar()):
            keys = ", ".join(
                k.toString(QKeySequence.SequenceFormat.NativeText) for k in item.shortcuts()
            )
            tip = item.toolTip() or item.text().replace("&", "")
            if keys and not tip.endswith(f"({keys})"):
                item.setToolTip(f"{tip} ({keys})")

    # -- messages ------------------------------------------------------------------------

    def log(self, message: str) -> None:
        """Append a line to the log dock and show it briefly in the status bar."""
        action(f"message: {message}")
        self.log_view.appendPlainText(message)
        self.statusBar().showMessage(message, 5000)

    # -- importing (in worker processes) --------------------------------------------------

    def _reimport(self, refresh: bool) -> int | None:
        asset = reimport_view.selected_asset(self.document, self.selection.ids)
        if asset is None:
            return None
        if refresh:
            return self.reimporter.refresh(asset)
        return self.reimporter.choose_and_start(asset)

    def geometry_loading(self) -> bool:
        """An opened project's geometry is still loading in the workers."""
        return bool(self._geometry_jobs)

    def choose_reimport_file(self, start: Path | None) -> Path | None:
        """The changed STEP file to re-import (tests replace this)."""
        return open_file(self, "Re-import Source File", start or self._dialog_start(), STEP_FILTER)

    def choose_reimport(self, plan: ReimportPlan) -> ReimportChoice | None:
        """The change report: ``None`` if cancelled (tests replace this)."""
        dialog = ReimportDialog(plan, self)
        return dialog.choice() if dialog.exec() == ReimportDialog.DialogCode.Accepted else None

    def _choose_step_file(self) -> None:
        path = open_file(self, "Import STEP", self._dialog_start(), STEP_FILTER)
        if path is not None:
            self.import_step(path)

    def import_step(self, path: Path) -> int:
        """Load and tessellate ``path`` in a worker process. Returns the job id."""
        action(f"import STEP: {path.name}")
        cache = self.geometry_cache_dir()
        job_id = self.worker.submit(
            load_step,
            str(path),
            None,
            DEFAULT_LINEAR_DEFLECTION,
            DEFAULT_ANGULAR_DEFLECTION,
            str(cache) if cache is not None else None,
        )
        self._imports[job_id] = (path, time.perf_counter())
        self.log(f"Importing {path.name}...")
        self.progress_bar.setFormat(f"{path.name}: %p%")
        self._show_busy(True)
        self._update_empty_state()
        return job_id

    def cancel_jobs(self) -> None:
        """The progress bar's Cancel: stop imports, geometry loads and an export."""
        self.cancel_imports()
        self.exporter.cancel()

    def cancel_imports(self) -> None:
        """Cancel imports and geometry loads in progress."""
        for job_id in [*self._imports, *self._geometry_jobs]:
            self.worker.cancel(job_id)
        self._geometry_jobs.clear()
        if not self._imports:
            self._show_busy(False)

    def geometry_cache_dir(self) -> Path | None:
        """``geometry/`` in the project's cache folder (M2 task 25), or ``None`` for an
        untitled or read-only project."""
        cache = self.document.cache_dir
        return cache / "geometry" if cache is not None else None

    def load_project_geometry(self) -> int:
        """Load every source file the opened model uses from its asset files, in worker
        processes (for a recovered untitled project, M4 task 5, the copies made when its
        files were imported). Returns the number of files submitted."""
        count = 0
        for digest, (asset, scale) in sorted(self.document.geometry_sources().items()):
            file = self.document.asset_file(asset)
            if file is None or not file.is_file():
                continue  # reported when the project was opened
            job_id = self.worker.submit(
                load_step,
                str(file),
                scale,
                DEFAULT_LINEAR_DEFLECTION,
                DEFAULT_ANGULAR_DEFLECTION,
                str(self.geometry_cache_dir()) if self.geometry_cache_dir() else None,
            )
            self._geometry_jobs[job_id] = (digest, asset)
            count += 1
        if count:
            self.log(f"Loading geometry for {count} file{'s' * (count != 1)}...")
            self.progress_bar.setFormat("Loading geometry: %p%")
            self._show_busy(True)
        self._update_empty_state()
        return count

    def _finish_import(self, job_id: int) -> tuple[Path, float] | None:
        entry = self._imports.pop(job_id, None)
        if not self._imports and not self._geometry_jobs:
            self._show_busy(False)
        return entry

    def _finish_geometry(self, job_id: int, result: Any) -> None:
        digest, asset = self._geometry_jobs.pop(job_id)
        if isinstance(result, LoadedStep):
            if result.sha256 != digest:
                self.log(f"Asset {asset} has changed since it was saved; parts may be misplaced")
            first = not self.viewport.parts
            self.document.add_geometry(result, digest)
            if first and self.workspace.camera is None:
                self.viewport.reset_camera()
        elif isinstance(result, str):
            self.log(f"Could not load {asset}: {result}")
            self._geometry_failures.append((asset, result))
        if not self._geometry_jobs:
            if not self._imports:
                self._show_busy(False)
            if isinstance(result, LoadedStep):
                self.log("Geometry loaded")
            failures, self._geometry_failures = self._geometry_failures, []
            if failures:
                self.ask("Some Geometry Is Missing", geometry_failures(failures), ["OK"])
            self._update_empty_state()

    def _on_job_progress(self, job_id: int, phase: str, fraction: float) -> None:
        if job_id in self._geometry_jobs and not self._imports:
            self.progress_bar.setValue(round(100 * fraction))
            return
        if job_id not in self._imports:
            return
        # Reading is one uninterruptible OCCT call: show it as the first 30 %.
        value = 0.3 * fraction if phase == "read" else 0.3 + 0.7 * fraction
        self.progress_bar.setValue(round(100 * value))

    def _on_job_finished(self, job_id: int, result: Any) -> None:
        if job_id in self._geometry_jobs:
            self._finish_geometry(job_id, result)
            return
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
        if job_id in self._geometry_jobs:
            self._finish_geometry(job_id, message)
            return
        entry = self._finish_import(job_id)
        if entry is not None:
            self.log(f"Import of {entry[0].name} failed: {message}")
            self.ask("Import Failed", import_failure(str(entry[0]), message), ["OK"])
            self._update_empty_state()

    def _on_job_cancelled(self, job_id: int) -> None:
        if job_id in self._geometry_jobs:
            self._finish_geometry(job_id, None)
            return
        entry = self._finish_import(job_id)
        if entry is not None:
            self.log(f"Import of {entry[0].name} cancelled")
            self._update_empty_state()

    # -- model, selection and viewport ----------------------------------------------------

    def _update_empty_state(self) -> None:
        """The viewport's hint while nothing is drawn: how to start, loading, or that the
        project's geometry is missing (the tree shows its own empty state)."""
        if self._imports or self._geometry_jobs:
            hint = "Loading..."
        elif not self.document.model.parts:
            hint = EMPTY_HINT
        else:
            hint = "The project's geometry could not be loaded (see the Log)"
        self.viewport.set_hint(hint)

    def _on_document_changed(self) -> None:
        self._update_empty_state()
        self.add_joint_action.setEnabled(len(self.document.model.links) >= 2)
        self.viewport.sync(self.document.part_displays())
        self.selection.prune(self.document.all_ids())
        self.view_state.prune(self.document.all_ids())
        self._on_view_state_changed()
        self._update_always_links()
        self._update_link_origins()
        self._sync_joint_origins()
        self._on_selection_changed(self.selection.ids)  # names in the status bar may change
        self._refresh_physics()
        self.update_collision_shapes()
        self._update_loops()

    def _update_loops(self) -> None:
        """Loop constraints (M3 task 8): a line between each one's frames at the pose shown."""
        doc = self.document
        ends = []
        for loop in doc.model.loop_constraints:
            frames = doc.loop_frames_world(loop)
            if frames is not None:
                a, b = frames
                ends.append((a[:3, 3], b[:3, 3], loop.id in self.selection.ids))
        self.viewport.set_loops(ends)

    def _update_joint_lengths(self) -> None:
        """View > Show Joint Lengths (issue 17): lines between joint frames at the pose
        shown, for the links and joints not hidden."""
        if not hasattr(self, "lengths_action"):
            return
        marks: list[tuple[Sequence[float], Sequence[float], str]] = []
        if self.lengths_action.isChecked():
            doc = self.document
            found = length_marks(doc.model, doc.joint_positions, self.view_state.hidden)
            marks = [(m.start, m.end, m.label) for m in found]
        self.viewport.set_joint_lengths(marks)

    def update_collision_shapes(self) -> None:
        """View > Show Collision Shapes: draw the parts' computed hulls or pieces."""
        show = self.collision_action.isChecked()
        if show:
            doc = self.document
            self.viewport.set_collision_shapes(
                collision_view.display_pieces(doc.cache_dir, doc.model.parts)
            )
        self.viewport.set_show_collision_shapes(show)

    def _on_pose_changed(self) -> None:
        """The joint preview moved (task 12): redraw everything that sits in the world."""
        self.viewport.sync(self.document.part_displays())
        self._on_view_state_changed()  # joints, joint origins, link origins
        self._update_mass_marks()
        self._update_loops()
        self._set_picked_face(None)  # its world description is from the old pose

    # -- physics and validation (task 11) -------------------------------------------------

    def _refresh_physics(self) -> None:
        """Recompute mass properties and the validation report (cheap: unit-density
        geometry results are cached), and show them."""
        self.mass: ModelMass = self.document.mass_properties()
        model = self.document.model
        empty = not model.links and not model.parts  # nothing imported yet: no complaints
        report = () if empty else validate(model).issues
        self.validation.set_issues((*report, *self.mass.issues))
        self.physics.set_mass(self.mass)
        self._update_mass_marks()

    def _on_issue_count(self, errors: int, warnings: int) -> None:
        parts = [f"{errors} error{'s' * (errors != 1)}"] if errors else []
        parts += [f"{warnings} warning{'s' * (warnings != 1)}"] if warnings else []
        title = f"Validation ({', '.join(parts)})" if parts else "Validation"
        self.docks["validation"].setWindowTitle(title)

    def mass_links(self) -> list[UUID]:
        """Links whose mass marks show: those the selection is about, else every link."""
        doc = self.document
        chosen: set[UUID] = set()
        for item_id in doc.expand_groups(self.selection.ids):
            kind = doc.kind_of(item_id)
            if kind == ItemKind.LINK:
                chosen.add(item_id)
            elif kind == ItemKind.PART:
                part = doc.part(item_id)
                if part is not None and part.link is not None:
                    chosen.add(part.link)
            elif kind == ItemKind.JOINT:
                joint = doc.joint(item_id)
                if joint is not None:
                    chosen.add(joint.child)
        hidden = self.view_state.hidden
        links = [lk.id for lk in doc.model.links if not chosen or lk.id in chosen]
        return [i for i in links if i not in hidden]

    def _update_mass_marks(self) -> None:
        if not self.mass_action.isChecked() or not hasattr(self, "mass"):
            self.viewport.show_mass_marks([])
            return
        world = self.document.world()
        marks: list[MassMark] = []
        for link_id in self.mass_links():
            result = self.mass.links.get(link_id)
            if result is None or link_id not in world:
                continue
            frame = world[link_id]
            com = frame[:3, :3] @ result.props.com + frame[:3, 3]
            radii, axes = equivalent_ellipsoid(result.props.mass, result.props.inertia)
            marks.append(
                MassMark(
                    (float(com[0]), float(com[1]), float(com[2])),
                    (float(radii[0]), float(radii[1]), float(radii[2])),
                    frame[:3, :3] @ axes,
                )
            )
        self.viewport.show_mass_marks(marks)

    def _on_selection_changed(self, ids: frozenset[UUID]) -> None:
        """Highlight selected parts, and every part of a selected link."""
        self._update_visibility_actions()
        if hasattr(self, "reimport_action"):
            asset = reimport_view.selected_asset(self.document, ids)
            self.reimport_action.setEnabled(asset is not None)
            self.refresh_action.setEnabled(asset is not None)
        if ids != self._logged_selection:  # the selection signal repeats on model changes
            self._logged_selection = ids
            names = sorted(self.document.display_name(i) for i in ids)
            more = " ..." if len(names) > 8 else ""
            action(f"selection: {', '.join(names[:8]) or 'none'}{more}")
        parts: set[UUID] = set()
        for item_id in self.document.expand_groups(ids):
            if self.document.part(item_id) is not None:
                parts.add(item_id)
            elif self.document.link(item_id) is not None:
                parts.update(p.id for p in self.document.parts_of_link(item_id))
        self.viewport.highlight(parts)
        self._update_loops()
        self._update_link_origins()
        self._sync_joint_origins()
        self.viewport.highlight_joints(i for i in ids if self.document.kind_of(i) == ItemKind.JOINT)
        if self.picked_face is not None and self.picked_face[0] not in parts:
            self._set_picked_face(None)
        if hasattr(self, "physics"):
            self.physics.refresh()
            self._update_mass_marks()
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
        mode = (
            f"placing joint origin ({self.origin_mode})"
            if self.origin_mode is not None
            else "joint mode"
            if self.joint_mode
            else "select"
        )
        action(f"click ({mode}{', ctrl' if additive else ''}): {self._describe_pick(pick)}")
        if self.origin_mode is not None:  # placing a joint origin: clicks pick faces
            if isinstance(pick, Pick):
                self._origin_click(pick)
            return
        if self.joint_mode:  # Ctrl+J: clicks pick the parent side, then the child side
            if pick is not None:
                self._joint_click(pick)
            return
        if isinstance(pick, OriginPick):  # a joint origin, or a link origin: select it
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
        making = self.joint_mode or self.origin_mode is not None
        self.viewport.show_face(part_id, face_id, info, aid=making)
        name = self.document.display_name(part_id)
        self.statusBar().showMessage(f"{name}, face {face_id}: {describe_face(info)}")

    # -- visibility ----------------------------------------------------------------------

    def _visibility_targets(self) -> set[UUID]:
        doc = self.document
        kinds = (ItemKind.LINK, ItemKind.PART, ItemKind.JOINT, ItemKind.JOINT_ORIGIN)
        return {i for i in doc.expand_groups(self.selection.ids) if doc.kind_of(i) in kinds}

    def _selection_hidden(self, targets: set[UUID]) -> bool:
        """Whether any of these items is hidden, directly or through its link."""
        hidden = self.view_state.hidden
        for item_id in targets:
            part = self.document.part(item_id)
            if item_id in hidden or (part is not None and part.link in hidden):
                return True
        return False

    def toggle_hidden_selected(self) -> None:
        """H: show the selection if any of it is hidden, else hide it."""
        targets = self._visibility_targets()
        if not targets:
            return
        if self._selection_hidden(targets):
            self.unhide_selected()
        else:
            self.hide_selected()

    def toggle_isolate(self) -> None:
        """Shift+H: isolate the selection, or show everything if it is isolated already."""
        if self._isolation is not None and self.view_state.hidden == self._isolation:
            action("end isolation")
            self.view_state.show_all()
            return
        self.isolate_selected()

    def _update_visibility_actions(self) -> None:
        targets = self._visibility_targets()
        hidden = bool(targets) and self._selection_hidden(targets)
        self.hide_action.setText("S&how Selected" if hidden else "&Hide Selected")
        self.hide_action.setEnabled(bool(targets))
        isolated = self._isolation is not None and self.view_state.hidden == self._isolation
        if not isolated:
            self._isolation = None
        self.isolate_action.setText("&End Isolation" if isolated else "&Isolate Selected")
        self.isolate_action.setEnabled(bool(targets) or isolated)
        self.unhide_action.setEnabled(bool(self.view_state.hidden))

    def hide_selected(self) -> None:
        """Hide the selected links and parts. The selection stays, so Unhide restores them."""
        targets = self._visibility_targets()
        action(f"hide: {len(targets)} items")
        if targets:
            self.view_state.hide(targets)

    def unhide_selected(self) -> None:
        """Unhide the selected links and parts (a part's hidden link too); if none of the
        selection is hidden, unhide everything (Show All does that directly)."""
        targets = self._visibility_targets()
        for item_id in list(targets):
            part = self.document.part(item_id)
            if part is not None and part.link is not None:
                targets.add(part.link)
        affected = targets & self.view_state.hidden
        action(f"unhide: {len(affected) if affected else 'all'} items")
        if affected:
            self.view_state.show(affected)
        else:
            self.view_state.show_all()

    def isolate_selected(self) -> None:
        targets = self._visibility_targets()
        action(f"isolate: {len(targets)} items")
        if targets:
            self.view_state.isolate(self.document.model, targets)
            self._isolation = self.view_state.hidden
            self._update_visibility_actions()

    def _update_always_links(self) -> None:
        """While making a joint, empty links' origins are drawn (and pickable) even with link
        origins hidden (issue 16); kept current as edits run (PR 19 review)."""
        model = self.document.model
        self.viewport.set_always_links(empty_links(model) if self.joint_mode else ())

    def _update_link_origins(self) -> None:
        """Link frames for the origin triads: links not hidden; selected ones thicker."""
        hidden = self.view_state.hidden
        frames = {
            link_id: frame
            for link_id, frame in self.document.world().items()
            if link_id not in hidden
        }
        self.viewport.set_link_origins(frames, self.document.expand_groups(self.selection.ids))

    def _on_view_state_changed(self) -> None:
        self._update_visibility_actions()
        visible = self.view_state.visible_parts(self.document.model)
        self.viewport.set_visible(visible)
        self._sync_joint_origins()
        hidden = self.view_state.hidden
        self.viewport.sync_joints(
            [d for d in self.document.joint_displays() if d.joint_id not in hidden]
        )
        self._update_link_origins()
        self._update_joint_lengths()  # also after edits and pose changes, which come here
        if self.picked_face is not None and self.picked_face[0] not in visible:
            self._set_picked_face(None)

    # -- joints ----------------------------------------------------------------------------

    def start_joint(self) -> None:
        """Ctrl+J: the next clicks pick a face on the parent link, then one on the child.

        A face already picked on a part in a link counts as the parent pick.
        """
        action("start add joint (Ctrl+J)")
        self._set_joint_mode(True)
        self.viewport.set_picked_origins(())
        if self.picked_face is not None:
            part_id, face_id, info = self.picked_face
            point = info.origin if info.origin is not None else info.centroid
            self._joint_click(Pick(part_id, face_id, point))
            if self._mate_parent is not None:
                return
        self.statusBar().showMessage(
            "Add joint: pick a joint origin, link origin or a face on the parent link, in the "
            "view or the tree (Esc cancels)"
        )

    def cancel_joint(self) -> None:
        """Esc: leave joint mode or joint origin placement."""
        if self.joint_mode or self.origin_mode is not None:
            action("cancel (Esc)")
        if self.joint_mode:
            self._set_joint_mode(False)
            self._set_picked_face(None)
            self.viewport.set_picked_origins(())
            self.statusBar().showMessage("Add joint cancelled", 3000)
        if self.origin_mode is not None:
            self._set_origin_mode(None)
            self._set_picked_face(None)
            self.statusBar().showMessage("Add joint origin cancelled", 3000)

    def _set_joint_mode(self, on: bool) -> None:
        self.joint_mode = on
        self._mate_parent = None
        # An empty link has only its origin to pick: draw it even with O off (issue 16).
        self._update_always_links()
        self.cancel_joint_action.setEnabled(on or self.origin_mode is not None)
        self._update_hover()

    def _update_hover(self) -> None:
        """Hover outlines (and, placing a joint origin on a face, snap points) are on while
        making a joint or a joint origin."""
        self._hover_snap = None
        self.viewport.set_hover_enabled(self.joint_mode or self.origin_mode is not None)

    def _faces_of_mesh(self, key: str, mesh: Any) -> MeshFaces:
        faces = self._mesh_faces.get(key)
        if faces is None:
            faces = self._mesh_faces[key] = MeshFaces(mesh)
        return faces

    def _on_viewport_hovered(self, hover: Hover) -> None:
        """Outline the face under the cursor; placing a joint origin on a face, also mark
        its snap points and the one a click would use (the nearest on screen, else where
        the click snaps by itself)."""
        self._hover_snap = None
        pick = hover.pick
        found = self.document.part_mesh(pick.part_id) if isinstance(pick, Pick) else None
        if not isinstance(pick, Pick) or found is None:
            self.viewport.show_hover(None)
            return
        key, mesh, world = found
        faces_of_mesh = self._faces_of_mesh(key, mesh)
        edges = transform_points(faces_of_mesh.edges(pick.face_id), world)
        if self.origin_mode != "face":
            self.viewport.show_hover(edges)
            return
        faces = self.document.faces_world(pick.part_id)
        points = face_snap_points(faces, faces_of_mesh, world, pick.face_id)
        index = self.viewport.nearest_on_screen(
            [p.point for p in points], hover.x, hover.y, SNAP_PICK_PX
        )
        if index is not None:
            target: SnapTarget | None = points[index].target
            self._hover_snap = (pick.part_id, pick.face_id, points[index].target)
        else:
            target = snap_target(faces, pick.face_id, pick.point)
        self.viewport.show_hover(
            edges, [p.point for p in points], target.origin if target is not None else None
        )

    def mate_pick(self, pick: Pick | OriginPick) -> MatePick | None:
        """The snapped feature for a pick on a part in a link, or a joint origin's frame (its
        z axis as the feature axis and normal), or ``None`` (logged)."""
        if isinstance(pick, OriginPick):
            return pick_origin(self.document, pick.origin_id, link=pick.link)
        chosen = pick_face(self.document, pick.part_id, pick.face_id, pick.point)
        if isinstance(chosen, str):
            self.log(f"Add joint: {chosen}")
            return None
        return chosen

    def _tree_clicked(self, index: QModelIndex) -> None:
        """While making a joint, a link or joint origin clicked in the tree is a side (a link
        stands for its link origin; issue 16), as if clicked in the view."""
        if not self.joint_mode:
            return
        item = _row_uuid(index.data(ID_ROLE))
        side = tree_side(self.document, item) if item is not None else None
        if not isinstance(side, MatePick):
            self.log(f"Add joint: {side or NOT_A_TREE_SIDE}")
            return
        if side.is_link_origin:
            self._joint_click(OriginPick(side.link, link=True))
        elif side.origin is not None:
            self._joint_click(OriginPick(side.origin))

    def _joint_click(self, pick: Pick | OriginPick) -> None:
        chosen = self.mate_pick(pick)
        if chosen is None:
            return
        if isinstance(pick, Pick):
            info = self.document.face_info(pick.part_id, pick.face_id)
            if info is not None:
                self.viewport.show_face(pick.part_id, pick.face_id, info)
        side = "parent" if self._mate_parent is None else "child"
        action(f"joint {side} side: {self._describe_mate(chosen)}")
        picked = self.viewport.picked_origins
        if self._mate_parent is None:
            self._mate_parent = chosen
            if isinstance(pick, OriginPick):
                self.viewport.set_picked_origins({pick.origin_id})
            name = self.document.display_name(chosen.link)
            self.statusBar().showMessage(
                f"Add joint: parent {name} ({chosen.target.feature}); now pick a joint origin, "
                "link origin or a face on the child link (Esc cancels)"
            )
            return
        parent = self._mate_parent
        problem = mate_problem(self.document, parent, chosen)
        if problem:
            self.log(f"Add joint: {problem}")
            return
        if isinstance(pick, OriginPick):
            self.viewport.set_picked_origins(picked | {pick.origin_id})
        self._set_joint_mode(False)
        try:
            self.add_joint_by_mate(parent, chosen)
        finally:
            self.viewport.set_picked_origins(())

    def _describe_pick(self, pick: Pick | OriginPick | None) -> str:
        doc = self.document
        if pick is None:
            return "nothing"
        if isinstance(pick, OriginPick):
            if pick.link:
                world = doc.world().get(pick.origin_id)
                what = f"link origin of {doc.display_name(pick.origin_id)}"
            else:
                world = doc.joint_origin_world(pick.origin_id)
                what = f"joint origin {doc.display_name(pick.origin_id)}"
            if world is None:
                return what
            return f"{what}; world {format_pose(pose_from_matrix(world))}"
        info = doc.face_info(pick.part_id, pick.face_id)
        kind = info.kind.value if info is not None else "?"
        point = ", ".join(f"{v * 1000:.3f}" for v in pick.point)
        return f"part {doc.display_name(pick.part_id)} face {pick.face_id} ({kind}) at (mm) {point}"

    def _describe_mate(self, side: MatePick) -> str:
        target = side.target
        point = ", ".join(f"{v * 1000:.3f}" for v in target.origin)
        axis = ", ".join(f"{v:.4f}" for v in target.axis)
        text = (
            f"{target.feature} on link {self.document.display_name(side.link)}; world point "
            f"(mm) {point}, axis {axis}"
        )
        if side.frame is not None:
            text += f"; frame in link {format_pose(pose_from_matrix(side.frame))}"
        return text

    # -- joint origins (task 10) ----------------------------------------------------------

    def start_joint_origin(self, mode: str = "face") -> None:
        """Place a joint origin: ``"face"`` (one click on a face; snaps like Ctrl+J) or
        ``"between"`` (two parallel flat faces; the origin is midway between them)."""
        action(f"start add joint origin ({mode})")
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
        self._update_hover()

    def _origin_click(self, pick: Pick) -> None:
        doc = self.document
        part = doc.part(pick.part_id)
        if part is None or part.link is None or doc.link(part.link) is None:
            self.log(f"Add joint origin: {NOT_IN_LINK}")
            return
        info = doc.face_info(pick.part_id, pick.face_id)
        if info is not None:
            self.viewport.show_face(pick.part_id, pick.face_id, info)
        if self.origin_mode == "face":
            hovered = self._hover_snap
            target = None
            if hovered is not None and hovered[:2] == (pick.part_id, pick.face_id):
                target = hovered[2]  # the snap point highlighted under the cursor
            planned = face_origin(doc, pick.part_id, pick.face_id, pick.point, target)
            if isinstance(planned, str):
                self.log(f"Add joint origin: {planned}")
                return
            self._create_joint_origin(planned)
            return
        if not is_flat_face(doc, pick.part_id, pick.face_id):
            self.log("Add joint origin between faces: pick flat faces")
            return
        if self._origin_first is None:
            self._origin_first = pick
            self.statusBar().showMessage(
                "Add joint origin between faces: now click the parallel face opposite (Esc cancels)"
            )
            return
        first = self._origin_first
        planned = between_faces_origin(
            doc, (first.part_id, first.face_id, first.point), (pick.part_id, pick.face_id)
        )
        if isinstance(planned, str):
            self.log(f"Add joint origin between faces: {planned}")
            return
        if planned is not None:
            self._create_joint_origin(planned)

    def _create_joint_origin(self, planned: PlannedOrigin) -> None:
        try:
            origin = add_joint_origin(self.document, planned)
        except edits.EditError as exc:
            self.log(f"Add joint origin: {exc}")
            return
        self._set_origin_mode(None)
        self._set_picked_face(None)
        self.selection.set({origin.id})
        self.statusBar().showMessage(f"Added joint origin {origin.name}", 5000)

    def _sync_joint_origins(self) -> None:
        """Origins to draw: not hidden themselves, and not on a hidden link."""
        hidden = self.view_state.hidden
        on_hidden_link = {
            o.id
            for link in self.document.model.links
            if link.id in hidden
            for o in link.joint_origins
        }
        frames = {
            k: v
            for k, v in self.document.joint_origin_frames().items()
            if k not in hidden and k not in on_hidden_link
        }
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
        problem = mate_problem(doc, parent, child)
        if problem:
            self.log(f"Add joint: {problem}")
            return None
        if spec is None:
            rule = mate_rule(parent, child)
            dialog = JointDialog(
                (parent.link, doc.display_name(parent.link)),
                (child.link, doc.display_name(child.link)),
                parent.target.feature,
                child.target.feature,
                rule,
                f"{doc.display_name(child.link)}_joint",
                self,
                self.settings.joints,
            )

            def preview() -> None:
                trial = doc.model.model_copy(deep=True)
                try:
                    mate_edit(doc, parent, child, dialog.spec())(trial)
                except (edits.EditError, ValueError):
                    return
                self.viewport.sync(doc.part_displays(trial))

            dialog.preview_changed.connect(preview)
            preview()
            accepted = dialog.exec() == JointDialog.DialogCode.Accepted
            self.viewport.sync(doc.part_displays())
            self.viewport.clear_face()
            if not accepted:
                action("joint dialog cancelled")
                return None
            spec = dialog.spec()
        custom = f" {spec.custom_axis}" if spec.axis_choice == "custom" else ""
        action(
            f"joint dialog OK: {spec.name} {spec.type.value}; flip {spec.flip}, rotate "
            f"{math.degrees(spec.angle):.3f} deg, offset {spec.offset * 1000:.3f} mm, axis "
            f"{spec.axis_choice}{custom}, reverse {spec.reverse}"
        )
        try:
            joint_id = doc.execute(f"Add joint {spec.name}", mate_edit(doc, parent, child, spec))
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
                "show_mass_properties": self.mass_action.isChecked(),
                "show_collision_shapes": self.collision_action.isChecked(),
                "show_joint_lengths": self.lengths_action.isChecked(),
                "joint_sliders": dict(self.document.joint_positions),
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
        for dock in self.docks.values():  # a layout saved while a panel floated
            dock.setFloating(False)
        self.view_state.set_hidden(workspace.hidden)
        self.link_origins_action.setChecked(workspace.show_link_origins)
        self.joint_origins_action.setChecked(workspace.show_joint_origins)
        self.mass_action.setChecked(workspace.show_mass_properties)
        self.collision_action.setChecked(workspace.show_collision_shapes)
        self.lengths_action.setChecked(workspace.show_joint_lengths)
        self.document.set_joint_positions(dict(workspace.joint_sliders))
        if workspace.camera is not None and not self.viewport.set_camera_state(workspace.camera):
            self.log("Saved camera was not usable; using the default view")

    def reset_workspace(self) -> None:
        """Back to the default view settings (a new project): keeps the window layout."""
        self.apply_workspace(Workspace())

    def load_workspace(self) -> None:
        store = self.document.store
        if store is None:
            return
        workspace, warnings = load_workspace(store.side_dir)
        for warning in warnings:
            self.log(warning)
        self.apply_workspace(workspace)

    def save_workspace(self) -> bool:
        """Write ``workspace.json`` (in the store's ``side_dir``) if a project is open
        read-write. Returns whether it wrote."""
        store = self.document.store
        if store is None or not store.side_dir.is_dir() or self.document.read_only:
            return False
        self.workspace = self.capture_workspace()
        try:
            save_workspace(store.side_dir, self.workspace)
        except OSError as exc:
            self.log(f"Could not save workspace.json: {exc}")
            return False
        return True

    def quit_quietly(self, reason: str) -> None:
        """Close at once, without dialogs (Ctrl+C or SIGTERM in the terminal, M2 task 24):
        unsaved edits are kept in the recovery file, the lock is released and the workers
        are stopped. Says what happened on stderr, where the signal came from."""
        action(f"quit: {reason}")
        note = self.files.close_quietly()
        self._quitting = True
        print(f"RigidForge: {reason}, closing" + (f"; {note}" if note else ""), file=sys.stderr)
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def closeEvent(self, event: QCloseEvent) -> None:
        if not getattr(self, "_quitting", False) and not self.files.close():
            # asks to save; saves workspace.json, releases the lock
            event.ignore()
            return
        self.worker.shutdown()
        self.viewport.close_viewport()
        super().closeEvent(event)
