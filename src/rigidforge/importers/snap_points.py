"""Face edges and snap points for hovering over a part (M2, user request 2026-11-24).

While the user places a joint origin, the viewport outlines the face under the cursor and
marks the points an origin can snap to, as Fusion 360 does. Everything here works on the
display mesh (``FaceMesh``) and the face descriptions (``FaceInfo``); no OCCT and no Qt.

- ``MeshFaces(mesh)`` indexes a mesh by B-Rep face once: each face's vertices and its
  boundary edges. A boundary edge is a triangle edge used once within the face, compared by
  vertex position, so the seam of a cylinder (where the mesh repeats a column of vertices)
  is not drawn.
- ``snap_points(...)`` lists the snap points of one face, in world coordinates:

  - cylinder or cone: its centre (on the axis, midway along the face) and the centres of
    its two ends; torus: its centre;
  - plane: the face centre (when it lies on the face), and the arc centre of every bore,
    shaft, boss or rounded corner of the same part whose axis is perpendicular to the plane
    and whose end lies on it.

  The point under the cursor is not in the list: ``faces.snap_target`` gives it.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from rigidforge.importers.faces import AXIAL, PARALLEL_COS, FaceInfo, SnapTarget, SurfaceKind
from rigidforge.importers.tessellation import FaceMesh

type Vec3 = tuple[float, float, float]

ON_PLANE = 1e-4
"""Metres: an axial face's end lies on a plane if within this (the mesh's chord error)."""
_POSITION_DECIMALS = 9
"""Vertices closer than 1 nm count as the same point when matching edges."""


@dataclass(frozen=True)
class SnapPoint:
    """One place a joint origin can snap to, with the frame it gives."""

    label: str
    """``"centre"``, ``"end"``, ``"face centre"`` or ``"arc centre"``."""
    target: SnapTarget

    @property
    def point(self) -> Vec3:
        return self.target.origin


class MeshFaces:
    """A display mesh indexed by B-Rep face (in the mesh's own frame)."""

    def __init__(self, mesh: FaceMesh) -> None:
        self._mesh = mesh
        order = np.argsort(mesh.face_id, kind="stable")
        ids = mesh.face_id[order]
        starts = np.searchsorted(ids, np.arange(mesh.face_count + 1))
        self._triangles = {
            face: mesh.triangles[order[starts[face] : starts[face + 1]]]
            for face in range(mesh.face_count)
            if starts[face + 1] > starts[face]
        }
        self._points: dict[int, NDArray[np.float64]] = {}
        self._edges: dict[int, NDArray[np.float64]] = {}

    def triangles(self, face: int) -> NDArray[np.float64]:
        """(m, 3, 3) corner positions of the face's triangles."""
        tris = self._triangles.get(face)
        if tris is None:
            return np.zeros((0, 3, 3))
        return self._mesh.points[tris]

    def points(self, face: int) -> NDArray[np.float64]:
        """(n, 3) the face's vertices."""
        if face not in self._points:
            tris = self._triangles.get(face)
            self._points[face] = (
                np.zeros((0, 3)) if tris is None else self._mesh.points[np.unique(tris)]
            )
        return self._points[face]

    def edges(self, face: int) -> NDArray[np.float64]:
        """(k, 2, 3) the face's boundary as line segments."""
        if face in self._edges:
            return self._edges[face]
        tris = self._triangles.get(face)
        if tris is None:
            self._edges[face] = np.zeros((0, 2, 3))
            return self._edges[face]
        # vertex ids by position, so repeated seam vertices match
        _, where = np.unique(
            np.round(self._mesh.points[np.unique(tris)], _POSITION_DECIMALS),
            axis=0,
            return_inverse=True,
        )
        position = np.full(self._mesh.points.shape[0], -1, dtype=np.int64)
        position[np.unique(tris)] = where.ravel()
        pairs = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
        keys = np.sort(position[pairs], axis=1)
        _, first, counts = np.unique(keys, axis=0, return_index=True, return_counts=True)
        boundary = pairs[first[counts == 1]]
        self._edges[face] = self._mesh.points[boundary]
        return self._edges[face]


def transform_points(
    points: NDArray[np.float64], matrix: NDArray[np.float64]
) -> NDArray[np.float64]:
    """Points of any shape ``(..., 3)`` moved by a rigid 4x4 transform."""
    return points @ matrix[:3, :3].T + matrix[:3, 3]


def _vec(values: NDArray[np.float64]) -> Vec3:
    return (float(values[0]), float(values[1]), float(values[2]))


def _signature(face: FaceInfo) -> str:
    return f"{face.kind.value} r={face.radius:.6g}" if face.radius else face.kind.value


def _extent(
    mesh: MeshFaces, world: NDArray[np.float64], face: FaceInfo
) -> tuple[float, float] | None:
    """(min, max) of the face's vertices along its axis, measured from ``face.origin``."""
    points = mesh.points(face.index)
    if points.size == 0 or face.origin is None or face.direction is None:
        return None
    offsets = transform_points(points, world) - np.asarray(face.origin)
    along = offsets @ np.asarray(face.direction)
    return float(along.min()), float(along.max())


def _inside(point: NDArray[np.float64], triangles: NDArray[np.float64]) -> bool:
    """Whether a point on the face's plane lies in one of its triangles."""
    if triangles.size == 0:
        return False
    a, b, c = triangles[:, 0], triangles[:, 1], triangles[:, 2]
    v0, v1, v2 = b - a, c - a, point - a
    d00 = np.einsum("ij,ij->i", v0, v0)
    d01 = np.einsum("ij,ij->i", v0, v1)
    d11 = np.einsum("ij,ij->i", v1, v1)
    d20 = np.einsum("ij,ij->i", v2, v0)
    d21 = np.einsum("ij,ij->i", v2, v1)
    denom = d00 * d11 - d01 * d01
    ok = np.abs(denom) > 1e-30
    v = np.where(ok, (d11 * d20 - d01 * d21) / np.where(ok, denom, 1.0), -1.0)
    w = np.where(ok, (d00 * d21 - d01 * d20) / np.where(ok, denom, 1.0), -1.0)
    tol = -1e-9
    return bool(np.any(ok & (v >= tol) & (w >= tol) & (v + w <= 1.0 - tol)))


def snap_points(
    faces: Sequence[FaceInfo], mesh: MeshFaces, world: NDArray[np.float64], picked: int
) -> list[SnapPoint]:
    """The snap points of face ``picked`` (see the module docstring), in world coordinates.

    ``faces`` are the part's faces in world coordinates, ``mesh`` its display mesh and
    ``world`` the part's world transform (mesh frame to world).
    """
    if not 0 <= picked < len(faces):
        return []
    face = faces[picked]
    if face.kind in AXIAL:
        return _axial_points(face, mesh, world)
    if face.kind == SurfaceKind.PLANE and face.direction is not None:
        return _plane_points(faces, face, mesh, world)
    return []


def _axial_points(face: FaceInfo, mesh: MeshFaces, world: NDArray[np.float64]) -> list[SnapPoint]:
    if face.origin is None or face.direction is None:
        return []
    direction = face.direction
    origin, axis = np.asarray(face.origin), np.asarray(direction)
    signature = _signature(face)

    def at(label: str, t: float) -> SnapPoint:
        return SnapPoint(
            label, SnapTarget(face.index, _vec(origin + t * axis), direction, signature)
        )

    extent = _extent(mesh, world, face) if face.kind != SurfaceKind.TORUS else None
    if extent is None:
        return [at("centre", 0.0)]
    low, high = extent
    return [at("centre", 0.5 * (low + high)), at("end", low), at("end", high)]


def _plane_points(
    faces: Sequence[FaceInfo], face: FaceInfo, mesh: MeshFaces, world: NDArray[np.float64]
) -> list[SnapPoint]:
    assert face.direction is not None
    normal = np.asarray(face.direction)
    triangles = transform_points(mesh.triangles(face.index), world)
    plane_point = triangles[0, 0] if triangles.size else np.asarray(face.centroid)
    found: list[SnapPoint] = []
    centroid = np.asarray(face.centroid)
    centre = centroid - float(np.dot(centroid - plane_point, normal)) * normal
    if _inside(centre, triangles):
        found.append(
            SnapPoint(
                "face centre",
                SnapTarget(face.index, _vec(centre), face.direction, "plane", face.direction),
            )
        )
    # cylinders first, so a bore's centre is named after the bore, not its chamfer
    for other in sorted(faces, key=lambda f: f.kind != SurfaceKind.CYLINDER):
        if other.kind not in AXIAL or other.origin is None or other.direction is None:
            continue
        axis = np.asarray(other.direction)
        if abs(float(np.dot(axis, normal))) < PARALLEL_COS:
            continue
        origin = np.asarray(other.origin)
        t = float(np.dot(plane_point - origin, normal) / np.dot(axis, normal))
        extent = _extent(mesh, world, other)
        if extent is None or not (abs(t - extent[0]) <= ON_PLANE or abs(t - extent[1]) <= ON_PLANE):
            continue
        crossing = origin + t * axis
        if any(np.allclose(crossing, np.asarray(s.point), atol=1e-6) for s in found):
            continue  # coaxial features (a bore and its chamfer) share one centre
        found.append(
            SnapPoint(
                "arc centre",
                SnapTarget(
                    other.index, _vec(crossing), other.direction, _signature(other), face.direction
                ),
            )
        )
    return found
