"""Edit > Settings: the user's application settings, kept between sessions.

``Settings`` holds them, ``load_settings`` and ``save_settings`` read and write them through
``QSettings`` (an INI file in the user's config directory,
``~/.config/RigidForge/rigidforge.ini`` on Linux), and ``SettingsDialog`` edits them. They
belong to the user, not to a project: nothing here goes to ``project.json`` or
``workspace.json``.

Unknown or bad stored values fall back to the defaults, so a hand-edited or older file
never stops the GUI from starting. The window's ``choose_settings`` shows the dialog; tests
replace it.
"""

import os
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, cast

from PySide6.QtCore import QSettings
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from rigidforge.ui.export_dialog import MESH_DETAIL_LABELS, MESH_FORMATS
from rigidforge.ui.joint_dialog import JointDefaults
from rigidforge.ui.property_panel import DEFAULT_DENSITY
from rigidforge.ui.worker import default_worker_count
from rigidforge.viewport.theme import (
    PROJECTIONS,
    ROTATE_STYLES,
    SELECTION_STYLES,
    Rgb,
    ViewOptions,
)

ORGANISATION = "RigidForge"
APPLICATION = "rigidforge"
AUTOSAVE_SECONDS = 30
"""The default recovery autosave interval."""
MAX_AUTOSAVE_SECONDS = 600

MAX_WORKERS = max(os.cpu_count() or 1, 1)
RECENT_COUNT = 10
MAX_RECENT = 30
RECENT_KEY = "recent/projects"
PROJECTION_LABELS = {
    "ortho_faces": "Perspective, orthographic on cube faces",
    "perspective": "Perspective",
    "orthographic": "Orthographic",
}
ROTATE_STYLE_LABELS = {
    "trackball": "Trackball (tumble freely)",
    "turntable": "Turntable (keep the vertical upright)",
}
SELECTION_STYLE_LABELS = {
    "tint_outline": "Tint and outline",
    "outline": "Outline only",
    "solid": "Solid colour",
}


@dataclass(frozen=True)
class Settings:
    view: ViewOptions = field(default_factory=ViewOptions)
    autosave_seconds: int = AUTOSAVE_SECONDS
    """How often unsaved edits go to the recovery file (0: never)."""
    export_mesh_detail: str = "medium"
    """The Export dialog's mesh detail for a project that has not exported yet."""
    export_urdf_visual_format: str = "dae_link"
    """The Export dialog's URDF visual meshes for a project that has not exported yet."""
    joints: JointDefaults = field(default_factory=JointDefaults)
    """Limits for a new joint, or one whose type changes."""
    density: float = DEFAULT_DENSITY
    """kg/m³ for a part switched to Density."""
    workers: int = 0
    """Background worker processes (0: automatic, ``default_worker_count``)."""
    recent_count: int = RECENT_COUNT
    """How many projects File > Open Recent keeps (M2 task 23)."""


def settings_store() -> QSettings:
    return QSettings(
        QSettings.Format.IniFormat, QSettings.Scope.UserScope, ORGANISATION, APPLICATION
    )


