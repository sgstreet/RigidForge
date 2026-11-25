"""Face edges and snap points for hovering (user request 2026-11-24)."""

from typing import Any

import numpy as np
import pytest

from rigidforge.importers.faces import SurfaceKind, describe_faces
from rigidforge.importers.snap_points import MeshFaces, snap_points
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


def _setup(world: np.ndarray) -> tuple[list[Any], MeshFaces]:
    shape = _box_with_hole()
    faces = [f.transformed(world) for f in describe_faces(shape)]
    return faces, MeshFaces(tessellate(shape))


def _moved() -> np.ndarray:
    world = np.eye(4)
    c, s = np.cos(0.7), np.sin(0.7)
    world[:2, :2] = [[c, -s], [s, c]]
    world[:3, 3] = (0.1, -0.2, 0.05)
    return world


def test_bore_snaps_to_its_centre_and_ends() -> None:
    world = _moved()
    faces, mesh = _setup(world)
    hole = next(f for f in faces if f.kind == SurfaceKind.CYLINDER)
    points = snap_points(faces, mesh, world, hole.index)
    assert [p.label for p in points] == ["centre", "end", "end"]
    local = [np.linalg.inv(world) @ np.array([*p.point, 1.0]) for p in points]
    assert local[0][:3] == pytest.approx((*HOLE_AT, BOX[2] / 2), abs=1e-9)
    assert sorted(float(p[2]) for p in local[1:]) == pytest.approx([0.0, BOX[2]], abs=1e-9)


def test_top_face_snaps_to_the_bore_centre_not_its_hollow_centre() -> None:
    world = _moved()
    faces, mesh = _setup(world)
    top = next(
        f
        for f in describe_faces(_box_with_hole())
        if f.kind == SurfaceKind.PLANE and f.direction == pytest.approx((0, 0, 1))
    )
    points = snap_points(faces, mesh, world, top.index)
    # the top face's centroid is near the hole (on its axis here), so only the bore centre
    labels = [p.label for p in points]
    assert labels.count("arc centre") == 1
    bore = next(p for p in points if p.label == "arc centre")
    local = np.linalg.inv(world) @ np.array([*bore.point, 1.0])
    assert local[:3] == pytest.approx((*HOLE_AT, BOX[2]), abs=1e-9)
    assert bore.target.normal is not None and bore.target.feature.startswith("cylinder")


def test_a_side_face_snaps_to_its_centre_only() -> None:
    world = np.eye(4)
    faces, mesh = _setup(world)
    side = next(
        f for f in faces if f.kind == SurfaceKind.PLANE and f.direction == pytest.approx((1, 0, 0))
    )
    points = snap_points(faces, mesh, world, side.index)
    assert [p.label for p in points] == ["face centre"]
    assert points[0].point == pytest.approx((BOX[0], BOX[1] / 2, BOX[2] / 2), abs=1e-9)


def test_edges_outline_the_face_without_the_seam() -> None:
    faces, mesh = _setup(np.eye(4))
    side = next(
        f for f in faces if f.kind == SurfaceKind.PLANE and f.direction == pytest.approx((1, 0, 0))
    )
    edges = mesh.edges(side.index)
    length = float(np.linalg.norm(edges[:, 1] - edges[:, 0], axis=1).sum())
    assert length == pytest.approx(2 * (BOX[1] + BOX[2]), rel=1e-9)  # the rectangle
    hole = next(f for f in faces if f.kind == SurfaceKind.CYLINDER)
    edges = mesh.edges(hole.index)
    # two rims only: every segment is at the bottom or the top, none runs along the seam
    assert np.all(np.isclose(edges[:, :, 2], 0.0) | np.isclose(edges[:, :, 2], BOX[2]))
    rims = float(np.linalg.norm(edges[:, 1] - edges[:, 0], axis=1).sum())
    assert rims == pytest.approx(2 * 2 * np.pi * HOLE_R, rel=0.01)
