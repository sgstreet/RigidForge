"""The 3D viewport: a pyvistaqt ``QtInteractor`` showing one actor per part (M2 tasks 3 and 4).

``sync(displays)`` makes the scene match the model: one actor per part, keyed by part UUID,
with the part's world transform as ``user_matrix``. Parts with the same geometry share one
``pv.PolyData`` (keyed by ``PartDisplay.mesh_key``), so instancing costs no extra memory.

Every part has its B-Rep face edges drawn (``face_edge_lines``), light on dark parts and
dark on light ones, and a headlight sits at the camera (M2 task 16).

Selection: ``highlight(ids)`` tints the selected parts toward cyan and outlines them (face
edges in cyan plus a ``vtkPolyDataSilhouette`` that follows the camera). A left click
without dragging picks under the cursor (``vtkCellPicker``) and emits
``clicked(Pick or None, additive)``, where ``additive`` is true with Ctrl held. A ``Pick``
names the part, the B-Rep face (from the picked triangle's ``face_id`` cell data) and the
world point. The main window maps that onto the shared ``SelectionModel`` and calls
``show_face`` to overlay the picked face, with its axis or normal drawn from the face
description (task 5).

Everything here runs on the main thread. Meshes arrive from worker processes as numpy
arrays (``rigidforge.jobs.LoadedStep``).
"""

import math
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import numpy as np
import pyvista as pv
import vtkmodules.vtkRenderingFreeType  # noqa: F401  (text rendering for the length labels)
from numpy.typing import NDArray
from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QVBoxLayout, QWidget
from pyvistaqt import QtInteractor
from vtkmodules.vtkCommonCore import vtkLogger
from vtkmodules.vtkFiltersHybrid import vtkPolyDataSilhouette
from vtkmodules.vtkRenderingCore import (
    vtkActor,
    vtkBillboardTextActor3D,
    vtkCellPicker,
    vtkCoordinate,
    vtkPolyDataMapper,
    vtkRenderer,
)

from rigidforge.app.theme import (
    AXIS_COLOUR,
    COLLISION_COLOUR,
    COLLISION_OPACITY,
    DEFAULT_PART_COLOUR,
    FACE_COLOUR,
    HINT_TEXT_COLOUR,
    HOVER_EDGE_COLOUR,
    JOINT_AXIS_COLOUR,
    JOINT_LENGTH_COLOUR,
    JOINT_ORIGIN_COLOUR,
    LINK_ORIGIN_COLOUR,
    LOOP_COLOUR,
    MASS_COM_COLOUR,
    MASS_ELLIPSOID_COLOUR,
    SELECTED_MARKER_COLOUR,
    SILHOUETTE_WIDTH,
    SNAP_ACTIVE_COLOUR,
    SNAP_POINT_COLOUR,
    VIEWPORT_BOTTOM,
    VIEWPORT_TOP,
    ViewOptions,
    edge_colour,
    selected_tint,
)
from rigidforge.core.colour import linear_to_srgb
from rigidforge.importers.faces import AXIAL, FaceInfo, SurfaceKind
from rigidforge.viewport.scene import (
    FACE_ID,
    JointDisplay,
    PartDisplay,
    edge_polydata,
    face_edge_lines,
    face_mesh_polydata,
)
from rigidforge.viewport.view_cube import REGIONS, ViewCube, region_kind, region_view

EMPTY_HINT = "Import a STEP file (Ctrl+I) or open a project (Ctrl+O) to start"
"""The default hint while nothing is drawn; the window may set another (``set_hint``)."""
_HINT_NAME = "empty_hint"
_CAMERA_KEYS = ("position", "focal_point", "view_up")
DEFAULT_VIEW = (-1.0, -1.0, 1.0)
"""From the camera toward the scene's centre it looks along (1, 1, -1): isometric from the
-x, -y side, so +x points to the upper right, +y to the upper left and +z up (M2 task 18)."""
TURNTABLE_MARGIN_DEG = 5.0
"""The turntable stops this far short of looking straight down or up. VTK resets the view-up
on its own (with a warning) when the view is within about 2.6 degrees of it."""
_VTKIS_ROTATE = 1
"""``vtkInteractorStyle`` state while rotating."""
CLICK_SLOP_PX = 3
"""A press and release closer than this is a click (select), not a drag (rotate)."""
PICK_TOLERANCE = 0.0
"""Exact cell picks: the picker's tolerance (a fraction of the window diagonal, in world
units) accepted triangles far from the ray on millimetre-sized meshes in metres, so a click
on empty space picked a part (M4 task 9). Origin spheres have their own screen-space slop."""
ORIGIN_PICK_SLOP_PX = 8
"""A click this many pixels outside a joint or link origin's sphere still picks it."""
_FACE_NAME = "picked_face"
SNAP_PICK_PX = 12
"""The cursor this near a snap point (on screen) chooses it."""
HOVER_DELAY_MS = 15
"""Mouse moves are picked at most this often while hovering is on."""


@dataclass(frozen=True)
class MassMark:
    """A link's centre of mass and equivalent inertia ellipsoid, in world coordinates."""

    com: tuple[float, float, float]
    radii: tuple[float, float, float]
    """Semi-axes (m) along the columns of ``axes``."""
    axes: NDArray[np.float64]
    """3x3 rotation, world from the ellipsoid's principal frame."""


@dataclass(frozen=True)
class Hover:
    """What the cursor is over while hovering is on: a ``Pick``, an ``OriginPick`` or
    ``None``, and the display position (VTK convention, origin bottom left)."""

    pick: "Pick | OriginPick | None"
    x: int
    y: int


@dataclass(frozen=True)
class OriginPick:
    """A click on a joint origin's sphere, or on a link origin's sphere (``link`` true; the
    id is then the link's)."""

    origin_id: UUID
    link: bool = False


@dataclass(frozen=True)
class Pick:
    """What a click hit: a part, one of its B-Rep faces, and the world point."""

    part_id: UUID
    face_id: int
    point: tuple[float, float, float]


@contextmanager
def vtk_errors_only() -> Iterator[None]:
    """Show only VTK errors on stderr inside the block, then restore the previous level."""
    previous = vtkLogger.GetCurrentVerbosityCutoff()
    vtkLogger.SetStderrVerbosity(vtkLogger.VERBOSITY_ERROR)
    try:
        yield
    finally:
        vtkLogger.SetStderrVerbosity(vtkLogger.ConvertToVerbosity(previous))


class _Interactor(QtInteractor):
    """``QtInteractor`` that hides VTK's colour-buffer warnings at context creation.

    Qt owns the default framebuffer of a ``QOpenGLWidget``, so VTK's query of its colour
    bits fails with GL_INVALID_OPERATION and logs four harmless "Failed to get <colour>
    buffer size (1282)" warnings (design doc section 6, item 11). Only this one call is
    quietened; VTK warnings at any other time still reach stderr.
    """

    def initializeGL(self) -> None:
        with vtk_errors_only():
            super().initializeGL()


@dataclass
class PartView:
    """One part in the scene."""

    part_id: UUID
    name: str
    mesh_key: str
    colour: tuple[float, float, float]
    """Display (sRGB) colour when not selected."""
    actor: Any
    edges: vtkActor
    """The part's face edges (not pickable), placed like the part."""
    silhouette: vtkActor | None = None
    """The outline drawn while the part is selected."""


def _address(actor: Any) -> str:
    return actor.GetAddressAsString("vtkActor")


def _line_actor(
    lines: pv.PolyData | None,
    colour: tuple[float, float, float],
    width: float,
    offset: float,
    mapper: vtkPolyDataMapper | None = None,
) -> vtkActor:
    """An unlit, unpickable line actor, pulled toward the camera by ``offset`` so it draws
    over the surface it lies on."""
    if mapper is None:
        mapper = vtkPolyDataMapper()
        mapper.SetInputData(lines)
    mapper.ScalarVisibilityOff()
    mapper.SetResolveCoincidentTopologyToPolygonOffset()
    mapper.SetRelativeCoincidentTopologyLineOffsetParameters(offset, offset)
    actor = vtkActor()
    actor.SetMapper(mapper)
    actor.PickableOff()
    prop = actor.GetProperty()
    prop.SetColor(*colour)
    prop.SetLineWidth(width)
    prop.LightingOff()
    return actor


