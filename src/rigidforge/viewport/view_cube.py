"""The view cube in the viewport's upper right corner (M2 task 19).

Click a face, edge or corner to turn the camera to that view; the cube turns with the
camera, and the part under the cursor lights up. Its look follows Fusion 360's ViewCube and
OpenCASCADE's ``AIS_ViewCube`` (used by the Mayo viewer): a small box, about 100 px, with
white sides, darker chamfered edges and corners that are pickable pieces of their own,
dark labels, and small x, y and z axes from one corner. Like Fusion's at rest, it is
translucent until the cursor is over it.

The box is a chamfered cube of half-size 1: each side is a square of half-size
``1 - CHAMFER``, each edge a strip between two sides and each corner a triangle, so the 26
pieces (6 sides, 12 edges, 8 corners) are each named by a direction with components in
{-1, 0, 1}. Clicking one looks at the scene from that side, keeping the camera's distance.

Z is up. Sides are named for a z-up robot: Front looks from -y, Right from +x, Top from +z.

``cube_mesh``, ``region_view``, ``label_transform`` and ``corner_viewport`` are plain numpy
and pyvista, tested without rendering; the rest runs on the main thread (VTK).
"""

from typing import Any

import numpy as np
import pyvista as pv
import vtkmodules.vtkRenderingFreeType  # noqa: F401  (text rendering for vtkTextActor3D)
from numpy.typing import NDArray
from vtkmodules.vtkRenderingCore import (
    vtkActor,
    vtkBillboardTextActor3D,
    vtkCellPicker,
    vtkPolyDataMapper,
    vtkRenderer,
    vtkTextActor3D,
)

type Direction = tuple[int, int, int]
type Rgb = tuple[float, float, float]

REGION = "region"
"""Cell data: the index of each triangle's piece in ``REGIONS``."""
CHAMFER = 0.22
"""How much of the half-size each edge and corner bevel takes."""
SIDE = 1.0 - CHAMFER
"""Half-size of each side's flat square."""
FACE_LABELS: dict[Direction, str] = {
    (0, 0, 1): "TOP",
    (0, 0, -1): "BOTTOM",
    (0, -1, 0): "FRONT",
    (0, 1, 0): "BACK",
    (1, 0, 0): "RIGHT",
    (-1, 0, 0): "LEFT",
}
SIDE_COLOUR = (238, 241, 245)
"""Sides: near white (``AIS_ViewCube``: white)."""
BEVEL_COLOUR = (150, 158, 170)
"""Edges and corners: grey (``AIS_ViewCube``: grey 30 %)."""
HOVER_COLOUR = (120, 200, 255)
OUTLINE_COLOUR: Rgb = (0.32, 0.36, 0.42)
LABEL_COLOUR: Rgb = (0.22, 0.25, 0.30)
AXIS_COLOURS: dict[str, Rgb] = {
    "x": (0.92, 0.26, 0.24),
    "y": (0.30, 0.78, 0.33),
    "z": (0.27, 0.50, 0.98),
}
REST_OPACITY = 0.7
"""The box while the cursor is elsewhere; fully opaque under it (as Fusion's inactive
opacity)."""
PIXELS = 130
"""Width and height of the cube's corner, in device-independent pixels (``AIS_ViewCube``
defaults to a 100 px cube)."""
MARGIN = 6
"""Gap to the viewport's top and right edges, in device-independent pixels."""
PARALLEL_SCALE = 1.85
"""Half the corner's height in cube units: the box (corner radius about 1.6) and its axes."""
LABEL_HEIGHT = 0.3
LABEL_FONT_SIZE = 48
"""Rasterised size of the labels; ``LABEL_HEIGHT`` scales them into cube units."""
AXIS_LENGTH = 2.2
"""In cube units, from ``AXIS_ORIGIN``."""
AXIS_PADDING = 0.14
"""The axes start this far outside the (-1, -1, -1) corner, so they run beside the box's
edges rather than on them (``AIS_ViewCube``: axes padding)."""


