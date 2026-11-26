"""Dialog for a joint made by mating two picked faces (M2 task 7).

The parent and child come from the two picks. The dialog adjusts the mate (flip, rotate
about the axis, offset along it), previewed live in the viewport, and sets the joint type,
name, motion axis (the mated feature's axis by default, or joint x, joint y or a custom
direction, optionally reversed) and limits. Angles are entered in degrees and lengths in
millimetres; the model stores radians and metres. Defaults satisfy validation and the
exporters (revolute and prismatic joints need limits, effort and velocity).
"""

import math
from dataclasses import dataclass
from uuid import UUID

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QWidget,
)

from rigidforge.core.model import JointLimits, JointType

AXIS_LABELS = (
    ("Mate axis (joint z)", "mate"),
    ("Joint x", "x"),
    ("Joint y", "y"),
    ("Custom", "custom"),
)
"""Axis choices shown in the dialog and the property panel (keys as in ``core.mating.AXES``)."""


@dataclass(frozen=True)
class JointDefaults:
    """Limits a new joint starts with, or a joint whose type changes to another kind of
    motion (Edit > Settings)."""

    revolute_deg: tuple[float, float] = (-90.0, 90.0)
    prismatic_mm: tuple[float, float] = (0.0, 10.0)
    effort: float = 1.0
    """N·m or N."""
    velocity: float = 1.0
    """rad/s or m/s."""

    def limits(self, joint_type: JointType) -> JointLimits | None:
        """The default limits in SI units, or ``None`` for fixed and continuous joints."""
        if joint_type == JointType.REVOLUTE:
            lower, upper = (math.radians(v) for v in self.revolute_deg)
        elif joint_type == JointType.PRISMATIC:
            lower, upper = (v / 1000.0 for v in self.prismatic_mm)
        else:
            return None
        return JointLimits(lower=lower, upper=upper, effort=self.effort, velocity=self.velocity)


@dataclass(frozen=True)
class JointSpec:
    parent: UUID
    child: UUID
    type: JointType
    name: str
    limits: JointLimits | None
    reverse: bool = False
    """Reverse the joint's motion axis (does not move the child)."""
    axis_choice: str = "mate"
    """``"mate"`` (the mated feature's axis, joint z), ``"x"``, ``"y"`` or ``"custom"``."""
    custom_axis: tuple[float, float, float] = (0.0, 0.0, 1.0)
    """The axis in the joint frame when ``axis_choice`` is ``"custom"``."""
    flip: bool = False
    """Mate the child the other way round."""
    angle: float = 0.0
    """Radians: turn the child about the joint axis."""
    offset: float = 0.0
    """Metres: move the child along the joint axis (a gap between mated faces)."""


def limits_for(
    joint_type: JointType, lower: float, upper: float, effort: float, velocity: float
) -> JointLimits | None:
    """Model limits from dialog units (degrees or millimetres); ``None`` where unused."""
    if joint_type == JointType.REVOLUTE:
        return JointLimits(
            lower=math.radians(lower), upper=math.radians(upper), effort=effort, velocity=velocity
        )
    if joint_type == JointType.PRISMATIC:
        return JointLimits(lower=lower / 1000, upper=upper / 1000, effort=effort, velocity=velocity)
    if joint_type == JointType.CONTINUOUS:
        # Continuous joints have no position limits; effort and velocity ride in JointLimits
        # only when an exporter needs them, which M1's do not.
        return None
    return None