def _clamped_elevation(camera: Any, elevation: float) -> float:
    """``elevation`` (deg) cut short so the view stays ``TURNTABLE_MARGIN_DEG`` from z."""
    direction = np.subtract(camera.GetFocalPoint(), camera.GetPosition())
    direction /= max(float(np.linalg.norm(direction)), 1e-300)
    # angle from straight down (0) to straight up (180), measured from the view-up z
    angle = math.degrees(math.acos(max(-1.0, min(1.0, float(-direction[2])))))
    low, high = TURNTABLE_MARGIN_DEG, 180.0 - TURNTABLE_MARGIN_DEG
    # Elevation(+e) raises the camera, which turns the view toward straight down.
    return max(angle - high, min(angle - low, elevation))


def _place(view: "PartView", transform: NDArray[np.float64]) -> None:
    """Set a part's transform on its surface, edge and outline actors (one shared matrix)."""
    view.actor.user_matrix = np.asarray(transform, dtype=np.float64)
    matrix = view.actor.GetUserMatrix()
    view.edges.SetUserMatrix(matrix)
    if view.silhouette is not None:
        view.silhouette.SetUserMatrix(matrix)


class Viewport(QWidget):
    """Hosts the VTK render window. Call ``close_viewport`` before the widget is destroyed."""

    clicked = Signal(object, bool)
    """(``Pick``, ``OriginPick`` or ``None`` for empty space; True if Ctrl was held)."""
    context_requested = Signal(object)
    """A right click without dragging (a right drag zooms): the ``Pick``, ``OriginPick`` or
    ``None`` under the cursor, for a context menu at the cursor (M2 task 23)."""
    hovered = Signal(object)
    """A ``Hover``, while ``set_hover_enabled(True)``, as the mouse moves."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("viewport")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.plotter = _Interactor(self)
        layout.addWidget(self.plotter)
        self.plotter.set_background(VIEWPORT_BOTTOM, top=VIEWPORT_TOP)
        self.plotter.view_vector(DEFAULT_VIEW, viewup=(0.0, 0.0, 1.0), render=False)
        self.options = ViewOptions()
        self.headlight = pv.Light(
            light_type="headlight", intensity=self.options.headlight_intensity
        )
        self.plotter.add_light(self.headlight)
        self.plotter.enable_trackball_style()
        self._rotate_style = "trackball"
        self._face_ortho = False
        self._style_observers: list[int] = []
        self._quiet_style()
        self.parts: dict[UUID, PartView] = {}
        self._meshes: dict[str, pv.PolyData] = {}
        self._edge_meshes: dict[str, pv.PolyData] = {}
        self._by_actor: dict[str, UUID] = {}
        self._highlighted: frozenset[UUID] = frozenset()
        self._visible: frozenset[UUID] | None = None
        """Parts to show, or ``None`` for all."""
        self.origin_spheres: dict[UUID, vtkActor] = {}
        """Each joint origin's sphere (pickable), in the overlay layer."""
        self._origin_triads: vtkActor | None = None
        self._show_joint_origins = True
        self._origin_frames: dict[UUID, NDArray[np.float64]] = {}
        self._selected_origins: frozenset[UUID] = frozenset()
        self.picked_origins: frozenset[UUID] = frozenset()
        """Joint and link origins picked as a joint's sides (Ctrl+J): drawn larger, in the
        picked-face colour, until the joint is made or cancelled."""
        self._picker = vtkCellPicker()
        self._picker.SetTolerance(PICK_TOLERANCE)
        self._press: tuple[int, int] | None = None
        self.shown_face: tuple[UUID, int] | None = None
        # Axis lines and normal arrows draw in a second layer on top of the parts, so the
        # axis of a small bore stays visible through the solid around it.
        self._overlay = vtkRenderer()
        self._overlay.SetLayer(1)
        self._overlay.InteractiveOff()
        self._overlay.SetActiveCamera(self.plotter.renderer.GetActiveCamera())
        # A third layer, drawn last: joint motion axes, so the white axis line always shows
        # over the triad it runs through (it coincides with z for the default mate axis).
        self._axis_layer = vtkRenderer()
        self._axis_layer.SetLayer(2)
        self._axis_layer.InteractiveOff()
        self._axis_layer.SetActiveCamera(self.plotter.renderer.GetActiveCamera())
        render_window = self.plotter.render_window
        # The view cube (task 19), drawn last in its corner; it stands in for the axes.
        self.view_cube = ViewCube(layer=3)
        self.view_cube.scale = float(self.devicePixelRatioF())
        render_window.SetNumberOfLayers(max(4, render_window.GetNumberOfLayers()))
        render_window.AddRenderer(self._overlay)
        render_window.AddRenderer(self._axis_layer)
        render_window.AddRenderer(self.view_cube.renderer)
        self.plotter.renderer.AddObserver(
            "StartEvent",
            lambda *_: self.view_cube.follow(self.plotter.renderer.GetActiveCamera()),
        )
        self._aid: vtkActor | None = None
        self.joints: dict[UUID, vtkActor] = {}
        """Each joint's frame triad (x red, y green, z blue), in the overlay layer."""
        self.joint_axes: dict[UUID, vtkActor] = {}
        """Each moving joint's white motion axis line, in the top layer."""
        self._show_origins = False
        self._always_links: frozenset[UUID] = frozenset()
        """Links whose origin is drawn even with link origins hidden (``set_always_links``)."""
        self._link_frames: dict[UUID, NDArray[np.float64]] = {}
        self._selected_links: frozenset[UUID] = frozenset()
        self._origin_actors: list[vtkActor] = []
        self.link_spheres: dict[UUID, vtkActor] = {}
        self.loop_actors: list[Any] = []
        """Lines between each loop constraint's two frames (M3 task 8), in the overlay."""
        self.collision_actors: dict[UUID, Any] = {}
        """Each shown part's collision hull or pieces, see-through (M3 task 4)."""
        self._show_collision = False
        self._collision: dict[UUID, list[tuple[NDArray[np.float64], NDArray[np.int64]]]] = {}
        """Each shown link origin's sphere (pickable, like a joint origin's)."""
        self.origin_count = 0
        """How many link origin triads are drawn (for tests)."""
        self._joint_displays: list[JointDisplay] = []
        self._joint_highlight: frozenset[UUID] = frozenset()
        self.plotter.iren.add_observer("LeftButtonPressEvent", self._on_left_press)
        self.plotter.iren.add_observer("LeftButtonReleaseEvent", self._on_left_release)
        self.plotter.iren.add_observer("MouseMoveEvent", self._on_mouse_move)
        self.plotter.iren.add_observer("RightButtonPressEvent", self._on_right_press)
        self.plotter.iren.add_observer("RightButtonReleaseEvent", self._on_right_release)
        self._right_press: tuple[int, int] | None = None
        self._hover_enabled = False
        self._hover_at: tuple[int, int] | None = None
        self._hover_timer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.setInterval(HOVER_DELAY_MS)
        self._hover_timer.timeout.connect(self._emit_hover)
        self.hover_edges: vtkActor | None = None
        """The outline of the face under the cursor (main layer, drawn over its face)."""
        self.mass_actors: list[vtkActor] = []
        """Inertia ellipsoids (main layer, translucent) and CoM markers (overlay)."""
        self.length_actors: list[Any] = []
        """Lines between joint frames and their length labels (overlay; issue 17)."""
        self.length_labels: list[str] = []
        """The labels drawn, for tests (the view cannot be read back headless)."""
        self.snap_actors: list[vtkActor] = []
        """Snap point dots (overlay layer); the active one larger, in its own colour."""
        self.hint = EMPTY_HINT
        """The line shown at the top while no part is drawn, or ``None`` for none."""
        self._show_hint(True)

    # -- scene ---------------------------------------------------------------------------

    def sync(self, displays: Sequence[PartDisplay]) -> None:
        """Make the scene show exactly these parts, adding, moving and removing actors."""
        wanted = {d.part_id: d for d in displays}
        for part_id in [
            pid
            for pid, view in self.parts.items()
            if pid not in wanted or wanted[pid].mesh_key != view.mesh_key
        ]:
            self._remove(part_id)
        for display in displays:
            view = self.parts.get(display.part_id)
            if view is None:
                self._add(display)
            else:
                view.name = display.name
                _place(view, display.transform)
        self._follow_parts()
        used = {view.mesh_key for view in self.parts.values()}
        for key in [k for k in self._meshes if k not in used]:
            del self._meshes[key]
            self._edge_meshes.pop(key, None)
        self._highlighted &= frozenset(self.parts)
        self._apply_visibility()
        if self.shown_face is not None and self.shown_face[0] not in wanted:
            self.clear_face(render=False)
        self._apply_colours()
        self._show_hint(not self.parts)
        self.plotter.render()

    def _add(self, display: PartDisplay) -> None:
        mesh = self._meshes.get(display.mesh_key)
        if mesh is None:
            mesh = self._meshes[display.mesh_key] = face_mesh_polydata(display.mesh)
        colour = linear_to_srgb(display.colour) if display.colour else DEFAULT_PART_COLOUR
        # A pyvista Actor added straight to the renderer: ``plotter.add_mesh`` rebuilt
        # pyvista's table of named actors on every call, so adding n parts cost O(n^2)
        # (0.2 s of a 0.7 s project open; M2 task 25). The mesh is shared between copies
        # of one geometry; its normals are already there, so Phong interpolation smooths
        # it without pyvista's per-actor copy (``smooth_shading``).
        mapper = pv.DataSetMapper(mesh)
        mapper.scalar_visibility = False
        actor = pv.Actor(mapper=mapper)
        prop = actor.prop
        prop.color = colour
        prop.specular = 0.3
        prop.specular_power = 20.0
        prop.interpolation = "phong"
        self.plotter.renderer.AddActor(actor)
        edge_mesh = self._edge_meshes.get(display.mesh_key)
        if edge_mesh is None:
            lines = display.edges if display.edges is not None else face_edge_lines(display.mesh)
            edge_mesh = self._edge_meshes[display.mesh_key] = edge_polydata(
                display.mesh.points, lines
            )
        edges = _line_actor(edge_mesh, edge_colour(colour), self.options.edge_width, offset=-2.0)
        self.plotter.renderer.AddActor(edges)
        view = PartView(display.part_id, display.name, display.mesh_key, colour, actor, edges)
        _place(view, display.transform)
        self.parts[display.part_id] = view
        self._by_actor[_address(actor)] = display.part_id

    def _remove(self, part_id: UUID) -> None:
        view = self.parts.pop(part_id)
        self._by_actor.pop(_address(view.actor), None)
        self.plotter.renderer.RemoveActor(view.actor)
        self.plotter.renderer.RemoveActor(view.edges)
        if view.silhouette is not None:
            self.plotter.renderer.RemoveActor(view.silhouette)

    def clear(self) -> None:
        self.sync(())

    def part_at_actor(self, actor: Any) -> PartView | None:
        part_id = self._by_actor.get(_address(actor)) if actor is not None else None
        return self.parts.get(part_id) if part_id is not None else None

    # -- link origins --------------------------------------------------------------------

    @property
    def show_link_origins(self) -> bool:
        return self._show_origins

    def set_show_link_origins(self, show: bool) -> None:
        """Draw a small triad at each link's frame (given by ``set_link_origins``)."""
        self._show_origins = show
        self._update_origins()
        self.plotter.render()

    def set_always_links(self, links: Iterable[UUID]) -> None:
        """Draw these links' origins even while link origins are hidden: empty links while a
        joint is being made, since their origin is their only pickable side (issue 16)."""
        self._always_links = frozenset(links)
        self._update_origins()
        self.plotter.render()

    def set_link_origins(
        self, frames: Mapping[UUID, NDArray[np.float64]], selected: Iterable[UUID] = ()
    ) -> None:
        """The link frames to mark (visible links only) and which are selected (thicker)."""
        self._link_frames = {k: np.asarray(v, dtype=np.float64) for k, v in frames.items()}
        self._selected_links = frozenset(selected)
        self._update_origins()
        self.plotter.render()

    def _update_origins(self) -> None:
        for actor in self._origin_actors:
            self._overlay.RemoveActor(actor)
        for actor in self.link_spheres.values():
            self._overlay.RemoveActor(actor)
        self._origin_actors = []
        self.link_spheres = {}
        self.origin_count = 0
        shown = (
            self._link_frames
            if self._show_origins
            else {k: v for k, v in self._link_frames.items() if k in self._always_links}
        )
        if not shown:
            return
        scene = self._scene_size()
        size = max(0.05 * scene, 1e-3)
        for link_id, frame in shown.items():
            colour = (
                SELECTED_MARKER_COLOUR if link_id in self._selected_links else LINK_ORIGIN_COLOUR
            )
            actor = self._origin_sphere(link_id, frame, colour)
            self._overlay.AddActor(actor)
            self.link_spheres[link_id] = actor
        groups: dict[bool, list[NDArray[np.float64]]] = {False: [], True: []}
        for link_id, frame in shown.items():
            groups[link_id in self._selected_links].append(frame)
        for selected, frames in groups.items():
            if frames:
                actor = _triads(frames, size, width=4.0 if selected else 2.0)
                self._overlay.AddActor(actor)
                self._origin_actors.append(actor)
                self.origin_count += len(frames)

    # -- loop constraints (M3 task 8) ---------------------------------------------------

    def set_joint_lengths(
        self, marks: Sequence[tuple[Sequence[float], Sequence[float], str]]
    ) -> None:
        """Draw a line between each pair of joint frame origins (world points), labelled at
        its middle with ``label``, on top of the geometry (issue 17). Empty clears them."""
        for actor in self.length_actors:
            self._overlay.RemoveActor(actor)
        self.length_actors = []
        self.length_labels = []
        for start, end, text in marks:
            points = np.array([start, end], dtype=np.float64)
            line = _lines_actor_between(points, JOINT_LENGTH_COLOUR, 2.0)
            self._overlay.AddActor(line)
            self.length_actors.append(line)
            label = vtkBillboardTextActor3D()
            label.SetInput(text)
            label.SetPosition(*points.mean(axis=0))
            prop = label.GetTextProperty()
            prop.SetColor(*JOINT_LENGTH_COLOUR)
            prop.SetFontSize(13)
            prop.BoldOn()
            prop.ShadowOn()
            prop.SetJustificationToCentered()
            prop.SetVerticalJustificationToBottom()
            label.PickableOff()
            self._overlay.AddActor(label)
            self.length_actors.append(label)
            self.length_labels.append(text)
        self.plotter.render()

    def set_loops(
        self, ends: Sequence[tuple[NDArray[np.float64], NDArray[np.float64], bool]]
    ) -> None:
        """Draw a line between each loop constraint's two frame origins (world points), with a
        dot at each end; selected ones thicker. A closed loop shows only its dot."""
        for actor in self.loop_actors:
            self._overlay.RemoveActor(actor)
        self.loop_actors = []
        size = max(0.006 * self._scene_size(), 1e-4)
        for a, b, selected in ends:
            points = np.array([a, b], dtype=np.float64)
            line = _lines_actor_between(points, LOOP_COLOUR, 4.0 if selected else 2.0)
            self._overlay.AddActor(line)
            self.loop_actors.append(line)
            for centre in points:
                dot = _sphere(centre, size * (1.5 if selected else 1.0), LOOP_COLOUR)
                dot.PickableOff()
                self._overlay.AddActor(dot)
                self.loop_actors.append(dot)
        self.plotter.render()

    # -- collision shapes (M3 task 4) ---------------------------------------------------

    @property
    def show_collision_shapes(self) -> bool:
        return self._show_collision

    def set_show_collision_shapes(self, show: bool) -> None:
        """Draw each part's computed hull or pieces see-through over it."""
        self._show_collision = show
        self._update_collision()
        self.plotter.render()

    def set_collision_shapes(
        self, pieces: Mapping[UUID, Sequence[tuple[NDArray[np.float64], NDArray[np.int64]]]]
    ) -> None:
        """Each part's hull or pieces (vertices and triangles in the part's frame)."""
        self._collision = {k: list(v) for k, v in pieces.items()}
        self._update_collision()
        self.plotter.render()

    def _update_collision(self) -> None:
        for actor in self.collision_actors.values():
            self.plotter.renderer.RemoveActor(actor)
        self.collision_actors = {}
        if not self._show_collision:
            return
        for part_id, pieces in self._collision.items():
            view = self.parts.get(part_id)
            if view is None or not pieces:
                continue
            meshes = [
                pv.PolyData(
                    vertices,
                    np.hstack([np.full((len(tris), 1), 3), tris]).astype(np.int64).ravel(),
                )
                for vertices, tris in pieces
            ]
            merged = meshes[0] if len(meshes) == 1 else pv.merge(meshes)
            mapper = vtkPolyDataMapper()
            mapper.SetInputData(merged)
            actor = vtkActor()
            actor.SetMapper(mapper)
            actor.PickableOff()
            prop = actor.GetProperty()
            prop.SetColor(*COLLISION_COLOUR)
            prop.SetOpacity(COLLISION_OPACITY)
            prop.EdgeVisibilityOn()
            prop.SetEdgeColor(*COLLISION_COLOUR)
            actor.SetUserMatrix(view.actor.GetUserMatrix())
            actor.SetVisibility(self.is_visible(part_id))
            self.plotter.renderer.AddActor(actor)
            self.collision_actors[part_id] = actor

    def _follow_parts(self) -> None:
        """Keep collision shapes on their parts after the parts moved or were hidden."""
        for part_id, actor in self.collision_actors.items():
            view = self.parts.get(part_id)
            if view is not None:
                actor.SetUserMatrix(view.actor.GetUserMatrix())
            actor.SetVisibility(self.is_visible(part_id))

    def set_visible(self, part_ids: Iterable[UUID] | None) -> None:
        """Show only these parts (``None``: all). Hidden parts cannot be picked."""
        self._visible = None if part_ids is None else frozenset(part_ids)
        self._apply_visibility()
        if self.shown_face is not None and not self.is_visible(self.shown_face[0]):
            self.clear_face(render=False)
        self.plotter.render()

    def is_visible(self, part_id: UUID) -> bool:
        return part_id in self.parts and (self._visible is None or part_id in self._visible)

    def _apply_visibility(self) -> None:
        for part_id, view in self.parts.items():
            shown = self.is_visible(part_id)
            view.actor.SetVisibility(shown)
            view.actor.SetPickable(shown)
            view.edges.SetVisibility(shown and self._edges_shown(part_id))
            if view.silhouette is not None:
                view.silhouette.SetVisibility(shown)
        self._follow_parts()

    def scene_bounds(self) -> NDArray[np.float64] | None:
        """(xmin, xmax, ymin, ymax, zmin, zmax) of the visible parts (all parts if none are
        visible), in metres, or ``None`` when there are no parts."""
        if not self.parts:
            return None
        views = [v for pid, v in self.parts.items() if self.is_visible(pid)] or list(
            self.parts.values()
        )
        bounds = np.array([part.actor.GetBounds() for part in views])
        return np.array(
            [
                bounds[:, 0].min(),
                bounds[:, 1].max(),
                bounds[:, 2].min(),
                bounds[:, 3].max(),
                bounds[:, 4].min(),
                bounds[:, 5].max(),
            ]
        )

    def set_hint(self, text: str | None) -> None:
        """Set the line shown while no part is drawn (for example while loading)."""
        if text == self.hint:
            return
        self.hint = text
        self._show_hint(not self.parts)
        self.plotter.render()

    def _show_hint(self, show: bool) -> None:
        self.plotter.remove_actor(_HINT_NAME, render=False)
        if show and self.hint:
            self.plotter.add_text(
                self.hint,
                position="upper_edge",
                font_size=11,
                color=HINT_TEXT_COLOUR,
                name=_HINT_NAME,
            )

    # -- joints --------------------------------------------------------------------------

    def sync_joints(self, displays: Sequence[JointDisplay]) -> None:
        """Draw a frame triad (x red, y green, z blue) and the motion axis (white) per joint.
        With the ``axis`` joint glyph option, only a selected joint's triad shows.

        Triads draw in the overlay layer, on top of the parts; motion axes draw in the layer
        above that, on top of the triads. Sized to 6 % of the scene.
        """
        for actor in self.joints.values():
            self._overlay.RemoveActor(actor)
        for actor in self.joint_axes.values():
            self._axis_layer.RemoveActor(actor)
        self.joints.clear()
        self.joint_axes.clear()
        self._joint_displays = list(displays)
        self._joint_highlight &= frozenset(d.joint_id for d in displays)
        bounds = self.scene_bounds()
        scene = float(np.linalg.norm(bounds[1::2] - bounds[0::2])) if bounds is not None else 0.1
        size = max(0.06 * scene, 1e-3)
        for display in displays:
            actor = _joint_triad(display, size)
            self._overlay.AddActor(actor)
            self.joints[display.joint_id] = actor
            axis = _joint_axis_line(display, size)
            if axis is not None:
                self._axis_layer.AddActor(axis)
                self.joint_axes[display.joint_id] = axis
        self._apply_joint_highlight()
        self.plotter.render()

    def highlight_joints(self, joint_ids: Iterable[UUID]) -> None:
        self._joint_highlight = frozenset(joint_ids) & frozenset(self.joints)
        self._apply_joint_highlight()
        self.plotter.render()

    @property
    def highlighted_joints(self) -> frozenset[UUID]:
        return self._joint_highlight

    def _apply_joint_highlight(self) -> None:
        """Selection widths, and which triads show (``ViewOptions.joint_glyph``)."""
        all_frames = self.options.joint_glyph == "frame_axis"
        for joint_id, actor in self.joints.items():
            selected = joint_id in self._joint_highlight
            actor.SetVisibility(all_frames or selected)
            actor.GetProperty().SetLineWidth(5.0 if selected else 2.5)
            actor.GetProperty().SetOpacity(1.0 if selected else 0.85)
            axis = self.joint_axes.get(joint_id)
            if axis is not None:
                axis.GetProperty().SetLineWidth(6.0 if selected else 3.5)

    # -- selection -----------------------------------------------------------------------

    def highlight(self, part_ids: Iterable[UUID]) -> None:
        """Show these parts as selected (ids that are not parts are ignored)."""
        self._highlighted = frozenset(part_ids) & frozenset(self.parts)
        self._apply_colours()
        self.plotter.render()

    @property
    def highlighted(self) -> frozenset[UUID]:
        return self._highlighted

    def set_options(self, options: ViewOptions) -> None:
        """Apply the user's viewport settings (edges, headlight, selection look)."""
        self.options = options
        self._apply_camera_options()
        self.headlight.intensity = options.headlight_intensity
        if options.headlight:
            self.headlight.switch_on()
        else:
            self.headlight.switch_off()
        self._apply_colours()
        self._apply_visibility()
        self._apply_joint_highlight()
        self.plotter.render()

    def _apply_camera_options(self) -> None:
        options = self.options
        if options.rotate_style != self._rotate_style:
            if options.rotate_style == "turntable":
                self.plotter.enable_terrain_style(mouse_wheel_zooms=True)
            else:
                self.plotter.enable_trackball_style()
            self._rotate_style = options.rotate_style
            self._quiet_style()
        if options.rotate_style == "turntable":
            self._upright()
        self._face_ortho = False
        self._set_parallel(options.projection == "orthographic")
        self.plotter.reset_camera_clipping_range()

    def _set_parallel(self, parallel: bool) -> None:
        """Switch the projection, keeping the height in view at the focal point: going
        orthographic sets the scale from the distance, going back moves the camera to the
        distance that shows what the (possibly zoomed) scale showed.

        Goes through pyvista's ``Camera.parallel_projection``, which keeps its own copy of
        the flag: calling VTK's ``SetParallelProjection`` directly would leave it stale."""
        camera = self.plotter.camera
        if bool(camera.parallel_projection) == parallel:
            return
        focal = np.asarray(camera.focal_point, dtype=np.float64)
        offset = np.asarray(camera.position, dtype=np.float64) - focal
        distance = float(np.linalg.norm(offset)) or 1.0
        half = math.tan(math.radians(camera.view_angle) / 2)
        if parallel:
            camera.parallel_scale = distance * half
        else:
            wanted = camera.parallel_scale / half
            camera.position = tuple(focal + offset / distance * wanted)
        camera.parallel_projection = parallel

    @property
    def face_ortho(self) -> bool:
        """Whether the view is orthographic because a view cube face was clicked."""
        return self._face_ortho

    @property
    def rotate_style(self) -> str:
        return self._rotate_style

    def _style(self) -> Any:
        return self.plotter.iren.get_interactor_style()

    def _quiet_style(self) -> None:
        """Switch off VTK's and pyvista's own viewport keys, and add the turntable limit.

        VTK's interactor styles act on single letters (r resets the camera, w and s switch
        wireframe and surface, p, f, 3, e, q, j, t), and pyvista adds its own (v, b, C,
        +, -, Up, Down). They bypass the window's actions and undo, and some fight its
        picking, so the viewport takes keys only through the window's shortcuts (M2 task
        18 follow-up, after a user report of a VTK view-up warning from r). A style with
        a CharEvent observer calls the observer instead of its own ``OnChar``. Called
        again after every style switch, since pyvista makes a new style object.
        """
        self.plotter.iren.clear_key_event_callbacks()
        style = self._style()
        style.AddObserver("CharEvent", lambda *_: None)
        if self._rotate_style == "turntable":
            style.AddObserver("MouseMoveEvent", self._turntable_move)
        # While a button is held the style swallows the interactor's mouse moves, so a
        # rotation is seen through the style's own InteractionEvent.
        style.AddObserver("InteractionEvent", self._on_interaction)

    def _turntable_move(self, style: Any, _event: str) -> None:
        """Turntable rotation (VTK's terrain style) that stops ``TURNTABLE_MARGIN_DEG`` short
        of looking straight down or up, where the camera's up (z) and its view direction
        meet and VTK resets the view-up on its own; panning and zooming are VTK's."""
        if style.GetState() != _VTKIS_ROTATE:
            style.OnMouseMove()
            return
        self._orbited()
        iren = self.plotter.iren.interactor
        x, y = iren.GetEventPosition()
        last_x, last_y = iren.GetLastEventPosition()
        width, height = self.plotter.render_window.GetSize()
        azimuth = -(x - last_x) / max(width, 1) * 180.0
        elevation = -(y - last_y) / max(height, 1) * 180.0
        if iren.GetShiftKey():  # one direction at a time, as in VTK
            if abs(x - last_x) >= abs(y - last_y):
                elevation = 0.0
            else:
                azimuth = 0.0
        camera = self.plotter.renderer.GetActiveCamera()
        camera.SetViewUp(0.0, 0.0, 1.0)  # orbit about the vertical
        camera.Azimuth(azimuth)
        camera.Elevation(_clamped_elevation(camera, elevation))
        self.plotter.renderer.ResetCameraClippingRange()
        self.plotter.render()

    def _upright(self) -> None:
        """Make the camera turntable-ready: z up, and not looking straight down or up."""
        camera = self.plotter.renderer.GetActiveCamera()
        direction = np.subtract(camera.GetFocalPoint(), camera.GetPosition())
        distance = float(np.linalg.norm(direction))
        if distance == 0.0:
            return
        direction /= distance
        limit = math.cos(math.radians(TURNTABLE_MARGIN_DEG))
        if abs(direction[2]) > limit:
            horizontal = direction[:2]
            norm = float(np.linalg.norm(horizontal))
            horizontal = horizontal / norm if norm > 1e-9 else np.array([0.0, 1.0])
            z = math.copysign(limit, direction[2])
            direction = np.array([*(horizontal * math.sqrt(1 - z * z)), z])
            camera.SetPosition(*(np.asarray(camera.GetFocalPoint()) - direction * distance))
        camera.SetViewUp(0.0, 0.0, 1.0)  # as VTK's terrain style keeps it: not orthogonal

    def _outlined(self) -> bool:
        return self.options.selection_style != "solid"

    def _edges_shown(self, part_id: UUID) -> bool:
        return self.options.show_edges or (part_id in self._highlighted and self._outlined())

    def _apply_colours(self) -> None:
        options = self.options
        for part_id, view in self.parts.items():
            selected = part_id in self._highlighted
            style = options.selection_style
            if not selected:
                surface = view.colour
            elif style == "tint_outline":
                surface = selected_tint(view.colour, options.selection_colour, options.tint)
            elif style == "outline":
                surface = view.colour
            else:
                surface = options.selection_colour
            view.actor.prop.color = surface
            outlined = selected and self._outlined()
            edges = view.edges.GetProperty()
            edges.SetColor(*(options.selection_colour if outlined else edge_colour(surface)))
            edges.SetLineWidth(options.edge_width + 1.0 if outlined else options.edge_width)
            view.edges.SetVisibility(self.is_visible(part_id) and self._edges_shown(part_id))
            if outlined and view.silhouette is None:
                view.silhouette = self._silhouette(view)
                view.silhouette.SetVisibility(self.is_visible(part_id))
                self.plotter.renderer.AddActor(view.silhouette)
            elif not outlined and view.silhouette is not None:
                self.plotter.renderer.RemoveActor(view.silhouette)
                view.silhouette = None
            if view.silhouette is not None:
                view.silhouette.GetProperty().SetColor(*options.selection_colour)

    def _silhouette(self, view: PartView) -> vtkActor:
        """The outline of a part as seen from the camera, recomputed as the camera moves."""
        silhouette = vtkPolyDataSilhouette()
        silhouette.SetInputData(view.actor.mapper.dataset)
        silhouette.SetCamera(self.plotter.renderer.GetActiveCamera())
        silhouette.SetProp3D(view.actor)
        silhouette.BorderEdgesOff()  # the face edges already draw every face boundary
        silhouette.SetEnableFeatureAngle(0)
        mapper = vtkPolyDataMapper()
        mapper.SetInputConnection(silhouette.GetOutputPort())
        colour = self.options.selection_colour
        actor = _line_actor(None, colour, SILHOUETTE_WIDTH, offset=-4.0, mapper=mapper)
        actor.SetUserMatrix(view.actor.GetUserMatrix())
        return actor

    def pick_origin(self, x: int, y: int) -> OriginPick | None:
        """The joint or link origin whose sphere is nearest (x, y) on screen, if the click
        is on it or within ``ORIGIN_PICK_SLOP_PX`` of it.

        Spheres draw on top of the parts and are small, and a joint origin usually sits on
        the face it was snapped from, so a near miss would otherwise pick that face (and
        snap to the origin's unadjusted frame). Measured in screen space, joint origins
        before link origins when equally near.
        """
        candidates = [
            *((k, False, a) for k, a in self.origin_spheres.items()),
            *((k, True, a) for k, a in self.link_spheres.items()),
        ]
        if not candidates:
            return None
        renderer = self.plotter.renderer
        camera = renderer.GetActiveCamera()
        up = np.asarray(camera.GetViewUp(), dtype=np.float64)
        coordinate = vtkCoordinate()
        coordinate.SetCoordinateSystemToWorld()
        best: tuple[float, OriginPick] | None = None
        for key, is_link, actor in candidates:
            bounds = actor.GetBounds()
            centre = np.array(
                [
                    (bounds[0] + bounds[1]) / 2,
                    (bounds[2] + bounds[3]) / 2,
                    (bounds[4] + bounds[5]) / 2,
                ]
            )
            radius = (bounds[1] - bounds[0]) / 2
            coordinate.SetValue(*centre)
            cx, cy = coordinate.GetComputedDoubleDisplayValue(renderer)
            coordinate.SetValue(*(centre + radius * up))
            ex, ey = coordinate.GetComputedDoubleDisplayValue(renderer)
            reach = math.hypot(ex - cx, ey - cy) + ORIGIN_PICK_SLOP_PX
            distance = math.hypot(x - cx, y - cy)
            if distance <= reach and (best is None or distance < best[0] - 1e-9):
                best = (distance, OriginPick(key, link=is_link))
        return best[1] if best is not None else None

    def pick(self, x: int, y: int) -> Pick | OriginPick | None:
        """What is under display position (x, y), VTK convention (origin bottom left).

        A joint origin's sphere wins over the parts, since it is drawn on top.
        """
        origin = self.pick_origin(x, y)
        if origin is not None:
            return origin
        if not self._picker.Pick(x, y, 0, self.plotter.renderer):
            return None
        view = self.part_at_actor(self._picker.GetActor())
        cell = self._picker.GetCellId()
        if view is None or cell < 0:
            return None
        face_ids = view.actor.mapper.dataset.cell_data[FACE_ID]
        point = tuple(float(v) for v in self._picker.GetPickPosition())
        return Pick(view.part_id, int(face_ids[cell]), (point[0], point[1], point[2]))

    def pick_part(self, x: int, y: int) -> UUID | None:
        hit = self.pick(x, y)
        return hit.part_id if isinstance(hit, Pick) else None

    # -- joint origins --------------------------------------------------------------------

    @property
    def show_joint_origins(self) -> bool:
        return self._show_joint_origins

    def set_show_joint_origins(self, show: bool) -> None:
        self._show_joint_origins = show
        self._draw_origins()

    def sync_joint_origins(
        self, frames: Mapping[UUID, NDArray[np.float64]], selected: Iterable[UUID] = ()
    ) -> None:
        """Draw a sphere and a small triad at each joint origin (world frames), on top of the
        parts; selected ones in the selection colour. The spheres can be clicked."""
        self._origin_frames = {k: np.asarray(v, dtype=np.float64) for k, v in frames.items()}
        self._selected_origins = frozenset(selected)
        self._draw_origins()

    def _draw_origins(self) -> None:
        for actor in self.origin_spheres.values():
            self._overlay.RemoveActor(actor)
        if self._origin_triads is not None:
            self._overlay.RemoveActor(self._origin_triads)
        self.origin_spheres = {}
        self._origin_triads = None
        if self._show_joint_origins and self._origin_frames:
            radius = self._sphere_radius()
            for origin_id, frame in self._origin_frames.items():
                colour = (
                    SELECTED_MARKER_COLOUR
                    if origin_id in self._selected_origins
                    else JOINT_ORIGIN_COLOUR
                )
                actor = self._origin_sphere(origin_id, frame, colour)
                self._overlay.AddActor(actor)
                self.origin_spheres[origin_id] = actor
            self._origin_triads = _triads(list(self._origin_frames.values()), 3.5 * radius, 2.0)
            self._overlay.AddActor(self._origin_triads)
        self.plotter.render()

    def set_picked_origins(self, ids: Iterable[UUID]) -> None:
        """Highlight these joint or link origins as picked joint sides (empty: none)."""
        picked = frozenset(ids)
        if picked == self.picked_origins:
            return
        self.picked_origins = picked
        self._update_origins()
        self._draw_origins()

    def _origin_sphere(
        self, item_id: UUID, frame: NDArray[np.float64], colour: tuple[float, float, float]
    ) -> vtkActor:
        """An origin's sphere; a picked joint side is larger, in the picked-face colour."""
        radius = self._sphere_radius()
        if item_id in self.picked_origins:
            return _sphere(frame[:3, 3], 1.5 * radius, FACE_COLOUR)
        return _sphere(frame[:3, 3], radius, colour)

    def _scene_size(self) -> float:
        bounds = self.scene_bounds()
        return float(np.linalg.norm(bounds[1::2] - bounds[0::2])) if bounds is not None else 0.1

    def _sphere_radius(self) -> float:
        """Joint and link origin spheres: 1.2 % of the scene."""
        return max(0.012 * self._scene_size(), 3e-4)

    # -- picked face ---------------------------------------------------------------------

    def show_face(
        self, part_id: UUID, face_id: int, info: FaceInfo | None = None, aid: bool = True
    ) -> bool:
        """Overlay one face of a part; with ``aid``, ``info`` (in world coordinates) adds its
        axis line or normal arrow (the main window draws them only while a joint or joint
        origin is being made; M4 task 9).

        Returns False (and shows nothing) if the part or face is unknown.
        """
        self.clear_face(render=False)
        view = self.parts.get(part_id)
        if view is None:
            return False
        mesh = view.actor.mapper.dataset
        cells = np.flatnonzero(np.asarray(mesh.cell_data[FACE_ID]) == face_id)
        if cells.size == 0:
            return False
        overlay = self.plotter.add_mesh(
            mesh.extract_cells(cells),
            color=FACE_COLOUR,
            name=_FACE_NAME,
            pickable=False,
            reset_camera=False,
            render=False,
        )
        overlay.user_matrix = view.actor.user_matrix
        overlay.mapper.SetResolveCoincidentTopologyToPolygonOffset()
        overlay.mapper.SetRelativeCoincidentTopologyPolygonOffsetParameters(-2.0, -2.0)
        bounds = self.scene_bounds()
        scene = float(np.linalg.norm(bounds[1::2] - bounds[0::2])) if bounds is not None else 0.0
        lines = _face_aid(info, scene) if info is not None and aid else None
        if lines is not None:
            mapper = vtkPolyDataMapper()
            mapper.SetInputData(lines)
            mapper.ScalarVisibilityOff()  # pv.Line carries a "Distance" array
            self._aid = vtkActor()
            self._aid.SetMapper(mapper)
            self._aid.PickableOff()
            prop = self._aid.GetProperty()
            prop.SetColor(*AXIS_COLOUR)
            prop.SetLineWidth(3.0)
            prop.LightingOff()
            self._overlay.AddActor(self._aid)
        self.shown_face = (part_id, face_id)
        self.plotter.render()
        return True

    @property
    def face_aid(self) -> vtkActor | None:
        """The axis line or normal arrow of the shown face, if any (in the overlay layer)."""
        return self._aid

    def clear_face(self, render: bool = True) -> None:
        self.plotter.remove_actor(_FACE_NAME, render=False)
        if self._aid is not None:
            self._overlay.RemoveActor(self._aid)
            self._aid = None
        self.shown_face = None
        if render:
            self.plotter.render()

    # -- mass properties (task 11) ---------------------------------------------------------

    def show_mass_marks(self, marks: Sequence[MassMark]) -> None:
        """Draw each link's inertia ellipsoid (the uniform solid ellipsoid with its mass and
        inertia, translucent) and a CoM marker on top of everything. Empty clears them."""
        for actor in self.mass_actors:
            self.plotter.renderer.RemoveActor(actor)
            self._overlay.RemoveActor(actor)
        self.mass_actors = []
        radius = 0.7 * self._sphere_radius()
        for mark in marks:
            centre = np.asarray(mark.com, dtype=np.float64)
            if min(mark.radii) > 0.0:
                surface = pv.ParametricEllipsoid(*mark.radii, u_res=36, v_res=24, w_res=0)
                matrix = np.eye(4)
                matrix[:3, :3] = mark.axes
                matrix[:3, 3] = centre
                surface = surface.transform(matrix, inplace=False)
                mapper = vtkPolyDataMapper()
                mapper.SetInputData(surface)
                mapper.ScalarVisibilityOff()
                ellipsoid = vtkActor()
                ellipsoid.SetMapper(mapper)
                ellipsoid.PickableOff()
                prop = ellipsoid.GetProperty()
                prop.SetColor(*MASS_ELLIPSOID_COLOUR)
                prop.SetOpacity(0.35)
                self.plotter.renderer.AddActor(ellipsoid)
                self.mass_actors.append(ellipsoid)
            marker = _sphere(centre, radius, MASS_COM_COLOUR)
            marker.PickableOff()
            self._overlay.AddActor(marker)
            self.mass_actors.append(marker)
        self.plotter.render()

    # -- hovering ------------------------------------------------------------------------

    def set_hover_enabled(self, on: bool) -> None:
        """Emit ``hovered`` as the mouse moves (off: stop, and clear the hover drawing)."""
        self._hover_enabled = on
        if not on:
            self._hover_timer.stop()
            self._hover_at = None
            self.clear_hover()

    def _orbited(self) -> None:
        """The view is being rotated by a drag: leave a face's orthographic view (ortho
        faces). A press that has not moved past the click slop is still a click."""
        if not self._face_ortho or self._press is None:
            return
        x, y = self._event_position()
        if max(abs(x - self._press[0]), abs(y - self._press[1])) > CLICK_SLOP_PX:
            self._face_ortho = False
            self._set_parallel(False)

    def _on_interaction(self, style: Any, _event: str) -> None:
        if style.GetState() == _VTKIS_ROTATE:
            self._orbited()

    def _on_mouse_move(self, *_: object) -> None:
        if self._press is None:
            x, y = self._event_position()
            region = self._cube_region(x, y)
            if self.view_cube.set_hovered(region):
                self.plotter.render()
            if region is not None:
                return
        if not self._hover_enabled or self._press is not None:
            return
        self._hover_at = self._event_position()
        if not self._hover_timer.isActive():
            self._hover_timer.start()

    def _emit_hover(self) -> None:
        if self._hover_enabled and self._hover_at is not None:
            x, y = self._hover_at
            self.hovered.emit(Hover(self.pick(x, y), x, y))

    def show_hover(
        self,
        edges: NDArray[np.float64] | None,
        snaps: Sequence[tuple[float, float, float]] = (),
        active: tuple[float, float, float] | None = None,
    ) -> None:
        """Outline a face (``edges``: (k, 2, 3) world segments) and mark snap points, with
        ``active`` (the one a click would use) larger. ``None`` and no snaps clear it."""
        self.clear_hover(render=False)
        if edges is not None and len(edges):
            count = len(edges)
            lines = np.column_stack(
                [np.full(count, 2), 2 * np.arange(count), 2 * np.arange(count) + 1]
            ).ravel()
            poly = pv.PolyData(np.asarray(edges, dtype=np.float64).reshape(-1, 3), lines=lines)
            mapper = vtkPolyDataMapper()
            mapper.SetInputData(poly)
            mapper.ScalarVisibilityOff()
            mapper.SetResolveCoincidentTopologyToPolygonOffset()
            mapper.SetRelativeCoincidentTopologyLineOffsetParameters(-4.0, -4.0)
            actor = vtkActor()
            actor.SetMapper(mapper)
            actor.PickableOff()
            prop = actor.GetProperty()
            prop.SetColor(*HOVER_EDGE_COLOUR)
            prop.SetLineWidth(3.0)
            prop.LightingOff()
            self.plotter.renderer.AddActor(actor)
            self.hover_edges = actor
        radius = 0.5 * self._sphere_radius()
        for point in snaps:
            centre = np.asarray(point, dtype=np.float64)
            is_active = active is not None and np.allclose(centre, active, atol=1e-12)
            if is_active:
                continue
            actor = _sphere(centre, radius, SNAP_POINT_COLOUR)
            actor.PickableOff()
            self._overlay.AddActor(actor)
            self.snap_actors.append(actor)
        if active is not None:
            actor = _sphere(np.asarray(active, dtype=np.float64), 1.6 * radius, SNAP_ACTIVE_COLOUR)
            actor.PickableOff()
            self._overlay.AddActor(actor)
            self.snap_actors.append(actor)
        self.plotter.render()

    def clear_hover(self, render: bool = True) -> None:
        if self.hover_edges is None and not self.snap_actors:
            return
        if self.hover_edges is not None:
            self.plotter.renderer.RemoveActor(self.hover_edges)
            self.hover_edges = None
        for actor in self.snap_actors:
            self._overlay.RemoveActor(actor)
        self.snap_actors = []
        if render:
            self.plotter.render()

    def nearest_on_screen(
        self, points: Sequence[tuple[float, float, float]], x: int, y: int, reach: float
    ) -> int | None:
        """Index of the point nearest display position (x, y) on screen, if within
        ``reach`` pixels."""
        renderer = self.plotter.renderer
        coordinate = vtkCoordinate()
        coordinate.SetCoordinateSystemToWorld()
        best: tuple[float, int] | None = None
        for index, point in enumerate(points):
            coordinate.SetValue(*point)
            px, py = coordinate.GetComputedDoubleDisplayValue(renderer)
            distance = math.hypot(x - px, y - py)
            if distance <= reach and (best is None or distance < best[0]):
                best = (distance, index)
        return best[1] if best is not None else None

    def _event_position(self) -> tuple[int, int]:
        x, y = self.plotter.iren.interactor.GetEventPosition()
        return int(x), int(y)

    def _on_left_press(self, *_: object) -> None:
        self._press = self._event_position()

    def _on_left_release(self, *_: object) -> None:
        if self._press is None:
            return
        start, self._press = self._press, None
        x, y = self._event_position()
        if abs(x - start[0]) > CLICK_SLOP_PX or abs(y - start[1]) > CLICK_SLOP_PX:
            return  # a drag: the camera moved
        region = self._cube_region(x, y)
        if region is not None:
            self.look_from(REGIONS[region])
            return
        additive = bool(self.plotter.iren.interactor.GetControlKey())
        self.clicked.emit(self.pick(x, y), additive)

    def _on_right_press(self, *_: object) -> None:
        self._right_press = self._event_position()

    def _on_right_release(self, *_: object) -> None:
        if self._right_press is None:
            return
        start, self._right_press = self._right_press, None
        x, y = self._event_position()
        if abs(x - start[0]) > CLICK_SLOP_PX or abs(y - start[1]) > CLICK_SLOP_PX:
            return  # a drag: the camera zoomed
        if self._cube_region(x, y) is not None:
            return  # the view cube has no menu
        self.context_requested.emit(self.pick(x, y))

    # -- camera --------------------------------------------------------------------------

    def reset_camera(self) -> None:
        """The default view (``DEFAULT_VIEW``: isometric, z up, +x to the upper right)
        fitted to all parts; with ``ortho_faces``, back in perspective."""
        if self._face_ortho:
            self._face_ortho = False
            self._set_parallel(False)
        self.plotter.view_vector(DEFAULT_VIEW, viewup=(0.0, 0.0, 1.0), render=False)
        bounds = self.scene_bounds()
        if bounds is not None:
            self.plotter.reset_camera(bounds=bounds.tolist(), render=False)
        self.plotter.reset_camera_clipping_range()
        self.plotter.render()

    def _cube_region(self, x: int, y: int) -> int | None:
        """The view cube region at (x, y). The cube is turned to the camera first: renders
        are queued, so it may not have been drawn since the camera last moved."""
        if not self.view_cube.contains(x, y):
            return None
        self.view_cube.follow(self.plotter.renderer.GetActiveCamera())
        return self.view_cube.region_at(x, y)

    def look_from(self, direction: tuple[int, int, int]) -> None:
        """Turn the camera to look at the scene from ``direction`` (a view cube region),
        keeping its focal point and distance. With the turntable, straight down or up
        stops at its margin. With ``ortho_faces``, a face switches to orthographic and an
        edge or corner back to perspective."""
        camera = self.plotter.renderer.GetActiveCamera()
        focal = np.asarray(camera.GetFocalPoint(), dtype=np.float64)
        distance = float(np.linalg.norm(np.subtract(camera.GetPosition(), focal))) or 1.0
        towards, up = region_view(direction)
        camera.SetPosition(*(focal + towards * distance))
        camera.SetViewUp(*up)
        if self._rotate_style == "turntable":
            self._upright()
        if self.options.projection == "ortho_faces":
            # A face looks straight at the parts: show it without perspective.
            self._face_ortho = region_kind(direction) == "face"
            self._set_parallel(self._face_ortho)
        self.plotter.renderer.ResetCameraClippingRange()
        self.plotter.render()

    def camera_state(self) -> dict[str, Any]:
        """Camera as plain JSON data, for ``workspace.json``."""
        camera = self.plotter.camera
        return {
            "position": [float(v) for v in camera.position],
            "focal_point": [float(v) for v in camera.focal_point],
            "view_up": [float(v) for v in camera.up],
            "view_angle": float(camera.view_angle),
            "parallel_projection": bool(camera.parallel_projection),
            "parallel_scale": float(camera.parallel_scale),
        }

    def set_camera_state(self, state: dict[str, Any]) -> bool:
        """Apply a saved camera. Returns False (and changes nothing) if it is unusable."""
        try:
            vectors = {k: [float(v) for v in state[k]] for k in _CAMERA_KEYS}
            angle = float(state.get("view_angle", 30.0))
            scale = float(state.get("parallel_scale", 1.0))
        except (KeyError, TypeError, ValueError):
            return False
        if any(len(v) != 3 for v in vectors.values()):
            return False
        values = [*vectors["position"], *vectors["focal_point"], *vectors["view_up"], angle, scale]
        direction = np.subtract(vectors["position"], vectors["focal_point"])
        if (
            not all(math.isfinite(v) for v in values)
            or np.linalg.norm(direction) == 0.0
            or np.linalg.norm(np.cross(direction, vectors["view_up"])) == 0.0
            or not 0.0 < angle < 180.0
            or scale <= 0.0
        ):
            return False
        camera = self.plotter.camera
        camera.position = vectors["position"]
        camera.focal_point = vectors["focal_point"]
        camera.up = vectors["view_up"]
        camera.view_angle = angle
        parallel = self.options.projection == "orthographic"
        if parallel and not state.get("parallel_projection", False):
            # Saved in perspective: show the same height at the focal point.
            scale = float(np.linalg.norm(direction)) * math.tan(math.radians(angle) / 2)
        camera.parallel_scale = scale
        # The projection is the user's setting (Edit > Settings), not the project's.
        camera.parallel_projection = parallel
        self._face_ortho = False
        if self._rotate_style == "turntable":
            self._upright()
        self.plotter.reset_camera_clipping_range()
        self.plotter.render()
        return True

    # -- lifetime ------------------------------------------------------------------------

    def close_viewport(self) -> None:
        """Release the VTK render window (call from the main window's close event)."""
        self.plotter.close()


