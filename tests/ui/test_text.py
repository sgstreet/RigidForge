"""UI text formatting (M2 task 5)."""

import math

from rigidforge.importers.faces import FaceInfo, SurfaceKind
from rigidforge.ui.text import describe_face, mm


def test_describe_faces() -> None:
    cylinder = FaceInfo(
        3, SurfaceKind.CYLINDER, 1e-4, (0, 0, 0), (0.01, 0.0, 0.0), (0, 0, 1), 0.0035
    )
    assert describe_face(cylinder) == (
        "cylinder r 3.5 mm, axis (0.000, 0.000, 1.000) through (10.00, 0.00, 0.00) mm"
    )
    plane = FaceInfo(0, SurfaceKind.PLANE, 2e-4, (0, 0, 0), (0, 0, 0), (0, -1, 0))
    assert describe_face(plane) == "plane, normal (0.000, -1.000, 0.000), area 200 mm²"
    cone = FaceInfo(
        1, SurfaceKind.CONE, 1e-4, (0, 0, 0), (0, 0, 0), (0, 0, 1), 0.002, None, math.radians(45)
    )
    assert "half-angle 45°" in describe_face(cone)
    other = FaceInfo(2, SurfaceKind.OTHER, 1e-6, (0, 0, 0), detail="BSplineSurface")
    assert describe_face(other) == "BSplineSurface surface, area 1 mm²"
    assert mm(0.0435) == "43.5 mm"
