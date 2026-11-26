"""Tessellation to pyvista meshes (M2 task 3)."""

import numpy as np
import pytest

pytest.importorskip("pyvista")

from rigidforge.core.colour import linear_to_srgb
from rigidforge.importers.tessellation import FaceMesh, tessellate
from rigidforge.viewport.scene import FACE_ID, edge_polydata, face_edge_lines, face_mesh_polydata

pytestmark = pytest.mark.gui


def _box_mesh() -> FaceMesh:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox

    return tessellate(BRepPrimAPI_MakeBox(0.02, 0.03, 0.04).Shape())


def test_face_ids_survive_and_normals_point_out() -> None:
    mesh = _box_mesh()
    poly = face_mesh_polydata(mesh)
    assert poly.n_cells == mesh.triangle_count
    assert np.array_equal(poly.cell_data[FACE_ID], mesh.face_id)
    normals = poly.point_data["Normals"]
    centre = np.array([0.01, 0.015, 0.02])
    assert np.all(np.einsum("ij,ij->i", normals, poly.points - centre) > 0)


def test_empty_mesh() -> None:
    empty = FaceMesh(np.zeros((0, 3)), np.zeros((0, 3), np.int32), np.zeros(0, np.int32), 0)
    assert face_mesh_polydata(empty).n_cells == 0


def test_linear_to_srgb() -> None:
    assert linear_to_srgb((0.0, 1.0, 2.0)) == pytest.approx((0.0, 1.0, 1.0))
    assert linear_to_srgb((0.5, 0.5, 0.5))[0] == pytest.approx(0.7354, abs=1e-4)


def _segments(mesh: FaceMesh) -> np.ndarray:
    return mesh.points[face_edge_lines(mesh)]


def test_box_edges_outline_each_face() -> None:
    mesh = _box_mesh()
    segments = _segments(mesh)
    assert len(segments) == 24  # 12 box edges, each drawn once per face
    # every segment runs along a box edge: two of its coordinates sit on the box's bounds
    on_bound = np.isclose(segments, 0.0) | np.isclose(segments, (0.02, 0.03, 0.04))
    assert np.all(on_bound.all(axis=1).sum(axis=1) >= 2)
    poly = edge_polydata(mesh.points, face_edge_lines(mesh))
    assert poly.n_lines == 24


def test_cylinder_edges_leave_out_the_seam() -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder

    radius, height = 0.01, 0.03
    mesh = tessellate(BRepPrimAPI_MakeCylinder(radius, height).Shape())
    segments = _segments(mesh)
    assert len(segments)
    # only the two circles: no segment runs up the side (the seam)
    assert np.allclose(segments[:, 0, 2], segments[:, 1, 2])
    assert set(np.round(segments[:, :, 2].ravel(), 9)) == {0.0, height}
    assert np.allclose(np.hypot(segments[..., 0], segments[..., 1]), radius, rtol=1e-6)


def test_no_edges_for_an_empty_mesh() -> None:
    empty = FaceMesh(np.zeros((0, 3)), np.zeros((0, 3), np.int32), np.zeros(0, np.int32), 0)
    assert face_edge_lines(empty).shape == (0, 2)
