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

from rigidforge.importers.tessellation import FaceMesh, face_edge_lines

__all__ = [
    "FACE_ID",
    "JointDisplay",
    "PartDisplay",
    "edge_polydata",
    "face_edge_lines",
    "face_mesh_polydata",
]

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
    edges: NDArray[np.int64] | None = None
    """``face_edge_lines`` of the mesh, when the worker computed it (M2 task 25)."""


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
