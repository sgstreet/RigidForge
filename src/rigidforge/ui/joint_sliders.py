"""The Joints dock (M2 task 12): preview the robot posed at joint values.

One row per moving joint (revolute, continuous, prismatic) in model order: a slider and a
value field in degrees or millimetres, over the joint's limits (revolute without limits and
continuous: -180 to 180 degrees; prismatic without limits: -100 to 100 mm). Moving one sets
``ProjectDocument.joint_positions``: view state, not an edit, so it is not undoable and does
not mark the project changed; the main window saves it in ``workspace.json``. Zero All puts
every joint back at zero, the pose joints and origins are defined in.
"""

import math
from uuid import UUID

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDoubleSpinBox,
    QGridLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from rigidforge.core.model import Joint, JointType
from rigidforge.ui.document import ProjectDocument

STEPS = 1000
"""Slider resolution over the joint's range."""
FREE_ANGLE = math.pi
FREE_TRAVEL = 0.1
"""Metres each way for a prismatic joint without limits."""


def joint_range(joint: Joint) -> tuple[float, float]:
    """(low, high) preview range in rad or m."""
    if joint.type == JointType.PRISMATIC:
        if joint.limits is not None and joint.limits.lower < joint.limits.upper:
            return joint.limits.lower, joint.limits.upper
        return -FREE_TRAVEL, FREE_TRAVEL
    limits = joint.limits
    if joint.type == JointType.REVOLUTE and limits is not None and limits.lower < limits.upper:
        return limits.lower, limits.upper
    return -FREE_ANGLE, FREE_ANGLE


def moving(joint: Joint) -> bool:
    return joint.type in (JointType.REVOLUTE, JointType.CONTINUOUS, JointType.PRISMATIC)


def display_scale(joint: Joint) -> float:
    """SI to display units: degrees or millimetres."""
    return 1000.0 if joint.type == JointType.PRISMATIC else 180.0 / math.pi


class JointSliders(QScrollArea):
    def __init__(
        self, document: ProjectDocument, empty_text: str, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setObjectName("joint_sliders")
        self.setWidgetResizable(True)
        self._document = document
        self._empty_text = empty_text
        self.sliders: dict[UUID, QSlider] = {}
        self.spins: dict[UUID, QDoubleSpinBox] = {}
        self.zero_button: QPushButton | None = None
        self._updating = False
        document.changed.connect(self.rebuild)
        document.pose_changed.connect(self.show_values)
        self.rebuild()

    def joints(self) -> list[Joint]:
        return [j for j in self._document.model.joints if moving(j)]

    def rebuild(self) -> None:
        self.sliders, self.spins, self.zero_button = {}, {}, None
        body = QWidget()
        layout = QVBoxLayout(body)
        joints = self.joints()
        if not joints:
            empty = QLabel(self._empty_text)
            empty.setObjectName("empty_state")
            empty.setWordWrap(True)
            layout.addWidget(empty)
        else:
            note = QLabel(
                "Preview only: poses the view, picking and snapping; not saved in the model."
            )
            note.setWordWrap(True)
            layout.addWidget(note)
            grid = QGridLayout()
            for row, joint in enumerate(joints):
                self._row(grid, row, joint)
            layout.addLayout(grid)
            zero = QPushButton("Zero All")
            zero.setObjectName("zero_all")
            zero.setToolTip("Every joint back to 0, the pose joints and origins are defined in")
            zero.clicked.connect(lambda: self._document.set_joint_positions({}))
            layout.addWidget(zero)
            self.zero_button = zero
        layout.addStretch(1)
        self.setWidget(body)
        self.show_values()

    def _row(self, grid: QGridLayout, row: int, joint: Joint) -> None:
        low, high = joint_range(joint)
        scale = display_scale(joint)
        unit = "mm" if joint.type == JointType.PRISMATIC else "°"
        name = QLabel(joint.name)
        name.setToolTip(f"{joint.type.value}, {low * scale:.1f} to {high * scale:.1f} {unit}")
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(0, STEPS)
        slider.setObjectName(f"slider_{joint.id}")
        spin = QDoubleSpinBox()
        spin.setRange(low * scale, high * scale)
        spin.setDecimals(1)
        spin.setSuffix(f" {unit}")
        spin.setKeyboardTracking(False)

        def from_slider(step: int) -> None:
            if not self._updating:
                self._document.set_joint_position(joint.id, low + (high - low) * step / STEPS)

        def from_spin(value: float) -> None:
            if not self._updating:
                self._document.set_joint_position(joint.id, value / scale)

        slider.valueChanged.connect(from_slider)
        spin.valueChanged.connect(from_spin)
        grid.addWidget(name, 2 * row, 0, 1, 2)
        grid.addWidget(slider, 2 * row + 1, 0)
        grid.addWidget(spin, 2 * row + 1, 1)
        self.sliders[joint.id] = slider
        self.spins[joint.id] = spin

    def show_values(self) -> None:
        """Set the widgets from the document's positions (clamped to each range)."""
        self._updating = True
        try:
            positions = self._document.joint_positions
            for joint in self.joints():
                if joint.id not in self.sliders:
                    continue
                low, high = joint_range(joint)
                value = min(max(positions.get(joint.id, 0.0), low), high)
                self.sliders[joint.id].setValue(round((value - low) / (high - low) * STEPS))
                self.spins[joint.id].setValue(value * display_scale(joint))
        finally:
            self._updating = False