def _face_aid(info: FaceInfo, scene: float = 0.0) -> pv.PolyData | None:
    """An axis line through an axial face, or a normal arrow on a plane (world coords).

    Sized from the face, but at least a fraction of the scene, so a 2 mm bore in a 10 cm part
    still gets a line long enough to see.
    """
    size = max(math.sqrt(info.area), (info.radius or 0.0) * 2.0, 0.15 * scene, 1e-4)
    if info.kind in AXIAL and info.origin is not None and info.direction is not None:
        origin, axis = np.asarray(info.origin), np.asarray(info.direction)
        half = max(size, (info.radius or 0.0) * 3.0)
        return pv.Line(origin - half * axis, origin + half * axis)
    if info.kind == SurfaceKind.PLANE and info.origin is not None and info.direction is not None:
        return pv.Arrow(start=info.origin, direction=info.direction, scale=0.5 * size)
    return None


def _joint_triad(display: JointDisplay, size: float) -> vtkActor:
    """The three coloured axis lines (x red, y green, z blue) of the joint frame."""
    frame = np.asarray(display.frame, dtype=np.float64)
    return _triads([frame], size, width=2.5)


def _joint_axis_line(display: JointDisplay, size: float) -> vtkActor | None:
    """The motion axis as a white line through the joint origin, or ``None`` for fixed."""
    if not any(display.axis):
        return None
    origin = np.asarray(display.frame, dtype=np.float64)[:3, 3]
    axis = np.asarray(display.axis, dtype=np.float64)
    line = pv.Line(origin - 1.6 * size * axis, origin + 1.6 * size * axis)
    mapper = vtkPolyDataMapper()
    mapper.SetInputData(line)
    mapper.ScalarVisibilityOff()  # pv.Line carries a "Distance" array
    actor = vtkActor()
    actor.SetMapper(mapper)
    actor.PickableOff()
    prop = actor.GetProperty()
    prop.SetColor(*JOINT_AXIS_COLOUR)
    prop.LightingOff()
    prop.SetLineWidth(3.5)
    return actor