def _bool(value: object, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.lower() in ("true", "false"):
        return value.lower() == "true"
    return default


def _float(value: object, default: float, low: float, high: float) -> float:
    try:
        number = float(cast(Any, value))
    except (TypeError, ValueError):
        return default
    return number if low <= number <= high else default


def _colour(value: object, default: Rgb) -> Rgb:
    colour = QColor(str(value)) if isinstance(value, str) else QColor()
    if not colour.isValid():
        return default
    return (colour.redF(), colour.greenF(), colour.blueF())


def colour_name(colour: Rgb) -> str:
    """``#rrggbb`` for an sRGB 0..1 colour."""
    return QColor.fromRgbF(*colour).name()


def _choice(value: object, choices: object, default: str) -> str:
    return value if isinstance(value, str) and value in cast(Any, choices) else default


def load_settings(store: QSettings | None = None) -> Settings:
    store = settings_store() if store is None else store
    d = Settings()
    v = d.view
    view = ViewOptions(
        show_edges=_bool(store.value("view/show_edges"), v.show_edges),
        edge_width=_float(store.value("view/edge_width"), v.edge_width, 0.5, 5.0),
        headlight=_bool(store.value("view/headlight"), v.headlight),
        headlight_intensity=_float(
            store.value("view/headlight_intensity"), v.headlight_intensity, 0.0, 1.0
        ),
        selection_style=cast(
            Any, _choice(store.value("view/selection_style"), SELECTION_STYLES, "tint_outline")
        ),
        selection_colour=_colour(store.value("view/selection_colour"), v.selection_colour),
        tint=_float(store.value("view/tint"), v.tint, 0.0, 1.0),
        projection=cast(Any, _projection(store, v.projection)),
        rotate_style=cast(
            Any, _choice(store.value("view/rotate_style"), ROTATE_STYLES, v.rotate_style)
        ),
    )
    j = d.joints
    revolute = _range(store, "joints/revolute", j.revolute_deg, 360.0)
    prismatic = _range(store, "joints/prismatic", j.prismatic_mm, 10_000.0)
    joints = JointDefaults(
        revolute_deg=revolute,
        prismatic_mm=prismatic,
        effort=_float(store.value("joints/effort"), j.effort, 0.0, 1e6),
        velocity=_float(store.value("joints/velocity"), j.velocity, 0.0, 1e6),
    )
    autosave = _float(store.value("autosave_seconds"), d.autosave_seconds, 0, MAX_AUTOSAVE_SECONDS)
    return Settings(
        view=view,
        autosave_seconds=int(autosave),
        export_mesh_detail=_choice(
            store.value("export/mesh_detail"), MESH_DETAIL_LABELS, d.export_mesh_detail
        ),
        export_urdf_visual_format=_choice(
            store.value("export/urdf_visual_format"), MESH_FORMATS, d.export_urdf_visual_format
        ),
        joints=joints,
        density=_float(store.value("density"), d.density, 1.0, 30_000.0),
        workers=int(_float(store.value("workers"), d.workers, 0, MAX_WORKERS)),
        recent_count=int(_float(store.value("recent_count"), d.recent_count, 1, MAX_RECENT)),
    )


def _projection(store: QSettings, default: str) -> str:
    """The stored projection; settings from before 2026-11-26 had only an orthographic
    tick (``view/parallel_projection``), which still means orthographic."""
    stored = store.value("view/projection")
    if isinstance(stored, str) and stored in PROJECTIONS:
        return stored
    if _bool(store.value("view/parallel_projection"), False):
        return "orthographic"
    return default


def _range(
    store: QSettings, key: str, default: tuple[float, float], limit: float
) -> tuple[float, float]:
    lower = _float(store.value(f"{key}_lower"), default[0], -limit, limit)
    upper = _float(store.value(f"{key}_upper"), default[1], -limit, limit)
    return (lower, upper) if lower <= upper else default


def save_settings(settings: Settings, store: QSettings | None = None) -> None:
    store = settings_store() if store is None else store
    for f in fields(ViewOptions):
        value = getattr(settings.view, f.name)
        store.setValue(
            f"view/{f.name}", colour_name(value) if f.name == "selection_colour" else value
        )
    store.setValue("autosave_seconds", settings.autosave_seconds)
    store.setValue("export/mesh_detail", settings.export_mesh_detail)
    store.setValue("export/urdf_visual_format", settings.export_urdf_visual_format)
    joints = settings.joints
    for name, (lower, upper) in (
        ("revolute", joints.revolute_deg),
        ("prismatic", joints.prismatic_mm),
    ):
        store.setValue(f"joints/{name}_lower", lower)
        store.setValue(f"joints/{name}_upper", upper)
    store.setValue("joints/effort", joints.effort)
    store.setValue("joints/velocity", joints.velocity)
    store.setValue("density", settings.density)
    store.setValue("workers", settings.workers)
    store.setValue("recent_count", settings.recent_count)
    store.sync()


# -- recent projects (File > Open Recent, M2 task 23) ----------------------------------------


def recent_projects(store: QSettings | None = None) -> list[Path]:
    """Projects most recently opened or saved, newest first (they may no longer exist)."""
    store = settings_store() if store is None else store
    value = store.value(RECENT_KEY)
    items = [value] if isinstance(value, str) else value if isinstance(value, list) else []
    return [Path(str(item)) for item in cast(list[Any], items) if str(item)]


def add_recent(path: Path, limit: int, store: QSettings | None = None) -> list[Path]:
    """Put ``path`` first in the list, dropping an older entry for it and anything past
    ``limit``. Returns the new list."""
    store = settings_store() if store is None else store
    path = path.resolve()
    paths = [path, *(p for p in recent_projects(store) if p != path)][: max(limit, 1)]
    store.setValue(RECENT_KEY, [str(p) for p in paths])
    store.sync()
    return paths


def remove_recent(path: Path, store: QSettings | None = None) -> None:
    store = settings_store() if store is None else store
    store.setValue(RECENT_KEY, [str(p) for p in recent_projects(store) if p != path])
    store.sync()


def clear_recent(store: QSettings | None = None) -> None:
    store = settings_store() if store is None else store
    store.remove(RECENT_KEY)
    store.sync()


class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setObjectName("settings_dialog")
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)

        viewport = QWidget()
        form = QFormLayout(viewport)
        self.show_edges = QCheckBox("Draw the face edges of every part")
        self.show_edges.setObjectName("settings_show_edges")
        form.addRow("Edges", self.show_edges)
        self.edge_width = QDoubleSpinBox()
        self.edge_width.setObjectName("settings_edge_width")
        self.edge_width.setRange(0.5, 5.0)
        self.edge_width.setSingleStep(0.5)
        self.edge_width.setSuffix(" px")
        form.addRow("Edge width", self.edge_width)
        self.headlight = QCheckBox("A light at the camera (helps dark parts)")
        self.headlight.setObjectName("settings_headlight")
        form.addRow("Headlight", self.headlight)
        self.intensity = QSpinBox()
        self.intensity.setObjectName("settings_headlight_intensity")
        self.intensity.setRange(0, 100)
        self.intensity.setSuffix(" %")
        form.addRow("Headlight strength", self.intensity)
        self.selection_style = QComboBox()
        self.selection_style.setObjectName("settings_selection_style")
        for key, label in SELECTION_STYLE_LABELS.items():
            self.selection_style.addItem(label, key)
        form.addRow("Show selection as", self.selection_style)
        self.colour_button = QPushButton()
        self.colour_button.setObjectName("settings_selection_colour")
        self.colour_button.clicked.connect(self._choose_colour)
        form.addRow("Selection colour", self.colour_button)
        self.tint = QSpinBox()
        self.tint.setObjectName("settings_tint")
        self.tint.setRange(0, 100)
        self.tint.setSuffix(" %")
        self.tint.setToolTip("How far a selected part's colour moves toward the selection colour")
        form.addRow("Tint strength", self.tint)
        self.projection = QComboBox()
        self.projection.setObjectName("settings_projection")
        for key, label in PROJECTION_LABELS.items():
            self.projection.addItem(label, key)
        self.projection.setToolTip(
            "Orthographic keeps parallel lines parallel, so a hole seen end-on is a plain "
            "circle; with orthographic faces, clicking a view cube face switches to it until "
            "you orbit (as Fusion 360's Perspective with Ortho Faces)"
        )
        form.addRow("Camera", self.projection)
        self.rotate = QComboBox()
        self.rotate.setObjectName("settings_rotate_style")
        for key, label in ROTATE_STYLE_LABELS.items():
            self.rotate.addItem(label, key)
        form.addRow("Rotate with the mouse", self.rotate)
        self.tabs.addTab(viewport, "Viewport")

        modelling = QWidget()
        form = QFormLayout(modelling)
        self.revolute = (self._number(-360.0, 360.0, " °"), self._number(-360.0, 360.0, " °"))
        self.prismatic = (
            self._number(-10_000.0, 10_000.0, " mm"),
            self._number(-10_000.0, 10_000.0, " mm"),
        )
        for label, (lower, upper) in (
            ("Revolute limits", self.revolute),
            ("Prismatic limits", self.prismatic),
        ):
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            line.addWidget(lower)
            line.addWidget(QLabel("to"))
            line.addWidget(upper)
            form.addRow(label, row)
        self.effort = self._number(0.0, 1e6, " N·m or N")
        form.addRow("Effort limit", self.effort)
        self.velocity = self._number(0.0, 1e6, " rad/s or m/s")
        form.addRow("Velocity limit", self.velocity)
        self.density = self._number(1.0, 30_000.0, " kg/m³")
        self.density.setDecimals(1)
        self.density.setObjectName("settings_density")
        form.addRow("Default density", self.density)
        note = QLabel(
            "New joints start with these limits, and so does a joint whose type changes "
            "(it keeps its own effort and velocity limits). A part switched to Density "
            "starts with the default density."
        )
        note.setWordWrap(True)
        form.addRow(note)
        self.tabs.addTab(modelling, "Modelling")

        projects = QWidget()
        form = QFormLayout(projects)
        self.autosave = QSpinBox()
        self.autosave.setObjectName("settings_autosave")
        self.autosave.setRange(0, MAX_AUTOSAVE_SECONDS)
        self.autosave.setSuffix(" s")
        self.autosave.setSpecialValueText("Never")
        self.autosave.setToolTip(
            "How often unsaved edits are written to the recovery file (not the project)"
        )
        form.addRow("Recovery autosave", self.autosave)
        self.detail = QComboBox()
        self.detail.setObjectName("settings_export_mesh_detail")
        for key, label in MESH_DETAIL_LABELS.items():
            self.detail.addItem(label, key)
        form.addRow("Export mesh detail", self.detail)
        self.urdf_mesh = QComboBox()
        self.urdf_mesh.setObjectName("settings_export_urdf_meshes")
        for key, label in MESH_FORMATS.items():
            self.urdf_mesh.addItem(label, key)
        form.addRow("URDF visual meshes", self.urdf_mesh)
        note = QLabel("The export defaults apply to projects that have not been exported yet.")
        note.setWordWrap(True)
        form.addRow(note)
        self.workers = QSpinBox()
        self.workers.setObjectName("settings_workers")
        self.workers.setRange(0, MAX_WORKERS)
        self.workers.setSpecialValueText(f"Automatic ({default_worker_count()})")
        self.workers.setToolTip(
            "Processes that load STEP files and export in the background: more load big "
            "assemblies faster, fewer leave the computer more responsive"
        )
        form.addRow("Background workers", self.workers)
        self.recent = QSpinBox()
        self.recent.setObjectName("settings_recent_count")
        self.recent.setRange(1, MAX_RECENT)
        self.recent.setToolTip("How many projects File > Open Recent lists")
        form.addRow("Recent projects", self.recent)
        self.tabs.addTab(projects, "Projects and export")

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel
            | QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.RestoreDefaults
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        restore = self.buttons.button(QDialogButtonBox.StandardButton.RestoreDefaults)
        restore.clicked.connect(lambda: self.set_settings(Settings()))
        layout.addWidget(self.buttons)

        self.headlight.toggled.connect(self._update_enabled)
        self.selection_style.currentIndexChanged.connect(self._update_enabled)
        self._colour: Rgb = settings.view.selection_colour
        self.set_settings(settings)

    def set_settings(self, settings: Settings) -> None:
        view = settings.view
        self.show_edges.setChecked(view.show_edges)
        self.edge_width.setValue(view.edge_width)
        self.headlight.setChecked(view.headlight)
        self.intensity.setValue(round(view.headlight_intensity * 100))
        self.selection_style.setCurrentIndex(
            max(0, self.selection_style.findData(view.selection_style))
        )
        self._set_colour(view.selection_colour)
        self.tint.setValue(round(view.tint * 100))
        self.projection.setCurrentIndex(max(0, self.projection.findData(view.projection)))
        self.rotate.setCurrentIndex(max(0, self.rotate.findData(view.rotate_style)))
        joints = settings.joints
        for spins, values in (
            (self.revolute, joints.revolute_deg),
            (self.prismatic, joints.prismatic_mm),
        ):
            spins[0].setValue(values[0])
            spins[1].setValue(values[1])
        self.effort.setValue(joints.effort)
        self.velocity.setValue(joints.velocity)
        self.density.setValue(settings.density)
        self.workers.setValue(settings.workers)
        self.recent.setValue(settings.recent_count)
        self.autosave.setValue(settings.autosave_seconds)
        self.detail.setCurrentIndex(max(0, self.detail.findData(settings.export_mesh_detail)))
        self.urdf_mesh.setCurrentIndex(
            max(0, self.urdf_mesh.findData(settings.export_urdf_visual_format))
        )
        self._update_enabled()

    def settings(self) -> Settings:
        view = ViewOptions(
            show_edges=self.show_edges.isChecked(),
            edge_width=self.edge_width.value(),
            headlight=self.headlight.isChecked(),
            headlight_intensity=self.intensity.value() / 100,
            selection_style=self.selection_style.currentData(),
            selection_colour=self._colour,
            tint=self.tint.value() / 100,
            projection=self.projection.currentData(),
            rotate_style=self.rotate.currentData(),
        )
        joints = JointDefaults(
            revolute_deg=_ordered(self.revolute[0].value(), self.revolute[1].value()),
            prismatic_mm=_ordered(self.prismatic[0].value(), self.prismatic[1].value()),
            effort=self.effort.value(),
            velocity=self.velocity.value(),
        )
        return Settings(
            view=view,
            autosave_seconds=self.autosave.value(),
            export_mesh_detail=self.detail.currentData(),
            export_urdf_visual_format=self.urdf_mesh.currentData(),
            joints=joints,
            density=self.density.value(),
            workers=self.workers.value(),
            recent_count=self.recent.value(),
        )

    @staticmethod
    def _number(low: float, high: float, suffix: str) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(low, high)
        spin.setDecimals(3)
        spin.setSuffix(suffix)
        return spin

    def _set_colour(self, colour: Rgb) -> None:
        self._colour = colour
        name = colour_name(colour)
        self.colour_button.setText(name)
        self.colour_button.setStyleSheet(
            f"QPushButton {{ background-color: {name}; color: "
            f"{'black' if QColor(name).lightnessF() > 0.5 else 'white'}; }}"
        )

    def _choose_colour(self) -> None:
        chosen = QColorDialog.getColor(QColor.fromRgbF(*self._colour), self, "Selection Colour")
        if chosen.isValid():
            self._set_colour((chosen.redF(), chosen.greenF(), chosen.blueF()))

    def _update_enabled(self) -> None:
        self.intensity.setEnabled(self.headlight.isChecked())
        self.tint.setEnabled(self.selection_style.currentData() == "tint_outline")


def _ordered(a: float, b: float) -> tuple[float, float]:
    return (a, b) if a <= b else (b, a)
