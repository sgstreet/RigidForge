"""Per-face tessellation of B-Rep shapes, and BREP bytes for passing shapes between processes.

Every triangle carries the index of the B-Rep face it came from (``face_id``), so a pick in
the viewport maps back to a ``TopoDS_Face`` (design doc section 6, items 1 and 12). Face
indices follow ``TopExp.MapShapes_s(shape, TopAbs_FACE, map)``, so ``face_at(shape, i)``
returns the face for ``face_id == i``, as long as the shape is the same one (or one read back
from the same BREP bytes).

``TopoDS_Shape`` is not picklable. ``shape_to_brep`` writes BREP text without triangulation
(meshes multiply the size about 25 times; section 6, item 13), and ``shape_from_brep`` reads it.
"""

import io
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

DEFAULT_LINEAR_DEFLECTION = 1e-4
"""Metres (0.1 mm). Chord error of the display mesh."""
DEFAULT_ANGULAR_DEFLECTION = 0.3
"""Radians."""


@dataclass(frozen=True)
class FaceMesh:
    """A triangle mesh in the shape's frame (metres) with per-triangle B-Rep face indices."""

    points: NDArray[np.float64]
    """(n, 3) vertex positions."""
    triangles: NDArray[np.int32]
    """(m, 3) vertex indices, wound so the normal points out of the solid."""
    face_id: NDArray[np.int32]
    """(m,) index of the source face in the shape's face map."""
    face_count: int
    """Number of faces in the shape, including any that produced no triangles."""
    untriangulated_faces: tuple[int, ...] = ()
    """Faces that meshing left without triangles (degenerate or failed)."""

    @property
    def triangle_count(self) -> int:
        return int(self.triangles.shape[0])


def face_map(shape: Any) -> Any:
    """The shape's faces in ``face_id`` order (1-based ``FindKey``, as OCCT maps are)."""
    from OCP.collections import IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher
    from OCP.TopAbs import TopAbs_ShapeEnum
    from OCP.TopExp import TopExp

    faces = IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher()
    TopExp.MapShapes_s(shape, TopAbs_ShapeEnum.TopAbs_FACE, faces)
    return faces


def face_at(shape: Any, face_id: int) -> Any:
    """The ``TopoDS_Face`` with this ``face_id``. Raises ``IndexError`` if out of range."""
    from OCP.TopoDS import TopoDS

    faces = face_map(shape)
    if not 0 <= face_id < faces.Extent():
        raise IndexError(f"face_id {face_id} out of range (shape has {faces.Extent()} faces)")
    return TopoDS.Face(faces.FindKey(face_id + 1))


def tessellate(
    shape: Any,
    linear_deflection: float = DEFAULT_LINEAR_DEFLECTION,
    angular_deflection: float = DEFAULT_ANGULAR_DEFLECTION,
) -> FaceMesh:
    """Mesh ``shape`` (in metres) per face. Meshing runs in parallel inside OCCT.

    This stores the triangulation on the shape, so call ``shape_to_brep`` first if the shape
    is also to be sent elsewhere.
    """
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_Orientation
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    if not (linear_deflection > 0.0 and angular_deflection > 0.0):
        raise ValueError("deflections must be positive")
    BRepMesh_IncrementalMesh(shape, linear_deflection, False, angular_deflection, True)
    faces = face_map(shape)
    points: list[NDArray[np.float64]] = []
    triangles: list[NDArray[np.int32]] = []
    face_ids: list[NDArray[np.int32]] = []
    missing: list[int] = []
    offset = 0
    for index in range(1, faces.Extent() + 1):
        face = TopoDS.Face(faces.FindKey(index))
        location = TopLoc_Location()
        triangulation = BRep_Tool.Triangulation_s(face, location)
        if triangulation is None or triangulation.NbTriangles() == 0:
            missing.append(index - 1)
            continue
        trsf = location.Transformation()
        n_nodes = triangulation.NbNodes()
        nodes = np.array(
            [triangulation.Node(k).Transformed(trsf).Coord() for k in range(1, n_nodes + 1)],
            dtype=np.float64,
        )
        tris = (
            np.array(
                [
                    triangulation.Triangle(k).Get()
                    for k in range(1, triangulation.NbTriangles() + 1)
                ],
                dtype=np.int32,
            )
            - 1
        )
        if face.Orientation() == TopAbs_Orientation.TopAbs_REVERSED:
            tris = tris[:, [0, 2, 1]]
        points.append(nodes)
        triangles.append(tris + offset)
        face_ids.append(np.full(len(tris), index - 1, dtype=np.int32))
        offset += n_nodes
    return FaceMesh(
        points=np.vstack(points) if points else np.zeros((0, 3)),
        triangles=np.vstack(triangles) if triangles else np.zeros((0, 3), dtype=np.int32),
        face_id=np.concatenate(face_ids) if face_ids else np.zeros(0, dtype=np.int32),
        face_count=faces.Extent(),
        untriangulated_faces=tuple(missing),
    )


def shape_to_brep(shape: Any) -> bytes:
    """BREP text for ``shape``, without triangulation or normals."""
    from OCP.BRepTools import BRepTools
    from OCP.TopTools import TopTools_FormatVersion

    stream = io.BytesIO()
    BRepTools.Write_s(
        shape, stream, False, False, TopTools_FormatVersion.TopTools_FormatVersion_CURRENT
    )
    return stream.getvalue()


def shape_from_brep(data: bytes) -> Any:
    from OCP.BRep import BRep_Builder
    from OCP.BRepTools import BRepTools
    from OCP.TopoDS import TopoDS_Shape

    shape = TopoDS_Shape()
    BRepTools.Read_s(shape, io.BytesIO(data), BRep_Builder())
    if shape.IsNull():
        raise ValueError("BREP data holds no shape")
    return shape
