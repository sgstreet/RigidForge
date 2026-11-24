"""The 3D viewport: a pyvistaqt ``QtInteractor`` showing one actor per part (M2 tasks 3 and 4).

``sync(displays)`` makes the scene match the model: one actor per part, keyed by part UUID,
with the part's world transform as ``user_matrix``. Parts with the same geometry share one
``pv.PolyData`` (keyed by ``PartDisplay.mesh_key``), so instancing costs no extra memory.

Selection: ``highlight(ids)`` recolours the selected parts. A left click without dragging
picks under the cursor (``vtkCellPicker``) and emits ``clicked(Pick or None, additive)``,
where ``additive`` is true with Ctrl held. A ``Pick`` names the part, the B-Rep face (from
the picked triangle's ``face_id`` cell data) and the world point. The main window maps that
onto the shared ``SelectionModel`` and calls ``show_face`` to overlay the picked face, with
its axis or normal drawn from the face description (task 5).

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
from numpy.typing import NDArray
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QVBoxLayout, QWidget
from pyvistaqt import QtInteractor
from vtkmodules.vtkCommonCore import vtkLogger
from vtkmodules.vtkRenderingCore import (
    vtkActor,
    vtkCellPicker,
    vtkPolyDataMapper,
    vtkRenderer,
)

from rigidforge.importers.faces import AXIAL, FaceInfo, SurfaceKind
from rigidforge.viewport.scene import (
    FACE_ID,
    JointDisplay,
    PartDisplay,
    face_mesh_polydata,
    linear_to_srgb,
)
from rigidforge.viewport.theme import (
    AXIS_COLOUR,
    DEFAULT_PART_COLOUR,
    FACE_COLOUR,
    HINT_TEXT_COLOUR,
    JOINT_AXIS_COLOUR,
    JOINT_ORIGIN_COLOUR,
    SELECTED_COLOUR,
    VIEWPORT_BOTTOM,
    VIEWPORT_TOP,
)

EMPTY_HINT = "Import a STEP file to start (File > Import STEP)"
_HINT_NAME = "empty_hint"
_CAMERA_KEYS = ("position", "focal_point", "view_up")
CLICK_SLOP_PX = 3
"""A press and release closer than this is a click (select), not a drag (rotate)."""
PICK_TOLERANCE = 0.0005
_FACE_NAME = "picked_face"


@dataclass(frozen=True)
class OriginPick:
    """A click on a joint origin's sphere."""

    origin_id: UUID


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


def _address(actor: Any) -> str:
    return actor.GetAddressAsString("vtkActor")


