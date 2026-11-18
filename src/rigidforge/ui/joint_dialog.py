"""Dialog for a joint snapped to a picked face (M2 task 7).

The frame comes from the snap (origin and axis); the dialog chooses the links, the type,
the name and the limits. Angles are entered in degrees and lengths in millimetres; the
model stores radians and metres. Defaults satisfy validation and the exporters (revolute
and prismatic joints need limits, effort and velocity).
"""

import math
from dataclasses import dataclass
from uuid import UUID

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QWidget,
)

from rigidforge.core.model import JointLimits, JointType

DEFAULT_REVOLUTE_DEG = (-90.0, 90.0)
DEFAULT_PRISMATIC_MM = (0.0, 10.0)
DEFAULT_EFFORT = 1.0
"""N·m or N."""
DEFAULT_VELOCITY = 1.0
"""rad/s or m/s."""


@dataclass(frozen=True)
class JointSpec:
    parent: UUID
    child: UUID
    type: JointType
    name: str
    limits: JointLimits | None
    flip: bool = False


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
    def __init__(
        self,
        links: list[tuple[UUID, str]],
        child: UUID,
        parents: list[UUID],
        snap_text: str,
        default_name: str,
        parent: QWidget | None = None,
    ) -> None:
        """``links`` are (id, name) for every link, ``parents`` the ids allowed as parent."""
        super().__init__(parent)
        self.setWindowTitle("Add Joint")
        self.setObjectName("joint_dialog")
        form = QFormLayout(self)
        snap = QLabel(snap_text)
        snap.setWordWrap(True)
        form.addRow("Snapped to:", snap)
        names = dict(links)
        self.parent_box = QComboBox()
        for link_id in parents:
            self.parent_box.addItem(names[link_id], link_id)
        self.child_box = QComboBox()
        self.child_box.addItem(names[child], child)
        self.child_box.setEnabled(False)
        form.addRow("Parent link:", self.parent_box)
        form.addRow("Child link:", self.child_box)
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
        self.flip_box = QCheckBox("Reverse the axis direction")
        form.addRow("", self.flip_box)
        self.lower_spin = self._spin(-1e6, 1e6)
        self.upper_spin = self._spin(-1e6, 1e6)
        self.effort = self._spin(0.0, 1e9, DEFAULT_EFFORT)
        self.velocity = self._spin(0.0, 1e9, DEFAULT_VELOCITY)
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
        self.parent_box.currentIndexChanged.connect(self._validate)
        self.name_edit.textChanged.connect(self._validate)
        self._type_changed()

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
            DEFAULT_REVOLUTE_DEG if joint_type == JointType.REVOLUTE else DEFAULT_PRISMATIC_MM
        )
        self.lower_spin.setValue(defaults[0])
        self.upper_spin.setValue(defaults[1])
        for widget in (self.lower_spin, self.upper_spin):
            widget.setEnabled(limited)
        for widget in (self.effort, self.velocity, self.flip_box):
            widget.setEnabled(dynamic)
        self._validate()

    def _validate(self) -> None:
        ok = self.parent_box.count() > 0 and bool(self.name_edit.text().strip())
        self.ok_button.setEnabled(ok)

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
            parent=self.parent_box.currentData(),
            child=self.child_box.currentData(),
            type=joint_type,
            name=self.name_edit.text().strip(),
            limits=limits,
            flip=self.flip_box.isChecked() and joint_type != JointType.FIXED,
        )