def _regions() -> tuple[Direction, ...]:
    out: list[Direction] = []
    for x in (-1, 0, 1):
        for y in (-1, 0, 1):
            for z in (-1, 0, 1):
                if (x, y, z) != (0, 0, 0):
                    out.append((x, y, z))
    return tuple(out)


REGIONS: tuple[Direction, ...] = _regions()
"""The 26 directions: 6 sides, 12 edges and 8 corners."""


def region_kind(direction: Direction) -> str:
    """``"face"``, ``"edge"`` or ``"corner"``."""
    return {1: "face", 2: "edge", 3: "corner"}[sum(1 for c in direction if c)]


def _vertex(direction: NDArray[np.float64]) -> NDArray[np.float64]:
    """A corner of a side's square: 1 along the side's axis, ``SIDE`` along the others
    (``direction`` has one component of magnitude 2 marking the side, the others +-1)."""
    return np.where(np.abs(direction) > 1.5, np.sign(direction), np.sign(direction) * SIDE)


def cube_mesh() -> pv.PolyData:
    """The chamfered box: sides (two triangles each), edge strips (two each) and corner
    triangles, wound outward, with the ``REGION`` cell array."""
    index = {d: i for i, d in enumerate(REGIONS)}
    polygons: list[tuple[list[NDArray[np.float64]], Direction]] = []
    for direction in REGIONS:
        d = np.asarray(direction, dtype=np.float64)
        axes = [i for i in range(3) if direction[i]]
        if len(axes) == 1:  # a side: its square
            (a,) = axes
            others = [i for i in range(3) if i != a]
            square = []
            for s, t in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                p = np.zeros(3)
                p[a] = 2 * d[a]
                p[others[0]], p[others[1]] = s, t
                square.append(_vertex(p))
            polygons.append((square, direction))
        elif len(axes) == 2:  # an edge: the strip between two sides' squares
            a, b = axes
            (free,) = [i for i in range(3) if i not in axes]
            strip = []
            for side, t in ((a, -1), (b, -1), (b, 1), (a, 1)):
                p = d.copy()
                p[side] *= 2
                p[free] = t
                strip.append(_vertex(p))
            polygons.append((strip, direction))
        else:  # a corner: the triangle between three sides' squares
            corner = []
            for side in range(3):
                p = d.copy()
                p[side] *= 2
                corner.append(_vertex(p))
            polygons.append((corner, direction))
    points: list[NDArray[np.float64]] = []
    faces: list[int] = []
    regions: list[int] = []
    for corners, direction in polygons:
        centre = np.mean(corners, axis=0)
        normal = np.cross(corners[1] - corners[0], corners[2] - corners[0])
        if np.dot(normal, centre) < 0:
            corners = corners[::-1]
        base = len(points)
        points.extend(corners)
        for k in range(1, len(corners) - 1):
            faces.extend((3, base, base + k, base + k + 1))
            regions.append(index[direction])
    mesh = pv.PolyData(np.array(points), np.array(faces))
    mesh.cell_data[REGION] = np.array(regions, dtype=np.int32)
    return mesh


def _outline(normal: Direction) -> pv.PolyData:
    """A thin line around one side's square, where it meets the bevels."""
    a = int(np.flatnonzero(normal)[0])
    others = [i for i in range(3) if i != a]
    points = []
    for s, t in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
        p = np.zeros(3)
        p[a] = normal[a] * 1.001
        p[others[0]], p[others[1]] = s * SIDE, t * SIDE
        points.append(p)
    return pv.PolyData(np.array(points), lines=np.array([5, 0, 1, 2, 3, 0]))


