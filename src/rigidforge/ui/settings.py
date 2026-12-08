"""Edit > Settings for the Qt GUI: the settings kept in ``QSettings``, and their dialog.

The settings themselves (``Settings``, their defaults and how stored values are read) are
in ``rigidforge.app.settings``. Here they are read and written through ``QSettings``, an
INI file in the user's config directory (``~/.config/RigidForge/rigidforge.ini`` on
Linux), and ``SettingsDialog`` edits them. The window's ``choose_settings`` shows the
dialog; tests replace it.
"""

from pathlib import Path

from PySide6.QtCore import QSettings
from PySide6.QtGui import QColor, QFont, QFontDatabase
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFontComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from rigidforge.app import settings as app_settings
from rigidforge.app.joints import JointDefaults
from rigidforge.app.settings import (
    APPLICATION,
    FONT_LABELS,
    FONT_SIZE_RANGE,
    JOINT_GLYPH_LABELS,
    LOOK_LABELS,
    MAX_AUTOSAVE_SECONDS,
    MAX_RECENT,
    MAX_WORKERS,
    MESH_DETAIL_LABELS,
    MESH_FORMATS,
    ORGANISATION,
    PROJECTION_LABELS,
    ROTATE_STYLE_LABELS,
    SELECTION_STYLE_LABELS,
    SPLASH_RANGE,
    Settings,
    SettingsStore,
    colour_name,
)
from rigidforge.app.theme import Rgb, ViewOptions
from rigidforge.app.workers import default_worker_count

__all__ = [
    "Settings",
    "SettingsDialog",
    "add_recent",
    "clear_recent",
    "load_settings",
    "recent_projects",
    "remove_recent",
    "save_settings",
    "settings_store",
]


def settings_store() -> QSettings:
    return QSettings(
        QSettings.Format.IniFormat, QSettings.Scope.UserScope, ORGANISATION, APPLICATION
    )


def load_settings(store: SettingsStore | None = None) -> Settings:
    return app_settings.load_settings(settings_store() if store is None else store)


def save_settings(settings: Settings, store: SettingsStore | None = None) -> None:
    app_settings.save_settings(settings, settings_store() if store is None else store)


def recent_projects(store: SettingsStore | None = None) -> list[Path]:
    """Projects most recently opened or saved, newest first (they may no longer exist)."""
    return app_settings.recent_projects(settings_store() if store is None else store)


def add_recent(path: Path, limit: int, store: SettingsStore | None = None) -> list[Path]:
    """Put ``path`` first in File > Open Recent. Returns the new list."""
    return app_settings.add_recent(path, limit, settings_store() if store is None else store)


def remove_recent(path: Path, store: SettingsStore | None = None) -> None:
    app_settings.remove_recent(path, settings_store() if store is None else store)


