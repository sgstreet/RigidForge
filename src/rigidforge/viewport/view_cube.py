"""The view cube in the viewport's upper right corner (M2 task 19, after Fusion 360's).

Click a face, edge or corner to turn the camera to that view; the cube turns with the
camera, and the region under the cursor lights up. Each face is split 3 by 3: the centre
square is the face, the strips along its sides are the cube's edges and the small corner
squares are its corners, so the 26 regions (6 faces, 12 edges, 8 corners) are each named by
a direction with components in {-1, 0, 1}. Clicking one looks at the scene from that side:
the camera moves to the focal point plus that direction, keeping its distance.

Z is up. Faces are named for a z-up robot: Front looks from -y, Right from +x, Top from +z.
The cube's own small x, y and z axes run from its (-1, -1, -1) corner, and stand in for the
orientation axes of task 18.

Everything here is built and drawn on the main thread (VTK); ``cube_mesh``, ``region_view``
and ``label_transform`` are plain numpy and pyvista, tested without rendering.
"""

from collections.abc import Sequence
from typing import Any

import numpy as np
import pyvista as pv
from numpy.typing import NDArray
from vtkmodules.vtkRenderingCore import (
    vtkActor,
    vtkBillboardTextActor3D,
    vtkCellPicker,
    vtkPolyDataMapper,
    vtkRenderer,
)
from vtkmodules.vtkRenderingFreeType import vtkVectorText

type Direction = tuple[int, int, int]

REGION = "region"
"""Cell data: the index of each triangle's region in ``REGIONS``."""
BORDER = 0.3
"""Half-width of the edge strips and corner squares, on a cube of half-size 1."""
FACE_LABELS: dict[Direction, str] = {
    (0, 0, 1): "TOP",
    (0, 0, -1): "BOTTOM",
    (0, -1, 0): "FRONT",
    (0, 1, 0): "BACK",
    (1, 0, 0): "RIGHT",
    (-1, 0, 0): "LEFT",
}
FACE_COLOUR = (215, 221, 228)
EDGE_COLOUR = (182, 190, 199)
CORNER_COLOUR = (160, 169, 180)
HOVER_COLOUR = (26, 217, 255)
LABEL_COLOUR = (0.16, 0.19, 0.23)
AXIS_COLOURS = {"x": (0.9, 0.2, 0.2), "y": (0.25, 0.75, 0.3), "z": (0.25, 0.45, 0.95)}
CUBE_DISTANCE = 6.0
"""The cube camera's distance from the cube's centre (its half-size is 1)."""
CUBE_VIEW_ANGLE = 30.0


def _face_axes(normal: Direction) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """Two unit axes in the face's plane, with ``u x v`` along the outward normal."""
    n = np.asarray(normal, dtype=np.float64)
    helper = np.array([0.0, 0.0, 1.0]) if abs(n[2]) < 0.5 else np.array([0.0, 1.0, 0.0])
    u = np.cross(helper, n)
    u /= np.linalg.norm(u)
    v = np.cross(n, u)
    return u, v


def _regions() -> tuple[Direction, ...]:
    out: list[Direction] = []
    for x in (-1, 0, 1):
        for y in (-1, 0, 1):
            for z in (-1, 0, 1):
                if (x, y, z) != (0, 0, 0):
                    out.append((x, y, z))
    return tuple(out)


REGIONS: tuple[Direction, ...] = _regions()
"""The 26 directions: 6 faces, 12 edges and 8 corners."""


def region_kind(direction: Direction) -> str:
    """``"face"``, ``"edge"`` or ``"corner"``."""
    return {1: "face", 2: "edge", 3: "corner"}[sum(1 for c in direction if c)]