def region_view(direction: Direction) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """(unit vector from the focal point to the camera, view-up) for looking at the scene
    from ``direction``: z up, except straight down or up, where +y is up on screen."""
    d = np.asarray(direction, dtype=np.float64)
    d /= np.linalg.norm(d)
    top = direction[0] == direction[1] == 0
    up = np.array([0.0, 1.0, 0.0]) if top else np.array([0.0, 0.0, 1.0])
    return d, up


def label_transform(normal: Direction) -> NDArray[np.float64]:
    """4x4 placing text (x right, y up, in the xy plane) on a side, read from outside: up is
    z on the sides and +y on the top and bottom, as in ``region_view``."""
    n = np.asarray(normal, dtype=np.float64)
    up = np.array([0.0, 1.0, 0.0]) if abs(n[2]) > 0.5 else np.array([0.0, 0.0, 1.0])
    right = np.cross(up, n)
    matrix = np.eye(4)
    matrix[:3, 0], matrix[:3, 1], matrix[:3, 2] = right, up, n
    matrix[:3, 3] = n * 1.003
    return matrix


def corner_viewport(
    window_width: int, window_height: int, scale: float = 1.0
) -> tuple[float, float, float, float]:
    """Normalised (x0, y0, x1, y1) of the cube's corner: ``PIXELS`` square (times the
    device ``scale``), ``MARGIN`` from the top right, never more than half the window."""
    w, h = max(window_width, 1), max(window_height, 1)
    size = min(PIXELS * scale, w / 2, h / 2)
    margin = MARGIN * scale
    x1, y1 = 1.0 - margin / w, 1.0 - margin / h
    return (x1 - size / w, y1 - size / h, x1, y1)


def _colours(hover: int | None, regions: NDArray[np.int32]) -> NDArray[np.uint8]:
    table = np.array(
        [
            HOVER_COLOUR
            if i == hover
            else (SIDE_COLOUR if region_kind(d) == "face" else BEVEL_COLOUR)
            for i, d in enumerate(REGIONS)
        ],
        dtype=np.uint8,
    )
    return table[regions]


def _lines_actor(mesh: pv.PolyData, colour: Rgb, width: float) -> vtkActor:
    mapper = vtkPolyDataMapper()
    mapper.SetInputData(mesh)
    mapper.ScalarVisibilityOff()
    actor = vtkActor()
    actor.SetMapper(mapper)
    actor.PickableOff()
    prop = actor.GetProperty()
    prop.SetColor(*colour)
    prop.SetLineWidth(width)
    prop.LightingOff()
    return actor


