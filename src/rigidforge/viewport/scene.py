"""Turn tessellations into pyvista meshes (M2 task 3).

The display dataclasses live in ``rigidforge.app.scene`` (no pyvista) and are re-exported
here.

Each triangle keeps its ``face_id`` cell array, so a pick maps back to a B-Rep face
(task 5). Vertices are not shared between B-Rep faces, so point normals come out smooth
across a curved face and sharp at the edges between faces.
"""

from typing import cast

import numpy as np
import pyvista as pv
from numpy.typing import NDArray

from rigidforge.app.scene import JointDisplay, PartDisplay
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
