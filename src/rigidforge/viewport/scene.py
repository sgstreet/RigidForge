"""Turn tessellations into pyvista meshes (M2 task 3).

Each triangle keeps its ``face_id`` cell array, so a pick maps back to a B-Rep face
(task 5). Vertices are not shared between B-Rep faces, so point normals come out smooth
across a curved face and sharp at the edges between faces.
"""

from typing import cast

import numpy as np
import pyvista as pv

from rigidforge.importers.tessellation import FaceMesh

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


def linear_to_srgb(rgb: tuple[float, float, float]) -> tuple[float, float, float]:
    """STEP colours are linear RGB; VTK expects display (sRGB) values."""

    def channel(c: float) -> float:
        c = min(max(c, 0.0), 1.0)
        return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055

    r, g, b = rgb
    return channel(r), channel(g), channel(b)