def cube_mesh() -> pv.PolyData:
    """The cube, half-size 1: two triangles per cell of each face's 3 by 3 grid, with the
    ``REGION`` cell array and outward winding."""
    steps = (-1.0, -1.0 + 2 * BORDER, 1.0 - 2 * BORDER, 1.0)
    points: list[NDArray[np.float64]] = []
    faces: list[int] = []
    regions: list[int] = []
    index = {d: i for i, d in enumerate(REGIONS)}
    for normal in FACE_LABELS:
        n = np.asarray(normal, dtype=np.float64)
        u, v = _face_axes(normal)
        for i in range(3):
            for j in range(3):
                direction = n + (i - 1) * u + (j - 1) * v
                key = tuple(round(float(c)) for c in direction)
                corners = [
                    n + steps[i + a] * u + steps[j + b] * v
                    for a, b in ((0, 0), (1, 0), (1, 1), (0, 1))
                ]
                base = len(points)
                points.extend(corners)
                faces.extend((3, base, base + 1, base + 2, 3, base, base + 2, base + 3))
                regions.extend([index[key]] * 2)  # type: ignore[index]
    mesh = pv.PolyData(np.array(points), np.array(faces))
    mesh.cell_data[REGION] = np.array(regions, dtype=np.int32)
    return mesh


def region_view(direction: Direction) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """(unit vector from the focal point to the camera, view-up) for looking at the scene
    from ``direction``: z up, except straight down or up, where +y is up on screen."""
    d = np.asarray(direction, dtype=np.float64)
    d /= np.linalg.norm(d)
    up = (
        np.array([0.0, 1.0, 0.0])
        if direction[0] == direction[1] == 0
        else np.array([0.0, 0.0, 1.0])
    )
    return d, up


def label_transform(normal: Direction) -> NDArray[np.float64]:
    """4x4 placing text (x right, y up, in the xy plane) on a face, read from outside: up is
    z on the sides and +y on the top and bottom, as in ``region_view``."""
    n = np.asarray(normal, dtype=np.float64)
    up = np.array([0.0, 1.0, 0.0]) if abs(n[2]) > 0.5 else np.array([0.0, 0.0, 1.0])
    right = np.cross(up, n)
    matrix = np.eye(4)
    matrix[:3, 0], matrix[:3, 1], matrix[:3, 2] = right, up, n
    matrix[:3, 3] = n * 1.002
    return matrix


def _label_mesh(text: str, normal: Direction) -> pv.PolyData:
    source = vtkVectorText()
    source.SetText(text)
    source.Update()
    mesh = pv.wrap(source.GetOutput())
    xmin, xmax, ymin, ymax, _, _ = mesh.bounds
    width = 2 * (1 - 2 * BORDER) * 0.9  # fits the centre square
    scale = min(width / max(xmax - xmin, 1e-9), 0.45 / max(ymax - ymin, 1e-9))
    mesh.points = (mesh.points - [(xmin + xmax) / 2, (ymin + ymax) / 2, 0.0]) * scale
    return mesh.transform(label_transform(normal), inplace=False)


def _colours(hover: int | None, regions: NDArray[np.int32]) -> NDArray[np.uint8]:
    by_kind = {"face": FACE_COLOUR, "edge": EDGE_COLOUR, "corner": CORNER_COLOUR}
    table = np.array(
        [HOVER_COLOUR if i == hover else by_kind[region_kind(d)] for i, d in enumerate(REGIONS)],
        dtype=np.uint8,
    )
    return table[regions]


