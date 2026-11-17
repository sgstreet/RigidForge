"""Per-face tessellation and BREP bytes (M2 task 2)."""

import math
from typing import Any

import numpy as np
import pytest

from rigidforge.importers.tessellation import (
    FaceMesh,
    face_at,
    shape_from_brep,
    shape_to_brep,
    tessellate,
)

# A 40 x 30 x 20 mm box with a 5 mm radius hole along z through it, in metres.
BOX = (0.040, 0.030, 0.020)
HOLE_R = 0.005
HOLE_AT = (0.020, 0.015)


def _shape() -> Any:
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    box = BRepPrimAPI_MakeBox(*BOX).Shape()
    axis = gp_Ax2(gp_Pnt(*HOLE_AT, -0.001), gp_Dir(0, 0, 1))
    return BRepAlgoAPI_Cut(box, BRepPrimAPI_MakeCylinder(axis, HOLE_R, 0.030).Shape()).Shape()


def _volume(mesh: FaceMesh) -> float:
    a, b, c = (mesh.points[mesh.triangles[:, i]] for i in range(3))
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)


def _surface_type(face: Any) -> str:
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_SurfaceType

    kind = BRepAdaptor_Surface(face).GetType()
    return {
        GeomAbs_SurfaceType.GeomAbs_Plane: "plane",
        GeomAbs_SurfaceType.GeomAbs_Cylinder: "cylinder",
    }.get(kind, str(kind))


def test_every_face_is_meshed_and_tagged() -> None:
    mesh = tessellate(_shape(), 1e-5)
    assert mesh.face_count == 7  # 6 box faces + the hole's wall
    assert mesh.untriangulated_faces == ()
    assert set(mesh.face_id.tolist()) == set(range(7))
    assert mesh.points.dtype == np.float64 and mesh.points.shape[1] == 3
    assert mesh.triangles.dtype == np.int32 and mesh.face_id.dtype == np.int32
    assert len(mesh.face_id) == mesh.triangle_count
    assert mesh.triangles.min() >= 0 and mesh.triangles.max() < len(mesh.points)


def test_outward_winding_and_volume() -> None:
    expected = BOX[0] * BOX[1] * BOX[2] - math.pi * HOLE_R**2 * BOX[2]
    mesh = tessellate(_shape(), 1e-6)
    # Positive signed volume means outward normals; the chord error shrinks the hole slightly.
    assert _volume(mesh) == pytest.approx(expected, rel=1e-3)


def test_face_id_maps_to_the_right_brep_face() -> None:
    shape = _shape()
    mesh = tessellate(shape, 1e-5)
    cylinder_ids = [
        i for i in range(mesh.face_count) if _surface_type(face_at(shape, i)) == "cylinder"
    ]
    assert len(cylinder_ids) == 1
    tris = mesh.triangles[mesh.face_id == cylinder_ids[0]]
    radial = mesh.points[tris.ravel()][:, :2] - np.array(HOLE_AT)
    assert np.allclose(np.linalg.norm(radial, axis=1), HOLE_R, atol=1e-9)
    with pytest.raises(IndexError):
        face_at(shape, mesh.face_count)


def test_brep_bytes_round_trip_without_triangles() -> None:
    shape = _shape()
    before = shape_to_brep(shape)
    mesh = tessellate(shape, 1e-5)
    after = shape_to_brep(shape)  # meshing adds triangulation to the shape, not to the bytes
    assert len(after) == len(before)
    again = tessellate(shape_from_brep(before), 1e-5)
    assert again.face_count == mesh.face_count
    assert _volume(again) == pytest.approx(_volume(mesh), rel=1e-9)
    for face_id in range(mesh.face_count):
        assert _surface_type(face_at(shape_from_brep(before), face_id)) == _surface_type(
            face_at(shape, face_id)
        )


def test_bad_inputs() -> None:
    with pytest.raises(ValueError):
        tessellate(_shape(), 0.0)
    with pytest.raises(ValueError):
        shape_from_brep(b"")