def _sphere(
    centre: NDArray[np.float64], radius: float, colour: tuple[float, float, float]
) -> vtkActor:
    """A pickable sphere (joint or link origin)."""
    mapper = vtkPolyDataMapper()
    mapper.SetInputData(
        pv.Sphere(radius=radius, center=centre, theta_resolution=20, phi_resolution=14)
    )
    actor = vtkActor()
    actor.SetMapper(mapper)
    actor.GetProperty().SetColor(*colour)
    return actor


def _triads(frames: Sequence[NDArray[np.float64]], size: float, width: float) -> vtkActor:
    """One actor holding an x/y/z triad (red, green, blue) for each frame."""
    points: list[NDArray[np.float64]] = []
    colours: list[tuple[int, int, int]] = []
    for frame in frames:
        origin = frame[:3, 3]
        for axis, colour in zip(
            range(3), ((230, 60, 60), (70, 200, 90), (70, 130, 255)), strict=True
        ):
            points += [origin, origin + size * frame[:3, axis]]
            colours.append(colour)
    lines = np.array([[2, 2 * i, 2 * i + 1] for i in range(len(colours))]).ravel()
    poly = pv.PolyData(np.array(points), lines=lines)
    poly.cell_data["colour"] = np.array(colours, dtype=np.uint8)
    mapper = vtkPolyDataMapper()
    mapper.SetInputData(poly)
    mapper.SetScalarModeToUseCellData()
    mapper.SetColorModeToDirectScalars()
    mapper.ScalarVisibilityOn()
    actor = vtkActor()
    actor.SetMapper(mapper)
    actor.PickableOff()
    actor.GetProperty().LightingOff()
    actor.GetProperty().SetLineWidth(width)
    return actor


def _lines_actor_between(
    points: NDArray[np.float64], colour: tuple[float, float, float], width: float
) -> vtkActor:
    """One straight line through ``points`` (2 x 3), unlit, not pickable."""
    mapper = vtkPolyDataMapper()
    mapper.SetInputData(pv.Line(points[0], points[1]))
    mapper.ScalarVisibilityOff()
    actor = vtkActor()
    actor.SetMapper(mapper)
    actor.PickableOff()
    prop = actor.GetProperty()
    prop.SetColor(*colour)
    prop.LightingOff()
    prop.SetLineWidth(width)
    return actor