class ViewCube:
    """The cube's renderer, in the top layer over ``viewport`` (normalised coordinates)."""

    def __init__(self, viewport: Sequence[float], layer: int) -> None:
        self.renderer = vtkRenderer()
        self.renderer.SetLayer(layer)
        self.renderer.SetViewport(*viewport)
        self.renderer.InteractiveOff()
        self.mesh = cube_mesh()
        self._regions = np.asarray(self.mesh.cell_data[REGION])
        self.mesh.cell_data["colours"] = _colours(None, self._regions)
        mapper = vtkPolyDataMapper()
        mapper.SetInputData(self.mesh)
        mapper.SetScalarModeToUseCellFieldData()
        mapper.SelectColorArray("colours")
        mapper.SetColorModeToDirectScalars()
        mapper.ScalarVisibilityOn()
        self.actor = vtkActor()
        self.actor.SetMapper(mapper)
        self.actor.GetProperty().SetAmbient(0.35)
        self.actor.GetProperty().SetDiffuse(0.7)
        self.renderer.AddActor(self.actor)
        self.hovered: int | None = None
        for normal, text in FACE_LABELS.items():
            label = _line_actor_for(_label_mesh(text, normal), LABEL_COLOUR)
            label.PickableOff()
            self.renderer.AddActor(label)
        self._add_axes()
        self._picker = vtkCellPicker()
        self._picker.SetTolerance(0.0)
        self._picker.PickFromListOn()
        self._picker.AddPickList(self.actor)
        camera = self.renderer.GetActiveCamera()
        camera.SetViewAngle(CUBE_VIEW_ANGLE)

    def _add_axes(self) -> None:
        corner = np.array([-1.0, -1.0, -1.0])
        for i, axis in enumerate("xyz"):
            end = corner.copy()
            end[i] += 2.9
            line = pv.Line(corner, end)
            actor = _line_actor_for(line, AXIS_COLOURS[axis], width=3.0)
            actor.PickableOff()
            self.renderer.AddActor(actor)
            label = vtkBillboardTextActor3D()
            label.SetInput(axis.upper())
            label.SetPosition(*(end + (end - corner) * 0.08))
            prop = label.GetTextProperty()
            prop.SetColor(*AXIS_COLOURS[axis])
            prop.SetFontSize(14)
            prop.BoldOn()
            prop.SetJustificationToCentered()
            prop.SetVerticalJustificationToCentered()
            label.PickableOff()
            self.renderer.AddActor(label)

    def follow(self, camera: Any) -> None:
        """Turn the cube's camera to look at the cube as ``camera`` looks at the scene."""
        position = np.asarray(camera.GetPosition(), dtype=np.float64)
        focal = np.asarray(camera.GetFocalPoint(), dtype=np.float64)
        direction = position - focal
        norm = float(np.linalg.norm(direction))
        if norm == 0.0:
            return
        own = self.renderer.GetActiveCamera()
        own.SetFocalPoint(0.0, 0.0, 0.0)
        own.SetPosition(*(direction / norm * CUBE_DISTANCE))
        own.SetViewUp(*camera.GetViewUp())
        own.OrthogonalizeViewUp()
        self.renderer.ResetCameraClippingRange()

    def contains(self, x: int, y: int) -> bool:
        """Whether display position (x, y) (VTK, origin bottom left) is in the cube's corner."""
        window = self.renderer.GetRenderWindow()
        if window is None:
            return False
        width, height = window.GetSize()
        x0, y0, x1, y1 = self.renderer.GetViewport()
        return x0 * width <= x <= x1 * width and y0 * height <= y <= y1 * height

    def region_at(self, x: int, y: int) -> int | None:
        """The index in ``REGIONS`` of the cube region at (x, y), or ``None``."""
        if not self.contains(x, y) or not self._picker.Pick(x, y, 0.0, self.renderer):
            return None
        cell = self._picker.GetCellId()
        return int(self._regions[cell]) if cell >= 0 else None

    def set_hovered(self, region: int | None) -> bool:
        """Light up one region (``None``: none). Returns whether anything changed."""
        if region == self.hovered:
            return False
        self.hovered = region
        self.mesh.cell_data["colours"] = _colours(region, self._regions)
        self.mesh.Modified()
        return True


def _line_actor_for(
    mesh: pv.PolyData, colour: tuple[float, float, float], width: float = 1.0
) -> vtkActor:
    mapper = vtkPolyDataMapper()
    mapper.SetInputData(mesh)
    mapper.ScalarVisibilityOff()
    actor = vtkActor()
    actor.SetMapper(mapper)
    prop = actor.GetProperty()
    prop.SetColor(*colour)
    prop.SetLineWidth(width)
    prop.LightingOff()
    return actor
