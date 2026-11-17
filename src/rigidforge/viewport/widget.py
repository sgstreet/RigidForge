"""The 3D viewport: a pyvistaqt ``QtInteractor`` showing one actor per placed part (M2 task 3).

Parts from one STEP file share one ``pv.PolyData`` per product; each placed instance is its
own actor with the leaf's 4x4 transform as ``user_matrix``, so instancing costs no extra
geometry. Actors are keyed by a string part key (``"<source>/<leaf index>"`` until parts
get model UUIDs in later tasks). ``part_at_actor`` maps a picked actor back to its part.

Everything here runs on the main thread. Meshes arrive from worker processes as numpy
arrays (``rigidforge.jobs.LoadedStep``).
"""

import math
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray
from PySide6.QtWidgets import QVBoxLayout, QWidget
from pyvistaqt import QtInteractor
from vtkmodules.vtkCommonCore import vtkLogger

from rigidforge.jobs import LoadedStep
from rigidforge.viewport.scene import face_mesh_polydata, linear_to_srgb
from rigidforge.viewport.theme import (
    DEFAULT_PART_COLOUR,
    HINT_TEXT_COLOUR,
    VIEWPORT_BOTTOM,
    VIEWPORT_TOP,
)

EMPTY_HINT = "Import a STEP file to start (File > Import STEP)"
_HINT_NAME = "empty_hint"
_CAMERA_KEYS = ("position", "focal_point", "view_up")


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


@dataclass(frozen=True)
class PartView:
    """One placed part in the scene."""

    key: str
    name: str
    source: int
    """Index of the loaded file, in load order."""
    leaf_path: tuple[str, ...]
    product: str
    actor: Any = None


class Viewport(QWidget):
    """Hosts the VTK render window. Call ``close_viewport`` before the widget is destroyed."""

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
        self.parts: dict[str, PartView] = {}
        self._actor_to_key: dict[int, str] = {}
        self._sources = 0
        self._show_hint(True)

    # -- scene ---------------------------------------------------------------------------

    def add_step(self, loaded: LoadedStep) -> list[str]:
        """Add every placed leaf of a loaded STEP file. Returns the new part keys."""
        source = self._sources
        self._sources += 1
        polys = {key: face_mesh_polydata(p.mesh) for key, p in loaded.products.items()}
        keys: list[str] = []
        for index, leaf in enumerate(loaded.leaves):
            product = loaded.products[leaf.product]
            key = f"{source}/{index}"
            colour = linear_to_srgb(product.colour) if product.colour else DEFAULT_PART_COLOUR
            actor = self.plotter.add_mesh(
                polys[leaf.product],
                color=colour,
                # smooth_shading=True would copy the mesh per actor; the normals are already
                # there, so share the mesh and switch the interpolation instead.
                smooth_shading=False,
                specular=0.3,
                specular_power=20.0,
                name=f"part:{key}",
                reset_camera=False,
                render=False,
            )
            actor.prop.interpolation = "phong"
            actor.user_matrix = np.asarray(leaf.transform, dtype=np.float64)
            self.parts[key] = PartView(key, product.name, source, leaf.path, leaf.product, actor)
            self._actor_to_key[id(actor)] = key
            keys.append(key)
        self._show_hint(not self.parts)
        self.plotter.render()
        return keys

    def clear(self) -> None:
        for part in self.parts.values():
            self.plotter.remove_actor(part.actor, render=False)
        self.parts.clear()
        self._actor_to_key.clear()
        self._show_hint(True)
        self.plotter.render()

    def part_at_actor(self, actor: Any) -> PartView | None:
        key = self._actor_to_key.get(id(actor))
        return self.parts.get(key) if key is not None else None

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
