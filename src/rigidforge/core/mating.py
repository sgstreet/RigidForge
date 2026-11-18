"""Mating two features: where a child link must move so its feature meets a parent's (task 7).

A ``MateFeature`` is a point and a unit direction in world coordinates, taken from a picked
face (see ``rigidforge.importers.faces.snap_target``). ``on_plane`` says the pick was on a
flat face, whose outward normal is then the direction.

Rules (``mate_motion``):

- Both picks on flat faces: **face to face**. The child's outward normal is turned to point
  against the parent's, as when a horn is pressed onto a servo's output face.
- Otherwise (a bore, a shaft, or one flat face): **coaxial**, turning the child by the
  smallest rotation that lines up the axes in either direction.
- ``flip`` reverses the child; ``angle`` (radians) turns it about the parent axis;
  ``offset`` (metres) moves it along the parent axis, a positive offset leaving a gap between
  mated faces.

The result is a rigid 4x4 motion in world coordinates that takes the child feature's point
to the parent feature's point (plus the offset).
"""

import math
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from rigidforge.core.transforms import frame_from_axis

type Vec3 = tuple[float, float, float]


@dataclass(frozen=True)
class MateFeature:
    origin: Vec3
    axis: Vec3
    """Unit direction: the outward normal for a flat-face pick, the feature axis otherwise."""
    on_plane: bool


def _unit(v: Vec3 | NDArray[np.float64]) -> NDArray[np.float64]:
    a = np.asarray(v, dtype=np.float64)
    n = float(np.linalg.norm(a))
    if not math.isfinite(n) or n == 0.0:
        raise ValueError("direction must be finite and non-zero")
    return a / n


def axis_angle(axis: NDArray[np.float64], angle: float) -> NDArray[np.float64]:
    """3x3 rotation by ``angle`` about the unit ``axis``."""
    x, y, z = (float(c) for c in axis)
    k = np.array([[0.0, -z, y], [z, 0.0, -x], [-y, x, 0.0]])
    return np.eye(3) + math.sin(angle) * k + (1.0 - math.cos(angle)) * (k @ k)


def rotation_between(a: NDArray[np.float64], b: NDArray[np.float64]) -> NDArray[np.float64]:
    """The smallest rotation taking unit vector ``a`` to unit vector ``b``."""
    cross = np.cross(a, b)
    sin = float(np.linalg.norm(cross))
    cos = float(np.dot(a, b))
    if sin < 1e-12:
        if cos > 0.0:
            return np.eye(3)
        helper = np.eye(3)[int(np.argmin(np.abs(a)))]  # half turn about any perpendicular
        perpendicular = np.asarray(np.cross(a, helper), dtype=np.float64)
        return axis_angle(perpendicular / float(np.linalg.norm(perpendicular)), math.pi)
    return axis_angle(np.asarray(cross, dtype=np.float64) / sin, math.atan2(sin, cos))


def face_to_face(parent: MateFeature, child: MateFeature) -> bool:
    return parent.on_plane and child.on_plane


def mate_motion(
    parent: MateFeature,
    child: MateFeature,
    *,
    flip: bool = False,
    angle: float = 0.0,
    offset: float = 0.0,
) -> NDArray[np.float64]:
    """World motion that brings ``child`` onto ``parent`` (see the module docstring)."""
    zp, zc = _unit(parent.axis), _unit(child.axis)
    coaxial_sign = 1.0 if float(np.dot(zc, zp)) >= 0.0 else -1.0
    target = -zp if face_to_face(parent, child) else coaxial_sign * zp
    if flip:
        target = -target
    rotation = axis_angle(zp, angle) @ rotation_between(zc, target)
    motion = np.eye(4)
    motion[:3, :3] = rotation
    motion[:3, 3] = np.asarray(parent.origin) + offset * zp - rotation @ np.asarray(child.origin)
    return motion


def joint_frame(parent: MateFeature, reverse: bool = False) -> NDArray[np.float64]:
    """The joint frame: at the parent feature, z along its axis (reversed on request)."""
    axis = -_unit(parent.axis) if reverse else _unit(parent.axis)
    return frame_from_axis(parent.origin, axis)