class ViewCube:
    """The cube's renderer, in its own layer over the viewport's upper right corner."""

    def __init__(self, layer: int) -> None:
        self.renderer = vtkRenderer()
        self.renderer.SetLayer(layer)
        self.renderer.InteractiveOff()
        self.scale = 1.0
        """Device pixels per device-independent pixel (HiDPI)."""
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
        prop = self.actor.GetProperty()
        prop.SetAmbient(0.55)
        prop.SetDiffuse(0.5)
        prop.SetSpecular(0.0)
        prop.SetOpacity(REST_OPACITY)
        prop.BackfaceCullingOn()  # a convex box: translucent without sorting
        self.renderer.AddActor(self.actor)
        self.labels: dict[str, vtkTextActor3D] = {}
        self._side_decor: list[tuple[NDArray[np.float64], list[Any]]] = []
        """Each side's outward normal with its label and outline, hidden while it faces
        away, so they never show through the translucent box."""
        for normal, text in FACE_LABELS.items():
            label = self._label(text, normal)
            outline = _lines_actor(_outline(normal), OUTLINE_COLOUR, 1.0)
            self.labels[text] = label
            for actor in (outline, label):
                self.renderer.AddActor(actor)
            self._side_decor.append((np.asarray(normal, dtype=np.float64), [outline, label]))
        self._add_axes()
        self.hovered: int | None = None
        self._picker = vtkCellPicker()
        self._picker.SetTolerance(0.0)
        self._picker.PickFromListOn()
        self._picker.AddPickList(self.actor)
        camera = self.renderer.GetActiveCamera()
        camera.ParallelProjectionOn()
        camera.SetParallelScale(PARALLEL_SCALE)

    @staticmethod
    def _label(text: str, normal: Direction) -> vtkTextActor3D:
        label = vtkTextActor3D()
        label.SetInput(text)
        prop = label.GetTextProperty()
        prop.SetFontSize(LABEL_FONT_SIZE)
        prop.SetFontFamilyToArial()
        prop.BoldOn()
        prop.SetColor(*LABEL_COLOUR)
        prop.SetJustificationToCentered()
        prop.SetVerticalJustificationToCentered()
        box = [0, 0, 0, 0]
        label.GetBoundingBox(box)
        width, height = max(box[1] - box[0], 1), max(box[3] - box[2], 1)
        scale = min(LABEL_HEIGHT / height, 2 * SIDE * 0.86 / width)
        matrix = label_transform(normal) @ np.diag([scale, scale, scale, 1.0])
        label.SetUserMatrix(pv.vtkmatrix_from_array(matrix))
        label.PickableOff()
        return label

    def _add_axes(self) -> None:
        corner = np.full(3, -1.0 - AXIS_PADDING)
        for i, axis in enumerate("xyz"):
            end = corner.copy()
            end[i] += AXIS_LENGTH
            self.renderer.AddActor(_lines_actor(pv.Line(corner, end), AXIS_COLOURS[axis], 2.0))
            label = vtkBillboardTextActor3D()
            label.SetInput(axis.upper())
            label.SetPosition(*(end + (end - corner) * 0.07))
            prop = label.GetTextProperty()
            prop.SetColor(*AXIS_COLOURS[axis])
            prop.SetFontSize(12)
            prop.BoldOn()
            prop.SetJustificationToCentered()
            prop.SetVerticalJustificationToCentered()
            label.PickableOff()
            self.renderer.AddActor(label)

    def place(self, window_width: int, window_height: int) -> None:
        """Keep the corner ``PIXELS`` square at the top right of a window this size."""
        self.renderer.SetViewport(*corner_viewport(window_width, window_height, self.scale))

    def follow(self, camera: Any) -> None:
        """Turn the cube's camera to look at the cube as ``camera`` looks at the scene."""
        window = self.renderer.GetRenderWindow()
        if window is not None:
            self.place(*window.GetSize())
        position = np.asarray(camera.GetPosition(), dtype=np.float64)
        focal = np.asarray(camera.GetFocalPoint(), dtype=np.float64)
        direction = position - focal
        norm = float(np.linalg.norm(direction))
        if norm == 0.0:
            return
        own = self.renderer.GetActiveCamera()
        own.SetFocalPoint(0.0, 0.0, 0.0)
        own.SetPosition(*(direction / norm * 6.0))
        own.SetViewUp(*camera.GetViewUp())
        own.OrthogonalizeViewUp()
        towards = direction / norm
        for normal, actors in self._side_decor:
            facing = float(np.dot(normal, towards)) > 1e-3
            for actor in actors:
                actor.SetVisibility(facing)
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
        """The index in ``REGIONS`` of the piece at (x, y), or ``None``."""
        if not self.contains(x, y) or not self._picker.Pick(x, y, 0.0, self.renderer):
            return None
        cell = self._picker.GetCellId()
        return int(self._regions[cell]) if cell >= 0 else None

    def set_hovered(self, region: int | None) -> bool:
        """Light up one piece (``None``: none) and make the box opaque while the cursor is on
        it. Returns whether anything changed."""
        if region == self.hovered:
            return False
        self.hovered = region
        self.mesh.cell_data["colours"] = _colours(region, self._regions)
        self.mesh.Modified()
        self.actor.GetProperty().SetOpacity(REST_OPACITY if region is None else 1.0)
        return True
