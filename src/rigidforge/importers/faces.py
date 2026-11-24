"""Describe B-Rep faces for picking and joint snapping (M2 task 5).

``describe_faces(shape)`` returns one ``FaceInfo`` per face, indexed like the tessellation's
``face_id`` (``TopExp.MapShapes_s`` order), so a viewport pick maps to a description without
touching OCCT on the UI thread. It runs in the worker alongside tessellation.

Geometry is in the shape's frame, in metres; ``FaceInfo.transformed`` moves it to the world.

- Plane: ``origin`` is the face centroid, ``direction`` the outward normal (flipped for a
  reversed face, so it points out of the solid). The centroid can lie off the face (a frame
  or a ring), so the GUI replaces it with the clicked point.
- Cylinder, cone, torus: ``direction`` is the axis and ``origin`` the point on the axis
  nearest the face centroid, which is the natural joint origin for a bore or a shaft (task 7).
  ``radius`` is the cylinder radius, the cone's radius at that point, or the torus's major
  radius (``minor_radius`` is its minor radius). ``half_angle`` is the cone's semi-angle.
- Sphere: ``origin`` is the centre and ``radius`` the radius.
- Other surfaces (B-spline, Bezier, revolution, extrusion, offset): kind, area and centroid
  only.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any

import numpy as np
from numpy.typing import NDArray

from rigidforge.core.mating import MateFeature

type Vec3 = tuple[float, float, float]


class SurfaceKind(StrEnum):
    PLANE = "plane"
    CYLINDER = "cylinder"
    CONE = "cone"
    SPHERE = "sphere"
    TORUS = "torus"
    OTHER = "other"


AXIAL = (SurfaceKind.CYLINDER, SurfaceKind.CONE, SurfaceKind.TORUS)
"""Surfaces with an axis a joint can snap to."""


@dataclass(frozen=True)
class FaceInfo:
    index: int
    kind: SurfaceKind
    area: float
    """Square metres."""
    centroid: Vec3
    origin: Vec3 | None = None
    direction: Vec3 | None = None
    """Unit vector: the outward normal of a plane, or the axis of an axial surface."""
    radius: float | None = None
    minor_radius: float | None = None
    half_angle: float | None = None
    """Radians, cones only."""
    detail: str = ""
    """OCCT surface type name for ``OTHER`` faces."""

    def transformed(self, matrix: NDArray[np.float64]) -> "FaceInfo":
        """The same face after a rigid 4x4 transform (part frame to world)."""
        rot, shift = matrix[:3, :3], matrix[:3, 3]

        def point(p: Vec3 | None) -> Vec3 | None:
            return None if p is None else _vec(rot @ np.asarray(p) + shift)

        def vector(v: Vec3 | None) -> Vec3 | None:
            return None if v is None else _vec(rot @ np.asarray(v))

        return replace(
            self,
            centroid=_vec(rot @ np.asarray(self.centroid) + shift),
            origin=point(self.origin),
            direction=vector(self.direction),
        )


def _vec(values: Any) -> Vec3:
    x, y, z = (float(v) for v in values)
    return (x, y, z)


def _unit(values: Any) -> Vec3:
    v = np.asarray(values, dtype=np.float64)
    return _vec(v / np.linalg.norm(v))


def describe_face(face: Any, index: int) -> FaceInfo:
    """Describe one ``TopoDS_Face`` (see the module docstring for what each kind holds)."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepGProp import BRepGProp
    from OCP.GeomAbs import GeomAbs_SurfaceType as S
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_Orientation

    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(face, props)
    area = float(props.Mass())
    centroid = np.asarray(props.CentreOfMass().Coord(), dtype=np.float64)
    base = FaceInfo(index, SurfaceKind.OTHER, area, _vec(centroid))
    surface = BRepAdaptor_Surface(face)
    kind = surface.GetType()

    def on_axis(location: Any, direction: Any) -> tuple[Vec3, Vec3, NDArray[np.float64]]:
        loc = np.asarray(location.Coord(), dtype=np.float64)
        axis = np.asarray(_unit(direction.Coord()))
        point = loc + float(np.dot(centroid - loc, axis)) * axis
        return _vec(point), _vec(axis), point

    if kind == S.GeomAbs_Plane:
        normal = np.asarray(_unit(surface.Plane().Axis().Direction().Coord()))
        if face.Orientation() == TopAbs_Orientation.TopAbs_REVERSED:
            normal = -normal
        return replace(base, kind=SurfaceKind.PLANE, origin=base.centroid, direction=_vec(normal))
    if kind == S.GeomAbs_Cylinder:
        cylinder = surface.Cylinder()
        axis = cylinder.Axis()
        origin, direction, _ = on_axis(axis.Location(), axis.Direction())
        return replace(
            base,
            kind=SurfaceKind.CYLINDER,
            origin=origin,
            direction=direction,
            radius=float(cylinder.Radius()),
        )
    if kind == S.GeomAbs_Cone:
        cone = surface.Cone()
        axis = cone.Axis()
        origin, direction, point = on_axis(axis.Location(), axis.Direction())
        apex = np.asarray(cone.Apex().Coord(), dtype=np.float64)
        semi = float(cone.SemiAngle())
        radius = abs(float(np.dot(point - apex, direction)) * np.tan(semi))
        return replace(
            base,
            kind=SurfaceKind.CONE,
            origin=origin,
            direction=direction,
            radius=float(radius),
            half_angle=abs(semi),
        )
    if kind == S.GeomAbs_Sphere:
        sphere = surface.Sphere()
        return replace(
            base,
            kind=SurfaceKind.SPHERE,
            origin=_vec(sphere.Location().Coord()),
            radius=float(sphere.Radius()),
        )
    if kind == S.GeomAbs_Torus:
        torus = surface.Torus()
        axis = torus.Axis()
        return replace(
            base,
            kind=SurfaceKind.TORUS,
            origin=_vec(axis.Location().Coord()),
            direction=_unit(axis.Direction().Coord()),
            radius=float(torus.MajorRadius()),
            minor_radius=float(torus.MinorRadius()),
        )
    return replace(base, detail=str(kind.name).removeprefix("GeomAbs_"))


