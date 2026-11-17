"""The 3D viewport: a pyvistaqt ``QtInteractor`` showing one actor per part (M2 tasks 3 and 4).

``sync(displays)`` makes the scene match the model: one actor per part, keyed by part UUID,
with the part's world transform as ``user_matrix``. Parts with the same geometry share one
``pv.PolyData`` (keyed by ``PartDisplay.mesh_key``), so instancing costs no extra memory.

Selection: ``highlight(ids)`` recolours the selected parts. A left click without dragging
picks the part under the cursor (``vtkCellPicker``) and emits ``part_clicked(part_id or None,
additive)``, where ``additive`` is true with Ctrl held. The main window maps that onto the
shared ``SelectionModel``. Face picking (task 5) builds on the same picker.

Everything here runs on the main thread. Meshes arrive from worker processes as numpy
arrays (``rigidforge.jobs.LoadedStep``).
"""

import math
from collections.abc import Iterable, Iterator, Sequence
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
from vtkmodules.vtkRenderingCore import vtkCellPicker

from rigidforge.viewport.scene import PartDisplay, face_mesh_polydata, linear_to_srgb
from rigidforge.viewport.theme import (
    DEFAULT_PART_COLOUR,
    HINT_TEXT_COLOUR,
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

    part_clicked = Signal(object, bool)
    """(part UUID, or ``None`` for empty space; True if Ctrl was held)."""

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
        self._picker = vtkCellPicker()
        self._picker.SetTolerance(PICK_TOLERANCE)
        self._press: tuple[int, int] | None = None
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

    def scene_bounds(self) -> NDArray[np.float64] | None:
        """(xmin, xmax, ymin, ymax, zmin, zmax) of all parts, in metres, or ``None``."""
        if not self.parts:
            return None
        bounds = np.array([part.actor.GetBounds() for part in self.parts.values()])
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

    def pick_part(self, x: int, y: int) -> UUID | None:
        """The part under display position (x, y), VTK convention (origin bottom left)."""
        if not self._picker.Pick(x, y, 0, self.plotter.renderer):
            return None
        view = self.part_at_actor(self._picker.GetActor())
        return view.part_id if view is not None else None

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
        self.part_clicked.emit(self.pick_part(x, y), additive)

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
