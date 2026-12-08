"""Joint settings shared by every front end: default limits (Edit > Settings), what the
joint dialog asks for (``JointSpec``), limits in dialog units (degrees or millimetres), and
the lines between joint frames that View > Show Joint Lengths draws (``length_marks``).
"""

import math
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from uuid import UUID

from rigidforge.core.kinematics import joint_segments
from rigidforge.core.model import JointLimits, JointType, RobotModel

type Point = tuple[float, float, float]


@dataclass(frozen=True)
class LengthMark:
    """A line between two joint frames (world points, metres) and its label."""

    start: Point
    end: Point
    label: str


def length_label(length: float) -> str:
    """A length in metres as the panels show lengths: millimetres, one decimal."""
    return f"{round(length * 1000.0, 1) + 0.0:.1f} mm"


def length_marks(
    model: RobotModel, positions: Mapping[UUID, float], hidden: Collection[UUID] = ()
) -> list[LengthMark]:
    """A mark from each link's parent joint to each of its child joints at the pose shown
    (issue 17), leaving out links and joints that are hidden."""
    return [
        LengthMark(s.start, s.end, length_label(s.length))
        for s in joint_segments(model, positions)
        if not {s.link, s.parent_joint, s.child_joint} & set(hidden)
    ]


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


def limits_for_type(
    joint_type: JointType, current: JointLimits | None, defaults: JointDefaults | None = None
) -> JointLimits | None:
    """Limits after a type change: the default range for the new type, keeping the current
    effort and velocity limits when there are any."""
    limits = (JointDefaults() if defaults is None else defaults).limits(joint_type)
    if limits is None:
        return None
    effort = current.effort if current and current.effort is not None else limits.effort
    velocity = current.velocity if current and current.velocity is not None else limits.velocity
    return limits.model_copy(update={"effort": effort, "velocity": velocity})