class JointDialog(QDialog):
    """Joint settings after both picks. ``preview_changed`` fires when the mate changes."""

    preview_changed = Signal()

    def __init__(
        self,
        parent_link: tuple[UUID, str],
        child_link: tuple[UUID, str],
        parent_text: str,
        child_text: str,
        rule: str,
        default_name: str,
        parent: QWidget | None = None,
        defaults: JointDefaults | None = None,
    ) -> None:
        super().__init__(parent)
        self.defaults = JointDefaults() if defaults is None else defaults
        self.setWindowTitle("Add Joint")
        self.setObjectName("joint_dialog")
        self._parent_id, self._child_id = parent_link[0], child_link[0]
        form = QFormLayout(self)
        form.addRow("Parent:", self._label(f"{parent_link[1]}: {parent_text}"))
        form.addRow("Child:", self._label(f"{child_link[1]}: {child_text}"))
        form.addRow("Mate:", self._label(rule))
        self.flip_box = QCheckBox("Flip the child")
        self.angle_spin = self._spin(-360.0, 360.0)
        self.offset_spin = self._spin(-1e4, 1e4)
        form.addRow("", self.flip_box)
        form.addRow("Rotate about axis (deg):", self.angle_spin)
        form.addRow("Offset along axis (mm):", self.offset_spin)
        self.type_box = QComboBox()
        for joint_type in (
            JointType.REVOLUTE,
            JointType.CONTINUOUS,
            JointType.PRISMATIC,
            JointType.FIXED,
        ):
            self.type_box.addItem(joint_type.value, joint_type)
        form.addRow("Type:", self.type_box)
        self.name_edit = QLineEdit(default_name)
        form.addRow("Name:", self.name_edit)
        self.axis_box = QComboBox()
        for label, key in AXIS_LABELS:
            self.axis_box.addItem(label, key)
        form.addRow("Axis:", self.axis_box)
        custom = QWidget()
        row = QHBoxLayout(custom)
        row.setContentsMargins(0, 0, 0, 0)
        self.custom_axis = [self._spin(-1.0, 1.0, v) for v in (0.0, 0.0, 1.0)]
        for spin in self.custom_axis:
            row.addWidget(spin)
        self.custom_row = custom
        form.addRow("Custom axis (x, y, z):", custom)
        self.reverse_box = QCheckBox("Reverse the joint axis")
        form.addRow("", self.reverse_box)
        self.lower_spin = self._spin(-1e6, 1e6)
        self.upper_spin = self._spin(-1e6, 1e6)
        self.effort = self._spin(0.0, 1e9, self.defaults.effort)
        self.velocity = self._spin(0.0, 1e9, self.defaults.velocity)
        self.lower_label, self.upper_label = QLabel(), QLabel()
        form.addRow(self.lower_label, self.lower_spin)
        form.addRow(self.upper_label, self.upper_spin)
        form.addRow("Effort limit (N·m or N):", self.effort)
        form.addRow("Velocity limit (rad/s or m/s):", self.velocity)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.type_box.currentIndexChanged.connect(self._type_changed)
        self.name_edit.textChanged.connect(self._validate)
        self.flip_box.toggled.connect(self.preview_changed)
        self.angle_spin.valueChanged.connect(self.preview_changed)
        self.offset_spin.valueChanged.connect(self.preview_changed)
        self.axis_box.currentIndexChanged.connect(self._axis_changed)
        for spin in self.custom_axis:
            spin.valueChanged.connect(self._validate)
        self._type_changed()

    @staticmethod
    def _label(text: str) -> QLabel:
        label = QLabel(text)
        label.setWordWrap(True)
        return label

    @staticmethod
    def _spin(low: float, high: float, value: float = 0.0) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(low, high)
        spin.setDecimals(3)
        spin.setValue(value)
        return spin

    def _type_changed(self) -> None:
        joint_type = self.joint_type()
        limited = joint_type in (JointType.REVOLUTE, JointType.PRISMATIC)
        dynamic = joint_type != JointType.FIXED
        unit = "deg" if joint_type == JointType.REVOLUTE else "mm"
        self.lower_label.setText(f"Lower limit ({unit}):")
        self.upper_label.setText(f"Upper limit ({unit}):")
        defaults = (
            self.defaults.revolute_deg
            if joint_type == JointType.REVOLUTE
            else self.defaults.prismatic_mm
        )
        self.lower_spin.setValue(defaults[0])
        self.upper_spin.setValue(defaults[1])
        for widget in (self.lower_spin, self.upper_spin):
            widget.setEnabled(limited)
        for widget in (self.effort, self.velocity, self.reverse_box, self.axis_box):
            widget.setEnabled(dynamic)
        self._axis_changed()

    def _axis_changed(self) -> None:
        custom = self.axis_box.currentData() == "custom" and self.joint_type() != JointType.FIXED
        self.custom_row.setEnabled(custom)
        self._validate()

    def _validate(self) -> None:
        custom_ok = self.axis_box.currentData() != "custom" or any(
            abs(s.value()) > 1e-9 for s in self.custom_axis
        )
        self.ok_button.setEnabled(bool(self.name_edit.text().strip()) and custom_ok)

    def joint_type(self) -> JointType:
        return JointType(self.type_box.currentData())

    def spec(self) -> JointSpec:
        joint_type = self.joint_type()
        limits = limits_for(
            joint_type,
            self.lower_spin.value(),
            self.upper_spin.value(),
            self.effort.value(),
            self.velocity.value(),
        )
        return JointSpec(
            parent=self._parent_id,
            child=self._child_id,
            type=joint_type,
            name=self.name_edit.text().strip(),
            limits=limits,
            reverse=self.reverse_box.isChecked() and joint_type != JointType.FIXED,
            flip=self.flip_box.isChecked(),
            angle=math.radians(self.angle_spin.value()),
            offset=self.offset_spin.value() / 1000,
            axis_choice=str(self.axis_box.currentData()),
            custom_axis=(
                self.custom_axis[0].value(),
                self.custom_axis[1].value(),
                self.custom_axis[2].value(),
            ),
        )