def clear_recent(store: SettingsStore | None = None) -> None:
    app_settings.clear_recent(settings_store() if store is None else store)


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
        self.joint_glyph = QComboBox()
        self.joint_glyph.setObjectName("settings_joint_glyph")
        for key, label in JOINT_GLYPH_LABELS.items():
            self.joint_glyph.addItem(label, key)
        self.joint_glyph.setToolTip(
            "Fixed joints have no motion axis, so with the axis only they show only when selected"
        )
        form.addRow("Joints", self.joint_glyph)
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
        self.copy_matching_mass = QCheckBox("Copy mass settings to matching parts")
        self.copy_matching_mass.setObjectName("settings_copy_matching_mass")
        self.copy_matching_mass.setToolTip(
            "When parts are put in a link, each part with no mass setting takes the one of "
            "parts with the same name and geometry (a servo repeated in every leg)"
        )
        form.addRow("", self.copy_matching_mass)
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

        appearance = QWidget()
        form = QFormLayout(appearance)
        self.look = QComboBox()
        self.look.setObjectName("settings_look")
        for key, label in LOOK_LABELS.items():
            self.look.addItem(label, key)
        self.look.setToolTip(
            "Both follow the desktop's light or dark mode, accent colour, font and icons"
        )
        form.addRow("Look", self.look)
        desktop = QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont)
        self.font_choice = QComboBox()
        self.font_choice.setObjectName("settings_font")
        for key, label in FONT_LABELS.items():
            if key == "desktop":
                label = f"{label} ({desktop.family()} {desktop.pointSizeF():g} pt)"
            self.font_choice.addItem(label, key)
        self.font_choice.setToolTip("The font of menus, panels and dialogs")
        form.addRow("Interface font", self.font_choice)
        self.font_family = QFontComboBox()
        self.font_family.setObjectName("settings_font_family")
        self.font_size = QDoubleSpinBox()
        self.font_size.setObjectName("settings_font_size")
        self.font_size.setRange(*FONT_SIZE_RANGE)
        self.font_size.setDecimals(1)
        self.font_size.setSingleStep(0.5)
        self.font_size.setSuffix(" pt")
        font_row = QHBoxLayout()
        font_row.addWidget(self.font_family, 1)
        font_row.addWidget(self.font_size)
        form.addRow("Custom font", font_row)
        self.splash = QCheckBox("Show the splash screen at start")
        self.splash.setObjectName("settings_splash")
        form.addRow("", self.splash)
        self.splash_seconds = QDoubleSpinBox()
        self.splash_seconds.setObjectName("settings_splash_seconds")
        self.splash_seconds.setRange(*SPLASH_RANGE)
        self.splash_seconds.setDecimals(1)
        self.splash_seconds.setSingleStep(0.5)
        self.splash_seconds.setSuffix(" s")
        self.splash_seconds.setToolTip(
            "The least time the splash stays up; the window appears when it closes "
            "(a click on the splash closes it sooner)"
        )
        form.addRow("Splash screen time", self.splash_seconds)
        self.tabs.addTab(appearance, "Appearance")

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
        self.font_choice.currentIndexChanged.connect(self._update_enabled)
        self.splash.toggled.connect(self._update_enabled)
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
        self.joint_glyph.setCurrentIndex(max(0, self.joint_glyph.findData(view.joint_glyph)))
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
        self.copy_matching_mass.setChecked(settings.copy_matching_mass)
        self.workers.setValue(settings.workers)
        self.recent.setValue(settings.recent_count)
        self.look.setCurrentIndex(max(0, self.look.findData(settings.look)))
        self.font_choice.setCurrentIndex(max(0, self.font_choice.findData(settings.font)))
        self._family, self._size = settings.font_family, settings.font_size
        self.splash.setChecked(settings.splash)
        self.splash_seconds.setValue(settings.splash_seconds)
        self.font_family.setCurrentFont(QFont(settings.font_family))
        self.font_size.setValue(settings.font_size)
        self.autosave.setValue(settings.autosave_seconds)
        self.detail.setCurrentIndex(max(0, self.detail.findData(settings.export_mesh_detail)))
        self.urdf_mesh.setCurrentIndex(
            max(0, self.urdf_mesh.findData(settings.export_urdf_visual_format))
        )
        self._update_enabled()

    def settings(self) -> Settings:
        custom = self.font_choice.currentData() == "custom"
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
            joint_glyph=self.joint_glyph.currentData(),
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
            copy_matching_mass=self.copy_matching_mass.isChecked(),
            workers=self.workers.value(),
            recent_count=self.recent.value(),
            look=self.look.currentData(),
            font="custom" if custom else "desktop",
            # with the desktop font, keep the custom one as stored (a family this machine
            # lacks would otherwise come back as the nearest one it has)
            font_family=self.font_family.currentFont().family() if custom else self._family,
            font_size=self.font_size.value() if custom else self._size,
            splash=self.splash.isChecked(),
            splash_seconds=self.splash_seconds.value(),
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
        custom = self.font_choice.currentData() == "custom"
        self.font_family.setEnabled(custom)
        self.font_size.setEnabled(custom)
        self.splash_seconds.setEnabled(self.splash.isChecked())


def _ordered(a: float, b: float) -> tuple[float, float]:
    return (a, b) if a <= b else (b, a)
