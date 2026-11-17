"""Viewport scene contents and camera, headless (M2 task 3). Pixels are checked by hand."""

import math
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("pyvistaqt")

from pytestqt.qtbot import QtBot

from rigidforge.jobs import LoadedStep, load_step
from rigidforge.viewport.widget import Viewport

pytestmark = pytest.mark.gui

HEXAPOD = Path(__file__).parent.parent / "data" / "hexapod-leg"


@pytest.fixture(scope="module")
def servo() -> LoadedStep:
    return load_step(HEXAPOD / "xl330-Body.step")


@pytest.fixture
def viewport(qtbot: QtBot):  # type: ignore[no-untyped-def]
    widget = Viewport()
    qtbot.addWidget(widget)
    yield widget
    widget.close_viewport()


def _hint_shown(viewport: Viewport) -> bool:
    return "empty_hint" in viewport.plotter.renderer.actors


def test_one_actor_per_placed_leaf(viewport: Viewport, servo: LoadedStep) -> None:
    assert _hint_shown(viewport)
    keys = viewport.add_step(servo)
    assert len(keys) == len(servo.leaves) == 16
    assert not _hint_shown(viewport)
    for key, leaf in zip(keys, servo.leaves, strict=True):
        part = viewport.parts[key]
        assert part.leaf_path == leaf.path and part.product == leaf.product
        assert np.allclose(part.actor.user_matrix, leaf.transform)
        assert viewport.part_at_actor(part.actor) is part
        dataset = part.actor.mapper.dataset
        assert dataset.n_cells == servo.products[leaf.product].mesh.triangle_count
        assert "face_id" in dataset.cell_data


def test_instances_share_geometry(viewport: Viewport, servo: LoadedStep) -> None:
    viewport.add_step(servo)
    by_product: dict[str, set[str]] = {}
    for part in viewport.parts.values():
        by_product.setdefault(part.product, set()).add(part.actor.mapper.dataset.memory_address)
    assert all(len(ids) == 1 for ids in by_product.values())
    assert len(by_product) == len(servo.products)


def test_scene_bounds_cover_the_transformed_parts(viewport: Viewport, servo: LoadedStep) -> None:
    assert viewport.scene_bounds() is None
    viewport.add_step(servo)
    bounds = viewport.scene_bounds()
    assert bounds is not None
    corners = []
    for leaf in servo.leaves:
        pts = servo.products[leaf.product].mesh.points
        world = pts @ leaf.transform[:3, :3].T + leaf.transform[:3, 3]
        corners.append((world.min(axis=0), world.max(axis=0)))
    low = np.min([c[0] for c in corners], axis=0)
    high = np.max([c[1] for c in corners], axis=0)
    assert np.allclose(bounds[0::2], low, atol=1e-9) and np.allclose(bounds[1::2], high, atol=1e-9)
    assert np.all(high - low < 0.1)  # metres: the servo is a few centimetres


def test_two_files_and_clear(viewport: Viewport, servo: LoadedStep) -> None:
    first = viewport.add_step(servo)
    second = viewport.add_step(load_step(HEXAPOD / "coxa-frame.step"))
    assert first[0].startswith("0/") and second == ["1/0"]
    viewport.clear()
    assert viewport.parts == {} and _hint_shown(viewport)
    assert not any(name.startswith("part:") for name in viewport.plotter.renderer.actors)


def test_reset_camera_frames_everything(viewport: Viewport, servo: LoadedStep) -> None:
    viewport.add_step(servo)
    viewport.reset_camera()
    bounds = viewport.scene_bounds()
    assert bounds is not None
    camera = viewport.plotter.camera
    centre = (bounds[0::2] + bounds[1::2]) / 2
    assert np.allclose(camera.focal_point, centre, atol=1e-9)
    direction = np.subtract(camera.position, camera.focal_point)
    assert np.allclose(direction / np.linalg.norm(direction), np.ones(3) / math.sqrt(3), atol=1e-6)
    radius = np.linalg.norm(bounds[1::2] - bounds[0::2]) / 2
    half_angle = math.radians(camera.view_angle) / 2
    assert np.linalg.norm(direction) * math.sin(half_angle) >= radius * 0.99
    near, far = camera.clipping_range
    assert near < np.linalg.norm(direction) - radius and far > np.linalg.norm(direction) + radius


def test_camera_state_round_trip(viewport: Viewport, servo: LoadedStep) -> None:
    viewport.add_step(servo)
    viewport.reset_camera()
    saved = viewport.camera_state()
    viewport.plotter.camera.position = (1.0, 2.0, 3.0)
    assert viewport.set_camera_state(saved)
    assert same_camera(viewport.camera_state(), saved)


@pytest.mark.parametrize(
    "bad",
    [
        {},
        {"position": [1, 1, 1], "focal_point": [0, 0, 0]},
        {"position": [1, 1, 1], "focal_point": [1, 1, 1], "view_up": [0, 0, 1]},
        {"position": [0, 0, 1], "focal_point": [0, 0, 0], "view_up": [0, 0, 1]},
        {"position": [float("nan"), 1, 1], "focal_point": [0, 0, 0], "view_up": [0, 0, 1]},
        {"position": [1, 1], "focal_point": [0, 0, 0], "view_up": [0, 0, 1]},
        {"position": [1, 1, 1], "focal_point": [0, 0, 0], "view_up": [0, 0, 1], "view_angle": 0},
        {"position": "abc", "focal_point": [0, 0, 0], "view_up": [0, 0, 1]},
    ],
)
def test_bad_camera_state_is_rejected(viewport: Viewport, bad: dict[str, object]) -> None:
    before = viewport.camera_state()
    assert not viewport.set_camera_state(bad)
    assert viewport.camera_state() == before


def same_camera(a: dict[str, object], b: dict[str, object]) -> bool:
    """Compare two ``camera_state`` dicts with a float tolerance."""
    if a.keys() != b.keys():
        return False
    return all(np.allclose(np.asarray(a[k], dtype=float), np.asarray(b[k], dtype=float)) for k in a)


def test_vtk_quiet_block_restores_verbosity(viewport: Viewport) -> None:
    from vtkmodules.vtkCommonCore import vtkLogger

    from rigidforge.viewport.widget import vtk_errors_only

    before = vtkLogger.GetCurrentVerbosityCutoff()
    with vtk_errors_only():
        assert vtkLogger.GetCurrentVerbosityCutoff() == vtkLogger.VERBOSITY_ERROR
    assert vtkLogger.GetCurrentVerbosityCutoff() == before
    with pytest.raises(RuntimeError), vtk_errors_only():
        raise RuntimeError
    assert vtkLogger.GetCurrentVerbosityCutoff() == before
