"""Turn tessellations into pyvista meshes (M2 task 3).

Each triangle keeps its ``face_id`` cell array, so a pick maps back to a B-Rep face
(task 5). Vertices are not shared between B-Rep faces, so point normals come out smooth
across a curved face and sharp at the edges between faces.
"""

from dataclasses import dataclass
from typing import cast
from uuid import UUID

import numpy as np
import pyvista as pv
from numpy.typing import NDArray

from rigidforge.importers.tessellation import FaceMesh

FACE_ID = "face_id"


@dataclass(frozen=True)
class PartDisplay:
    """What the viewport needs to draw one part."""

    part_id: UUID
    name: str
    mesh_key: str
    """Shared by every part with the same geometry (file sha256 plus product)."""
    mesh: FaceMesh
    colour: tuple[float, float, float] | None
    """Linear RGB from the file, or ``None``."""
    transform: NDArray[np.float64]
    """Part frame to world, 4x4."""


def face_mesh_polydata(mesh: FaceMesh) -> pv.PolyData:
    """A ``pv.PolyData`` of triangles with ``face_id`` cell data and point normals."""
    n = mesh.triangle_count
    cells = np.empty((n, 4), dtype=np.int64)
    cells[:, 0] = 3
    cells[:, 1:] = mesh.triangles
    poly = pv.PolyData(mesh.points.copy(), cells.ravel())
    poly.cell_data[FACE_ID] = mesh.face_id
    if n:
        poly = cast(
            pv.PolyData,
            poly.compute_normals(
                cell_normals=False,
                point_normals=True,
                split_vertices=False,
                consistent_normals=False,
                auto_orient_normals=False,
            ),
        )
    return poly


EDGE_QUANTUM = 1e-7
"""Metres: points closer than this count as one when finding seams."""


def face_edge_lines(mesh: FaceMesh) -> NDArray[np.int64]:
    """(k, 2) point index pairs outlining each B-Rep face: the triangle edges used by only
    one triangle of that face (M2 task 16).

    Seams are left out: OCCT doubles the nodes along a periodic face's seam (a cylinder's
    side), so the seam shows up as two boundary edges of the same face at the same place.
    Each B-Rep edge between two faces is drawn twice, once per face, at the same place.
    """
    t = np.asarray(mesh.triangles, dtype=np.int64).reshape(-1, 3)
    if not len(t):
        return np.empty((0, 2), dtype=np.int64)
    edges = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
    faces = np.tile(np.asarray(mesh.face_id, dtype=np.int64), 3)
    rows = np.column_stack([faces, np.sort(edges, axis=1)])
    unique, counts = np.unique(rows, axis=0, return_counts=True)
    boundary = unique[counts == 1]
    quantised = np.round(np.asarray(mesh.points, dtype=np.float64) / EDGE_QUANTUM)
    _, place = np.unique(quantised.astype(np.int64), axis=0, return_inverse=True)
    place = place.ravel()
    ends = np.sort(place[boundary[:, 1:]], axis=1)
    keys = np.column_stack([boundary[:, 0], ends])
    _, where, repeats = np.unique(keys, axis=0, return_inverse=True, return_counts=True)
    keep = (repeats[where.ravel()] == 1) & (ends[:, 0] != ends[:, 1])
    return boundary[keep, 1:]


def edge_polydata(points: NDArray[np.float64], lines: NDArray[np.int64]) -> pv.PolyData:
    """Line segments between ``points`` (shared with the part's surface mesh)."""
    cells = np.empty((len(lines), 3), dtype=np.int64)
    cells[:, 0] = 2
    cells[:, 1:] = lines
    return pv.PolyData(np.asarray(points, dtype=np.float64), lines=cells.ravel())


@dataclass(frozen=True)
class JointDisplay:
    """What the viewport needs to draw one joint frame."""

    joint_id: UUID
    frame: NDArray[np.float64]
    """Joint frame to world, 4x4 (joints at zero)."""
    axis: tuple[float, float, float]
    """Motion axis in world coordinates (unit), or zero for fixed joints."""
