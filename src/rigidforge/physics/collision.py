"""Collision geometry from a part's mesh (M3 task 4): one convex hull, or coacd's convex pieces.

Headless and slow for coacd (seconds to minutes per part), so callers run it in a worker
process. Every piece is a closed convex triangle mesh in the part's own frame (metres), with
outward winding. Mass properties never come from here: they come from the B-Rep.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import trimesh
from numpy.typing import NDArray

from rigidforge.core.model import CollisionShape

COLLISION_VERSION = 1
"""Bump when what these functions return changes, so cached results are recomputed."""
COACD_SEED = 0
"""coacd's search is random; a fixed seed makes the same input give the same pieces."""


class CollisionError(ValueError):
    """The mesh cannot be made into collision geometry."""


@dataclass(frozen=True)
class ConvexPiece:
    """A triangle mesh: vertices (n, 3) in metres and triangles (m, 3) indices."""

    vertices: NDArray[np.float64]
    triangles: NDArray[np.int64]


def _piece(mesh: trimesh.Trimesh) -> ConvexPiece:
    return ConvexPiece(
        np.ascontiguousarray(mesh.vertices, dtype=np.float64),
        np.ascontiguousarray(mesh.faces, dtype=np.int64),
    )


def convex_hull(vertices: NDArray[np.floating], triangles: NDArray[np.integer]) -> ConvexPiece:
    """The convex hull of a mesh's vertices."""
    points = np.asarray(vertices, dtype=np.float64)
    if len(points) < 4:
        raise CollisionError("a convex hull needs at least four points")
    try:
        hull = trimesh.Trimesh(points, np.asarray(triangles, dtype=np.int64), process=False)
        result = hull.convex_hull
    except Exception as exc:  # qhull raises its own errors on flat input
        raise CollisionError(f"no convex hull: {exc}") from exc
    if result.volume <= 0.0:
        raise CollisionError("the mesh is flat, so its convex hull has no volume")
    return _piece(result)


def convex_pieces(
    vertices: NDArray[np.floating], triangles: NDArray[np.integer], threshold: float
) -> list[ConvexPiece]:
    """coacd's approximate convex decomposition (``threshold``: concavity, 0.01 to 1)."""
    import coacd  # imported here: only workers that decompose load the native library

    coacd.set_log_level("error")
    mesh = coacd.Mesh(np.asarray(vertices, np.float64), np.asarray(triangles, np.int32))
    parts = coacd.run_coacd(mesh, threshold=threshold, seed=COACD_SEED)
    pieces = [_piece(trimesh.Trimesh(v, f, process=False)) for v, f in parts]
    if not pieces:
        raise CollisionError("coacd returned no pieces")
    return pieces


def collision_geometry(
    vertices: NDArray[np.floating],
    triangles: NDArray[np.integer],
    shape: CollisionShape,
    threshold: float,
) -> list[ConvexPiece]:
    """A part's collision geometry for ``shape``: the mesh itself, its hull, or pieces."""
    if shape is CollisionShape.MESH:
        return [ConvexPiece(np.asarray(vertices, np.float64), np.asarray(triangles, np.int64))]
    if shape is CollisionShape.HULL:
        return [convex_hull(vertices, triangles)]
    return convex_pieces(vertices, triangles, threshold)


def total_triangles(pieces: Sequence[ConvexPiece]) -> int:
    return sum(len(p.triangles) for p in pieces)
