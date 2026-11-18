"""B-Rep face descriptions for picking and snapping (M2 task 5)."""

import math
from typing import Any

import numpy as np
import pytest

from rigidforge.importers.faces import AXIAL, SurfaceKind, describe_faces
from rigidforge.importers.tessellation import tessellate

BOX = (0.040, 0.030, 0.020)
HOLE_AT, HOLE_R = (0.020, 0.015), 0.005


def _box_with_hole() -> Any:
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    box = BRepPrimAPI_MakeBox(*BOX).Shape()
    axis = gp_Ax2(gp_Pnt(*HOLE_AT, -0.001), gp_Dir(0, 0, 1))
    return BRepAlgoAPI_Cut(box, BRepPrimAPI_MakeCylinder(axis, HOLE_R, 0.030).Shape()).Shape()


def test_planes_point_out_of_the_solid_and_hole_axis_is_exact() -> None:
    shape = _box_with_hole()
    faces = describe_faces(shape)
    assert len(faces) == tessellate(shape).face_count == 7
    assert [f.index for f in faces] == list(range(7))
    centre = np.array(BOX) / 2
    planes = [f for f in faces if f.kind == SurfaceKind.PLANE]
    assert len(planes) == 6
    for plane in planes:
        assert plane.direction is not None
        assert np.dot(np.subtract(plane.centroid, centre), plane.direction) > 0
    top = next(p for p in planes if p.direction == pytest.approx((0, 0, 1)))
    assert top.area == pytest.approx(BOX[0] * BOX[1] - math.pi * HOLE_R**2, rel=1e-9)
    (hole,) = [f for f in faces if f.kind == SurfaceKind.CYLINDER]
    assert hole.radius == pytest.approx(HOLE_R)
    assert hole.direction is not None and abs(hole.direction[2]) == pytest.approx(1.0)
    # origin: the point on the axis nearest the face centroid, i.e. mid-height of the bore
    assert hole.origin == pytest.approx((*HOLE_AT, BOX[2] / 2), abs=1e-9)
    assert hole.area == pytest.approx(2 * math.pi * HOLE_R * BOX[2], rel=1e-9)


def test_cone_sphere_torus() -> None:
    from OCP.BRepPrimAPI import (
        BRepPrimAPI_MakeCone,
        BRepPrimAPI_MakeSphere,
        BRepPrimAPI_MakeTorus,
    )

    cone = describe_faces(BRepPrimAPI_MakeCone(0.01, 0.005, 0.02).Shape())
    (side,) = [f for f in cone if f.kind == SurfaceKind.CONE]
    assert side.half_angle == pytest.approx(math.atan(0.005 / 0.02))
    assert side.origin is not None and side.radius is not None
    # radius at the origin's height interpolates between the base (10 mm) and top (5 mm)
    assert side.radius == pytest.approx(0.01 - 0.005 * side.origin[2] / 0.02, rel=1e-6)
    sphere = describe_faces(BRepPrimAPI_MakeSphere(0.007).Shape())
    assert sphere[0].kind == SurfaceKind.SPHERE and sphere[0].radius == pytest.approx(0.007)
    assert sphere[0].origin == pytest.approx((0, 0, 0))
    (torus,) = describe_faces(BRepPrimAPI_MakeTorus(0.02, 0.004).Shape())
    assert torus.kind == SurfaceKind.TORUS and torus.kind in AXIAL
    assert (torus.radius, torus.minor_radius) == pytest.approx((0.02, 0.004))


def test_transformed_moves_points_and_rotates_directions() -> None:
    (hole,) = [f for f in describe_faces(_box_with_hole()) if f.kind == SurfaceKind.CYLINDER]
    m = np.eye(4)
    m[:3, :3] = [[0, -1, 0], [1, 0, 0], [0, 0, 1]]  # 90 degrees about z
    m[:3, 3] = (1.0, 2.0, 3.0)
    moved = hole.transformed(m)
    assert hole.origin is not None and moved.origin is not None
    assert moved.origin == pytest.approx(
        (1.0 - hole.origin[1], 2.0 + hole.origin[0], 3.0 + hole.origin[2])
    )
    assert moved.direction == pytest.approx(hole.direction)
    assert moved.radius == hole.radius and moved.area == hole.area


def test_snap_to_a_bore_directly_or_from_the_face_around_it() -> None:
    from rigidforge.importers.faces import snap_target

    faces = describe_faces(_box_with_hole())
    (hole,) = [f for f in faces if f.kind == SurfaceKind.CYLINDER]
    direct = snap_target(faces, hole.index, hole.centroid)
    assert direct is not None and direct.face_index == hole.index
    assert direct.origin == hole.origin and direct.feature == "cylinder r=0.005"
    top = next(f for f in faces if f.direction == pytest.approx((0, 0, 1)))
    near = (HOLE_AT[0] + 0.007, HOLE_AT[1], BOX[2])  # on the top face, 2 mm outside the bore
    via_face = snap_target(faces, top.index, near)
    assert via_face is not None and via_face.face_index == hole.index
    assert via_face.origin == pytest.approx((*HOLE_AT, BOX[2]))  # the bore's mouth
    far = (0.002, 0.002, BOX[2])
    plain = snap_target(faces, top.index, far)
    assert plain is not None and plain.feature == "plane"
    assert plain.origin == pytest.approx(far) and plain.axis == pytest.approx((0, 0, 1))
    side = next(f for f in faces if f.direction == pytest.approx((1, 0, 0)))
    side_click = (BOX[0], HOLE_AT[1], BOX[2] / 2)  # the bore axis is not perpendicular here
    assert snap_target(faces, side.index, side_click).feature == "plane"  # type: ignore[union-attr]


def test_no_snap_on_a_sphere() -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeSphere

    from rigidforge.importers.faces import snap_target

    faces = describe_faces(BRepPrimAPI_MakeSphere(0.01).Shape())
    assert snap_target(faces, 0, (0.01, 0.0, 0.0)) is None


def test_snap_prefers_the_feature_whose_rim_is_nearest_the_click() -> None:
    from rigidforge.importers.faces import FaceInfo, snap_target

    plane = FaceInfo(0, SurfaceKind.PLANE, 1e-3, (0, 0, 0), (0, 0, 0), (0, 0, 1))
    bore = FaceInfo(
        1, SurfaceKind.CYLINDER, 1e-4, (0, 0, -0.002), (0, 0, -0.002), (0, 0, 1), 0.0025
    )
    tooth = FaceInfo(
        2, SurfaceKind.CONE, 1e-7, (0.0019, 0, -0.001), (0.0019, 0, -0.001), (0, 0, 1), 0.0002
    )
    small = FaceInfo(
        3, SurfaceKind.CYLINDER, 1e-6, (0, 0, -0.004), (0, 0, -0.004), (0, 0, 1), 0.0011
    )
    target = snap_target([plane, bore, tooth, small], 0, (0.0028, 0.0, 0.0))
    assert target is not None and target.face_index == 1  # not the closer-axis tooth or hole
    assert target.origin == pytest.approx((0.0, 0.0, 0.0))