def describe_faces(shape: Any) -> tuple[FaceInfo, ...]:
    """One ``FaceInfo`` per face, in ``face_id`` order (see ``tessellation.face_at``)."""
    from OCP.TopoDS import TopoDS

    from rigidforge.importers.tessellation import face_map

    faces = face_map(shape)
    return tuple(describe_face(TopoDS.Face(faces.FindKey(i + 1)), i) for i in range(faces.Extent()))


# --- snapping ------------------------------------------------------------------------------

PARALLEL_COS = 0.9995
"""|cos| above which an axis counts as parallel to a plane normal (about 1.8 degrees)."""
SNAP_REACH = 0.003
"""Metres beyond a bore's radius within which a click on the surrounding face snaps to it."""


@dataclass(frozen=True)
class SnapTarget:
    """A joint frame candidate: an origin and an axis, both in world coordinates."""

    face_index: int
    """The face the axis came from (may differ from the picked face; see ``snap_target``)."""
    origin: Vec3
    axis: Vec3
    feature: str
    """Short signature for ``SnapHint.feature``, for example ``"cylinder r=0.002"``."""
    normal: Vec3 | None = None
    """Outward normal of the clicked face when the click was on a flat face."""

    def mate_feature(self) -> MateFeature:
        """For mating: a flat-face pick points along its outward normal (the axis of a bore
        found from that face is signed to match), any other pick along its axis."""
        if self.normal is None:
            return MateFeature(self.origin, self.axis, on_plane=False)
        axis = np.asarray(self.axis)
        sign = 1.0 if float(np.dot(axis, np.asarray(self.normal))) >= 0.0 else -1.0
        return MateFeature(self.origin, _vec(sign * axis), on_plane=True)


def _signature(face: FaceInfo) -> str:
    return f"{face.kind.value} r={face.radius:.6g}" if face.radius else face.kind.value


def snap_target(faces: Sequence[FaceInfo], picked: int, point: Vec3) -> SnapTarget | None:
    """Where a joint snaps for a click at ``point`` on face ``picked`` (all in world coords).

    - Cylinder, cone or torus: its axis, through the axis point nearest the face centroid.
    - Plane: if a cylinder, cone or torus of the same part has its axis perpendicular to
      the plane and within its radius plus ``SNAP_REACH`` (at least 2.5 radii) of the click,
      snap to that axis where it crosses the plane. If several qualify, the one whose edge
      circle is nearest the click wins, so clicking beside a bore picks the bore rather than
      a small chamfer or spline tooth nearby, and a shaft wins over a smaller coaxial hole.
      This makes a short bore seen end-on, or a boss on a face, easy to hit by clicking the
      face around it. Otherwise the plane normal through the clicked point.
    - Anything else (sphere, B-spline): ``None``.
    """
    face = faces[picked]
    if face.kind in AXIAL and face.origin is not None and face.direction is not None:
        return SnapTarget(face.index, face.origin, face.direction, _signature(face))
    if face.kind != SurfaceKind.PLANE or face.direction is None:
        return None
    normal = np.asarray(face.direction)
    click = np.asarray(point, dtype=np.float64)
    best: tuple[float, FaceInfo] | None = None
    for other in faces:
        if other.kind not in AXIAL or other.origin is None or other.direction is None:
            continue
        axis = np.asarray(other.direction)
        if abs(float(np.dot(axis, normal))) < PARALLEL_COS:
            continue
        offset = click - np.asarray(other.origin)
        distance = float(np.linalg.norm(offset - np.dot(offset, axis) * axis))
        radius = other.radius or 0.0
        rim = abs(distance - radius)  # how far the click is from the feature's edge circle
        if distance <= max(radius + SNAP_REACH, 2.5 * radius) and (best is None or rim < best[0]):
            best = (rim, other)
    if best is None:
        return SnapTarget(face.index, _vec(click), face.direction, "plane", face.direction)
    target = best[1]
    assert target.origin is not None and target.direction is not None
    axis = np.asarray(target.direction)
    # where the axis crosses the picked plane
    t = float(np.dot(click - np.asarray(target.origin), normal) / np.dot(axis, normal))
    crossing = np.asarray(target.origin) + t * axis
    return SnapTarget(
        target.index, _vec(crossing), target.direction, _signature(target), face.direction
    )
