"""Main window: central viewport area, dock layout, and ``workspace.json`` load/save (M2 task 1).

The docks hold placeholders until their tasks fill them in: the project tree (task 4),
properties (task 8), physics and validation (task 9), and the log. The central widget
becomes the viewport in task 3.
"""

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (
    QDockWidget,
    QFrame,
    QLabel,
    QMainWindow,
    QPlainTextEdit,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from rigidforge.ui.workspace import (
    Workspace,
    decode_blob,
    encode_blob,
    load_workspace,
    save_workspace,
)

LAYOUT_VERSION = 1
"""Passed to ``saveState``/``restoreState``. Bump it when the dock set changes, so an old
saved layout is ignored instead of being half applied."""

APP_NAME = "RigidForge"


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
        "No project open.\nImported parts, links and joints will be listed here.",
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

        self.resize(1400, 900)
        self.setDockOptions(
            QMainWindow.DockOption.AnimatedDocks
            | QMainWindow.DockOption.AllowTabbedDocks
            | QMainWindow.DockOption.GroupedDragging
        )
        self.setTabPosition(Qt.DockWidgetArea.AllDockWidgetAreas, QTabWidget.TabPosition.North)
        self.setCentralWidget(self._viewport_placeholder())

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
        self.statusBar().showMessage("Ready")
        self._update_title()
        if project_dir is not None:
            self.load_workspace()

    # -- construction --------------------------------------------------------------------

    @staticmethod
    def _viewport_placeholder() -> QFrame:
        """Stands in for the 3D view until task 3, with the same background."""
        frame = QFrame()
        frame.setObjectName("viewport_placeholder")
        layout = QVBoxLayout(frame)
        label = QLabel("Import a STEP or mesh file to start.")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(label)
        return frame

    def _add_dock(self, spec: DockSpec) -> None:
        dock = QDockWidget(spec.title, self)
        dock.setObjectName(dock_object_name(spec.key))
        if spec.key == "log":
            dock.setWidget(self.log_view)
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
        quit_action = QAction("&Quit", self)
        quit_action.setObjectName("action_quit")
        quit_action.setShortcut(QKeySequence.StandardKey.Quit)
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

        view_menu = bar.addMenu("&View")
        for spec in DOCKS:
            view_menu.addAction(self.docks[spec.key].toggleViewAction())
        view_menu.addSeparator()
        reset = QAction("&Reset Layout", self)
        reset.setObjectName("action_reset_layout")
        reset.triggered.connect(self.reset_layout)
        view_menu.addAction(reset)

    def _update_title(self) -> None:
        if self.project_dir is None:
            self.setWindowTitle(APP_NAME)
        else:
            self.setWindowTitle(f"{self.project_dir.name} - {APP_NAME}")

    # -- messages ------------------------------------------------------------------------

    def log(self, message: str) -> None:
        """Append a line to the log dock and show it briefly in the status bar."""
        self.log_view.appendPlainText(message)
        self.statusBar().showMessage(message, 5000)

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
        super().closeEvent(event)
