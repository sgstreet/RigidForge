"""Human-readable text for the UI. Model values are SI; the UI shows millimetres and degrees."""

import math

from rigidforge.importers.faces import FaceInfo, SurfaceKind

MM = 1000.0


def mm(value: float) -> str:
    return f"{value * MM:.3g} mm" if abs(value * MM) < 1000 else f"{value * MM:.4g} mm"


def point_mm(p: tuple[float, float, float]) -> str:
    return "(" + ", ".join(f"{v * MM:.2f}" for v in p) + ") mm"


def direction(d: tuple[float, float, float]) -> str:
    return "(" + ", ".join(f"{v:.3f}" for v in d) + ")"


def describe_face(info: FaceInfo) -> str:
    """For example ``"cylinder r 3.5 mm, axis (0.000, 0.000, 1.000) through (...) mm"``."""
    area = f"area {info.area * MM * MM:.4g} mm²"
    if info.kind == SurfaceKind.PLANE and info.direction is not None:
        return f"plane, normal {direction(info.direction)}, {area}"
    if info.kind in (SurfaceKind.CYLINDER, SurfaceKind.CONE, SurfaceKind.TORUS):
        assert info.direction is not None and info.origin is not None
        head = f"{info.kind.value} r {mm(info.radius or 0.0)}"
        if info.kind == SurfaceKind.CONE and info.half_angle is not None:
            head += f", half-angle {math.degrees(info.half_angle):.3g}°"
        if info.kind == SurfaceKind.TORUS and info.minor_radius is not None:
            head += f", minor r {mm(info.minor_radius)}"
        return f"{head}, axis {direction(info.direction)} through {point_mm(info.origin)}"
    if info.kind == SurfaceKind.SPHERE and info.origin is not None:
        return f"sphere r {mm(info.radius or 0.0)}, centre {point_mm(info.origin)}"
    return f"{info.detail or 'other'} surface, {area}"