class Viewport(QWidget):
    """Hosts the VTK render window. Call ``close_viewport`` before the widget is destroyed."""

    clicked = Signal(object, bool)
    """(``Pick``, ``OriginPick`` or ``None`` for empty space; True if Ctrl was held)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("viewport")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.plotter = _Interactor(self)
        layout.addWidget(self.plotter)
        self.plotter.set_background(VIEWPORT_BOTTOM, top=VIEWPORT_TOP)
        self.plotter.add_axes(interactive=False)
        self.plotter.enable_trackball_style()
        self.parts: dict[UUID, PartView] = {}
        self._meshes: dict[str, pv.PolyData] = {}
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
        self._origin_picker = vtkCellPicker()  # ray cast: works without a rendered frame
        self._origin_picker.SetTolerance(PICK_TOLERANCE)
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
        render_window.SetNumberOfLayers(max(3, render_window.GetNumberOfLayers()))
        render_window.AddRenderer(self._overlay)
        render_window.AddRenderer(self._axis_layer)
        self._aid: vtkActor | None = None
        self.joints: dict[UUID, vtkActor] = {}
        """Each joint's frame triad (x red, y green, z blue), in the overlay layer."""
        self.joint_axes: dict[UUID, vtkActor] = {}
        """Each moving joint's white motion axis line, in the top layer."""
        self._show_origins = False
        self._link_frames: dict[UUID, NDArray[np.float64]] = {}
        self._selected_links: frozenset[UUID] = frozenset()
        self._origin_actors: list[vtkActor] = []
        self.origin_count = 0
        """How many link origin triads are drawn (for tests)."""
        self._joint_displays: list[JointDisplay] = []
        self._joint_highlight: frozenset[UUID] = frozenset()
        self.plotter.iren.add_observer("LeftButtonPressEvent", self._on_left_press)
        self.plotter.iren.add_observer("LeftButtonReleaseEvent", self._on_left_release)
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
                view.actor.user_matrix = np.asarray(display.transform, dtype=np.float64)
        used = {view.mesh_key for view in self.parts.values()}
        for key in [k for k in self._meshes if k not in used]:
            del self._meshes[key]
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
        actor = self.plotter.add_mesh(
            mesh,
            color=colour,
            # smooth_shading=True would copy the mesh per actor; the normals are already
            # there, so share the mesh and switch the interpolation instead.
            smooth_shading=False,
            specular=0.3,
            specular_power=20.0,
            name=f"part:{display.part_id}",
            reset_camera=False,
            render=False,
        )
        actor.prop.interpolation = "phong"
        actor.user_matrix = np.asarray(display.transform, dtype=np.float64)
        self.parts[display.part_id] = PartView(
            display.part_id, display.name, display.mesh_key, colour, actor
        )
        self._by_actor[_address(actor)] = display.part_id

    def _remove(self, part_id: UUID) -> None:
        view = self.parts.pop(part_id)
        self._by_actor.pop(_address(view.actor), None)
        self.plotter.remove_actor(view.actor, render=False)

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
        self._origin_actors = []
        self.origin_count = 0
        if not self._show_origins or not self._link_frames:
            return
        bounds = self.scene_bounds()
        scene = float(np.linalg.norm(bounds[1::2] - bounds[0::2])) if bounds is not None else 0.1
        size = max(0.05 * scene, 1e-3)
        groups: dict[bool, list[NDArray[np.float64]]] = {False: [], True: []}
        for link_id, frame in self._link_frames.items():
            groups[link_id in self._selected_links].append(frame)
        for selected, frames in groups.items():
            if frames:
                actor = _triads(frames, size, width=4.0 if selected else 2.0)
                self._overlay.AddActor(actor)
                self._origin_actors.append(actor)
                self.origin_count += len(frames)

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

    def _show_hint(self, show: bool) -> None:
        if show:
            self.plotter.add_text(
                EMPTY_HINT,
                position="upper_edge",
                font_size=11,
                color=HINT_TEXT_COLOUR,
                name=_HINT_NAME,
            )
        else:
            self.plotter.remove_actor(_HINT_NAME, render=False)

    # -- joints --------------------------------------------------------------------------

    def sync_joints(self, displays: Sequence[JointDisplay]) -> None:
        """Draw a frame triad (x red, y green, z blue) and the motion axis (white) per joint.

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
        for joint_id, actor in self.joints.items():
            selected = joint_id in self._joint_highlight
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

    def _apply_colours(self) -> None:
        for part_id, view in self.parts.items():
            selected = part_id in self._highlighted
            view.actor.prop.color = SELECTED_COLOUR if selected else view.colour

    def pick_origin(self, x: int, y: int) -> UUID | None:
        """The joint origin whose sphere is under (x, y), if any (spheres draw on top)."""
        if not self.origin_spheres or not self._origin_picker.Pick(x, y, 0, self._overlay):
            return None
        actor = self._origin_picker.GetActor()
        return next((k for k, a in self.origin_spheres.items() if a is actor), None)

    def pick(self, x: int, y: int) -> Pick | OriginPick | None:
        """What is under display position (x, y), VTK convention (origin bottom left).

        A joint origin's sphere wins over the parts, since it is drawn on top.
        """
        origin = self.pick_origin(x, y)
        if origin is not None:
            return OriginPick(origin)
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
            bounds = self.scene_bounds()
            scene = (
                float(np.linalg.norm(bounds[1::2] - bounds[0::2])) if bounds is not None else 0.1
            )
            radius = max(0.012 * scene, 3e-4)
            for origin_id, frame in self._origin_frames.items():
                sphere = pv.Sphere(
                    radius=radius, center=frame[:3, 3], theta_resolution=20, phi_resolution=14
                )
                mapper = vtkPolyDataMapper()
                mapper.SetInputData(sphere)
                actor = vtkActor()
                actor.SetMapper(mapper)
                colour = (
                    SELECTED_COLOUR if origin_id in self._selected_origins else JOINT_ORIGIN_COLOUR
                )
                actor.GetProperty().SetColor(*colour)
                self._overlay.AddActor(actor)
                self.origin_spheres[origin_id] = actor
            self._origin_triads = _triads(list(self._origin_frames.values()), 3.5 * radius, 2.0)
            self._overlay.AddActor(self._origin_triads)
        self.plotter.render()

    # -- picked face ---------------------------------------------------------------------

    def show_face(self, part_id: UUID, face_id: int, info: FaceInfo | None = None) -> bool:
        """Overlay one face of a part; ``info`` (in world coordinates) adds its axis or normal.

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
        aid = _face_aid(info, scene) if info is not None else None
        if aid is not None:
            mapper = vtkPolyDataMapper()
            mapper.SetInputData(aid)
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
        additive = bool(self.plotter.iren.interactor.GetControlKey())
        self.clicked.emit(self.pick(x, y), additive)

    # -- camera --------------------------------------------------------------------------

    def reset_camera(self) -> None:
        """Isometric view (z up) fitted to all parts."""
        self.plotter.view_isometric(render=False)
        bounds = self.scene_bounds()
        if bounds is not None:
            self.plotter.reset_camera(bounds=bounds.tolist(), render=False)
        self.plotter.reset_camera_clipping_range()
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
            parallel = bool(state.get("parallel_projection", False))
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
        camera.parallel_projection = parallel
        camera.parallel_scale = scale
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
