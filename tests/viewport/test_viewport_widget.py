"""Viewport scene contents and camera, headless (M2 task 3). Pixels are checked by hand."""

import math
import uuid
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("pyvistaqt")

from pytestqt.qtbot import QtBot

from rigidforge.app.theme import (
    EDGE_WIDTH,
    SELECTED_COLOUR,
    SELECTED_MARKER_COLOUR,
    ViewOptions,
    edge_colour,
    selected_tint,
)
from rigidforge.jobs import LoadedStep, load_step
from rigidforge.viewport.scene import PartDisplay
from rigidforge.viewport.widget import Pick, Viewport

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


def displays(loaded: LoadedStep) -> list[PartDisplay]:
    """One display per placed leaf, as ``ProjectDocument.part_displays`` makes them."""
    return [
        PartDisplay(
            part_id=uuid.uuid4(),
            name=loaded.product_of(leaf).name,
            mesh_key=f"{loaded.sha256}:{leaf.product}",
            mesh=loaded.product_of(leaf).mesh,
            colour=loaded.product_of(leaf).colour,
            transform=leaf.transform,
        )
        for leaf in loaded.leaves
    ]


def _hint_shown(viewport: Viewport) -> bool:
    return "empty_hint" in viewport.plotter.renderer.actors


def test_one_actor_per_part(viewport: Viewport, servo: LoadedStep) -> None:
    assert _hint_shown(viewport)
    items = displays(servo)
    viewport.sync(items)
    assert len(viewport.parts) == len(servo.leaves) == 16
    assert not _hint_shown(viewport)
    for item in items:
        part = viewport.parts[item.part_id]
        assert np.allclose(part.actor.user_matrix, item.transform)
        assert viewport.part_at_actor(part.actor) is part
        dataset = part.actor.mapper.dataset
        assert dataset.n_cells == item.mesh.triangle_count
        assert "face_id" in dataset.cell_data


def test_instances_share_geometry(viewport: Viewport, servo: LoadedStep) -> None:
    viewport.sync(displays(servo))
    by_key: dict[str, set[str]] = {}
    for part in viewport.parts.values():
        by_key.setdefault(part.mesh_key, set()).add(part.actor.mapper.dataset.memory_address)
    assert all(len(addresses) == 1 for addresses in by_key.values())
    assert len(by_key) == len(servo.products)


def test_scene_bounds_cover_the_transformed_parts(viewport: Viewport, servo: LoadedStep) -> None:
    assert viewport.scene_bounds() is None
    viewport.sync(displays(servo))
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


def test_sync_adds_moves_and_removes(viewport: Viewport, servo: LoadedStep) -> None:
    items = displays(servo)
    viewport.sync(items)
    moved = items[0]
    shifted = moved.transform.copy()
    shifted[:3, 3] += (0.1, 0.0, 0.0)
    kept = [PartDisplay(**{**moved.__dict__, "transform": shifted}), *items[1:5]]
    viewport.sync(kept)
    assert set(viewport.parts) == {d.part_id for d in kept}
    assert np.allclose(viewport.parts[moved.part_id].actor.user_matrix, shifted)
    actors = viewport.plotter.renderer.GetActors()
    assert all(actors.IsItemPresent(v.actor) for v in viewport.parts.values())
    assert len(viewport.parts) == 5
    assert len(viewport._meshes) == len({d.mesh_key for d in kept})
    viewport.clear()
    assert viewport.parts == {} and _hint_shown(viewport) and viewport._meshes == {}


def test_highlight_recolours_selected_parts(viewport: Viewport, servo: LoadedStep) -> None:
    items = displays(servo)
    viewport.sync(items)
    chosen = {items[0].part_id, items[3].part_id}
    viewport.highlight(chosen | {uuid.uuid4()})  # unknown ids are ignored
    assert viewport.highlighted == chosen
    renderer = viewport.plotter.renderer
    for part_id, view in viewport.parts.items():
        selected = part_id in chosen
        expected = selected_tint(view.colour) if selected else view.colour
        assert view.actor.prop.color.float_rgb == pytest.approx(expected, abs=1e-2)
        edges = view.edges.GetProperty()
        assert edges.GetColor() == pytest.approx(
            SELECTED_COLOUR if selected else edge_colour(view.colour)
        )
        assert edges.GetLineWidth() == (EDGE_WIDTH + 1 if selected else EDGE_WIDTH)
        assert (view.silhouette is not None) == selected
        if view.silhouette is not None:
            assert view.silhouette.GetProperty().GetColor() == pytest.approx(SELECTED_COLOUR)
            assert renderer.GetActors().IsItemPresent(view.silhouette)
    outline = viewport.parts[items[0].part_id].silhouette
    viewport.sync(items[1:])  # a removed part leaves the highlight, with its outline
    assert viewport.highlighted == {items[3].part_id}
    assert not renderer.GetActors().IsItemPresent(outline)
    viewport.highlight(())
    assert all(view.silhouette is None for view in viewport.parts.values())


def test_every_part_has_edges_placed_and_hidden_with_it(
    viewport: Viewport, servo: LoadedStep
) -> None:
    items = displays(servo)
    viewport.sync(items)
    for display in items:
        view = viewport.parts[display.part_id]
        assert not view.edges.GetPickable()
        assert view.edges.GetMapper().GetInput().GetNumberOfLines() > 0
        assert np.allclose(_matrix(view.edges), display.transform)
    moved = items[0]
    shifted = moved.transform.copy()
    shifted[:3, 3] += (0.05, 0.0, 0.0)
    viewport.highlight({moved.part_id})
    viewport.sync([PartDisplay(**{**moved.__dict__, "transform": shifted}), *items[1:]])
    view = viewport.parts[moved.part_id]
    assert np.allclose(_matrix(view.edges), shifted)
    assert view.silhouette is not None and np.allclose(_matrix(view.silhouette), shifted)
    viewport.set_visible({items[1].part_id})
    assert not view.edges.GetVisibility() and not view.silhouette.GetVisibility()
    assert viewport.parts[items[1].part_id].edges.GetVisibility()
    viewport.set_visible(None)
    assert view.edges.GetVisibility()


def test_options_change_edges_headlight_and_selection_look(
    viewport: Viewport, servo: LoadedStep
) -> None:
    items = displays(servo)
    viewport.sync(items)
    chosen, other = items[0].part_id, items[1].part_id
    viewport.highlight({chosen})
    red = (1.0, 0.0, 0.0)
    viewport.set_options(
        ViewOptions(
            show_edges=False,
            edge_width=2.0,
            headlight=False,
            headlight_intensity=0.6,
            selection_style="outline",
            selection_colour=red,
        )
    )
    selected, plain = viewport.parts[chosen], viewport.parts[other]
    assert not plain.edges.GetVisibility()
    assert selected.edges.GetVisibility()  # the outline needs them
    assert selected.edges.GetProperty().GetLineWidth() == 3.0
    assert selected.actor.prop.color.float_rgb == pytest.approx(selected.colour, abs=1e-2)
    assert selected.silhouette is not None
    assert selected.silhouette.GetProperty().GetColor() == pytest.approx(red)
    assert not viewport.headlight.on and viewport.headlight.intensity == 0.6
    viewport.set_options(ViewOptions(selection_style="solid", selection_colour=red))
    assert selected.actor.prop.color.float_rgb == pytest.approx(red, abs=1e-2)
    assert selected.silhouette is None
    assert plain.edges.GetVisibility() and viewport.headlight.on
    viewport.set_options(ViewOptions(tint=1.0, selection_colour=red))
    assert selected.actor.prop.color.float_rgb == pytest.approx(red, abs=1e-2)
    assert selected.silhouette is not None


def test_a_headlight_is_added(viewport: Viewport) -> None:
    assert viewport.headlight.is_headlight
    assert viewport.headlight in viewport.plotter.renderer.lights


def _matrix(actor: object) -> np.ndarray:
    m = actor.GetUserMatrix()  # type: ignore[attr-defined]
    return np.array([[m.GetElement(i, j) for j in range(4)] for i in range(4)])


def test_pick_part_at_its_projected_centre(
    qtbot: QtBot, viewport: Viewport, servo: LoadedStep
) -> None:
    from vtkmodules.vtkRenderingCore import vtkCoordinate

    viewport.resize(800, 600)
    viewport.show()
    qtbot.waitExposed(viewport)
    items = displays(servo)
    viewport.sync(items)
    viewport.reset_camera()
    housing = max(items, key=lambda d: d.mesh.triangle_count)
    centre = viewport.parts[housing.part_id].actor.GetCenter()
    coordinate = vtkCoordinate()
    coordinate.SetCoordinateSystemToWorld()
    coordinate.SetValue(*centre)
    x, y = coordinate.GetComputedDisplayValue(viewport.plotter.renderer)
    picked = viewport.pick_part(x, y)
    assert picked in viewport.parts
    assert viewport.pick_part(1, 1) is None  # the background corner
    received: list[tuple[object, bool]] = []
    viewport.clicked.connect(lambda hit, add: received.append((hit and hit.part_id, add)))
    interactor = viewport.plotter.iren.interactor
    interactor.SetEventInformation(x, y, 0, 0)
    viewport._on_left_press()
    viewport._on_left_release()
    interactor.SetEventInformation(x, y, 1, 0)  # Ctrl held
    viewport._on_left_press()
    viewport._on_left_release()
    interactor.SetEventInformation(x, y, 0, 0)
    viewport._on_left_press()
    interactor.SetEventInformation(x + 20, y, 0, 0)  # a drag, not a click
    viewport._on_left_release()
    assert received == [(picked, False), (picked, True)]


def test_reset_camera_frames_everything(viewport: Viewport, servo: LoadedStep) -> None:
    viewport.sync(displays(servo))
    viewport.reset_camera()
    bounds = viewport.scene_bounds()
    assert bounds is not None
    camera = viewport.plotter.camera
    centre = (bounds[0::2] + bounds[1::2]) / 2
    assert np.allclose(camera.focal_point, centre, atol=1e-9)
    direction = np.subtract(camera.position, camera.focal_point)
    expected = np.array([-1.0, -1.0, 1.0]) / math.sqrt(3)
    assert np.allclose(direction / np.linalg.norm(direction), expected, atol=1e-6)
    radius = np.linalg.norm(bounds[1::2] - bounds[0::2]) / 2
    half_angle = math.radians(camera.view_angle) / 2
    assert np.linalg.norm(direction) * math.sin(half_angle) >= radius * 0.99
    near, far = camera.clipping_range
    assert near < np.linalg.norm(direction) - radius and far > np.linalg.norm(direction) + radius


def test_camera_state_round_trip(viewport: Viewport, servo: LoadedStep) -> None:
    viewport.sync(displays(servo))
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


def _box_display() -> PartDisplay:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox

    from rigidforge.importers.tessellation import tessellate

    mesh = tessellate(BRepPrimAPI_MakeBox(0.04, 0.03, 0.02).Shape())
    return PartDisplay(uuid.uuid4(), "box", "box", mesh, None, np.eye(4))


def _shown(viewport: Viewport, qtbot: QtBot) -> None:
    viewport.resize(800, 600)
    viewport.show()
    qtbot.waitExposed(viewport)


def test_pick_reports_the_face_under_the_cursor(qtbot: QtBot, viewport: Viewport) -> None:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox

    from rigidforge.importers.faces import describe_faces

    _shown(viewport, qtbot)
    box = _box_display()
    viewport.sync([box])
    viewport.plotter.view_xy()  # looking down -z: the top face (z = 0.02) faces the camera
    viewport.plotter.reset_camera()
    x, y = (int(v / 2) for v in viewport.plotter.window_size)
    hit = viewport.pick(x, y)
    assert isinstance(hit, Pick) and hit.part_id == box.part_id
    faces = describe_faces(BRepPrimAPI_MakeBox(0.04, 0.03, 0.02).Shape())
    top = faces[hit.face_id]
    assert top.direction == pytest.approx((0, 0, 1))
    assert hit.point[2] == pytest.approx(0.02, abs=1e-6)


def test_show_face_overlays_one_face_with_its_aid(viewport: Viewport) -> None:
    from rigidforge.importers.faces import FaceInfo, SurfaceKind

    box = _box_display()
    viewport.sync([box])
    face = int(box.mesh.face_id[0])
    info = FaceInfo(
        face, SurfaceKind.PLANE, 1e-4, (0.0, 0.0, 0.0), (0.0, 0.0, 0.0), (0.0, 0.0, 1.0)
    )
    assert viewport.show_face(box.part_id, face, info)
    actors = viewport.plotter.renderer.actors
    overlay = actors["picked_face"]
    assert overlay.mapper.dataset.n_cells == int(np.sum(box.mesh.face_id == face))
    assert not overlay.GetPickable() and viewport.face_aid is not None
    assert viewport.face_aid.GetMapper().GetInput().n_points > 0
    assert not viewport.face_aid.GetMapper().GetScalarVisibility()
    assert viewport.shown_face == (box.part_id, face)
    assert not viewport.show_face(box.part_id, 999)
    assert "picked_face" not in viewport.plotter.renderer.actors
    viewport.show_face(box.part_id, face)  # no info: overlay only
    assert viewport.face_aid is None
    viewport.sync([])  # removing the part removes its face overlay
    assert viewport.shown_face is None and "picked_face" not in viewport.plotter.renderer.actors
    assert viewport.face_aid is None


def test_link_origin_triads_follow_the_option_and_selection(
    viewport: Viewport, servo: LoadedStep
) -> None:
    viewport.sync(displays(servo))
    a, b = uuid.uuid4(), uuid.uuid4()
    frame_b = np.eye(4)
    frame_b[:3, 3] = (0.01, 0.02, 0.03)
    viewport.set_link_origins({a: np.eye(4), b: frame_b})
    assert viewport.origin_count == 0 and not viewport.show_link_origins
    viewport.set_show_link_origins(True)
    assert viewport.origin_count == 2 and len(viewport._origin_actors) == 1
    points = viewport._origin_actors[0].GetMapper().GetInput().GetPoints()
    starts = {
        tuple(np.round(points.GetPoint(i), 9)) for i in range(0, points.GetNumberOfPoints(), 2)
    }
    assert (0.01, 0.02, 0.03) in starts and (0.0, 0.0, 0.0) in starts
    viewport.set_link_origins({a: np.eye(4), b: frame_b}, selected={b})
    assert len(viewport._origin_actors) == 2  # the selected link in its own, thicker actor
    viewport.set_show_link_origins(False)
    assert viewport.origin_count == 0 and viewport._origin_actors == []


def test_joint_motion_axis_is_white_and_drawn_above_the_triad(viewport: Viewport) -> None:
    from rigidforge.app.theme import JOINT_AXIS_COLOUR
    from rigidforge.viewport.scene import JointDisplay

    moving, fixed = uuid.uuid4(), uuid.uuid4()
    viewport.sync_joints(
        [
            JointDisplay(moving, np.eye(4), (0.0, 0.0, 1.0)),
            JointDisplay(fixed, np.eye(4), (0.0, 0.0, 0.0)),
        ]
    )
    assert set(viewport.joints) == {moving, fixed} and set(viewport.joint_axes) == {moving}
    axis = viewport.joint_axes[moving]
    assert tuple(axis.GetProperty().GetColor()) == pytest.approx(JOINT_AXIS_COLOUR)
    axis_layer = viewport._axis_layer
    assert axis_layer.GetLayer() > viewport._overlay.GetLayer()  # drawn after the triads
    assert axis_layer.GetActors().IsItemPresent(axis)
    assert viewport._overlay.GetActors().IsItemPresent(viewport.joints[moving])
    width = axis.GetProperty().GetLineWidth()
    viewport.highlight_joints({moving})
    assert axis.GetProperty().GetLineWidth() > width
    viewport.sync_joints([])
    assert viewport.joints == {} and viewport.joint_axes == {}
    assert axis_layer.GetActors().GetNumberOfItems() == 0


def test_joints_can_show_only_their_motion_axis(viewport: Viewport) -> None:
    from rigidforge.app.theme import ViewOptions
    from rigidforge.viewport.scene import JointDisplay

    moving, fixed = uuid.uuid4(), uuid.uuid4()
    viewport.sync_joints(
        [
            JointDisplay(moving, np.eye(4), (0.0, 0.0, 1.0)),
            JointDisplay(fixed, np.eye(4), (0.0, 0.0, 0.0)),
        ]
    )
    assert all(actor.GetVisibility() for actor in viewport.joints.values())
    viewport.set_options(ViewOptions(joint_glyph="axis"))
    assert not any(actor.GetVisibility() for actor in viewport.joints.values())
    assert viewport.joint_axes[moving].GetVisibility()  # the white axis stays
    viewport.highlight_joints({fixed})  # a selected joint shows its frame
    assert viewport.joints[fixed].GetVisibility() and not viewport.joints[moving].GetVisibility()
    viewport.sync_joints(
        [JointDisplay(moving, np.eye(4), (0.0, 0.0, 1.0))]
    )  # redrawn: the option holds
    assert not viewport.joints[moving].GetVisibility()
    viewport.set_options(ViewOptions())
    assert viewport.joints[moving].GetVisibility()


def test_joint_origin_spheres_follow_frames_selection_and_option(
    viewport: Viewport, servo: LoadedStep
) -> None:
    from rigidforge.app.theme import JOINT_ORIGIN_COLOUR

    viewport.sync(displays(servo))
    a, b = uuid.uuid4(), uuid.uuid4()
    frame_b = np.eye(4)
    frame_b[:3, 3] = (0.01, 0.0, 0.0)
    viewport.sync_joint_origins({a: np.eye(4), b: frame_b}, selected={b})
    assert set(viewport.origin_spheres) == {a, b}
    colour = viewport.origin_spheres[a].GetProperty().GetColor()
    assert tuple(colour) == pytest.approx(JOINT_ORIGIN_COLOUR)
    selected = viewport.origin_spheres[b].GetProperty().GetColor()
    assert tuple(selected) == pytest.approx(SELECTED_MARKER_COLOUR)
    assert viewport._overlay.GetActors().IsItemPresent(viewport.origin_spheres[a])
    centre = viewport.origin_spheres[b].GetCenter()
    assert centre == pytest.approx((0.01, 0.0, 0.0), abs=1e-9)
    viewport.set_show_joint_origins(False)
    assert viewport.origin_spheres == {}
    viewport.set_show_joint_origins(True)
    assert set(viewport.origin_spheres) == {a, b}
    viewport.sync_joint_origins({})
    assert viewport.origin_spheres == {}


def test_link_origin_spheres_are_picked_before_the_parts(qtbot: QtBot, viewport: Viewport) -> None:
    from vtkmodules.vtkRenderingCore import vtkCoordinate

    from rigidforge.app.theme import LINK_ORIGIN_COLOUR
    from rigidforge.viewport.widget import OriginPick

    _shown(viewport, qtbot)
    box = _box_display()
    viewport.sync([box])
    viewport.plotter.view_xy()
    viewport.plotter.reset_camera()
    link, other = uuid.uuid4(), uuid.uuid4()
    frame = np.eye(4)
    frame[:3, 3] = (0.02, 0.015, 0.01)  # inside the box: the sphere still wins
    viewport.set_link_origins({link: frame, other: np.eye(4)}, selected={other})
    assert viewport.link_spheres == {}  # only with Show Link Origins
    viewport.set_show_link_origins(True)
    assert set(viewport.link_spheres) == {link, other}
    colour = viewport.link_spheres[link].GetProperty().GetColor()
    assert tuple(colour) == pytest.approx(LINK_ORIGIN_COLOUR)
    selected = viewport.link_spheres[other].GetProperty().GetColor()
    assert tuple(selected) == pytest.approx(SELECTED_MARKER_COLOUR)
    coordinate = vtkCoordinate()
    coordinate.SetCoordinateSystemToWorld()
    coordinate.SetValue(0.02, 0.015, 0.01)
    x, y = coordinate.GetComputedDisplayValue(viewport.plotter.renderer)
    assert viewport.pick(x, y) == OriginPick(link, link=True)
    viewport.set_show_link_origins(False)
    assert viewport.link_spheres == {}
    hit = viewport.pick(x, y)
    assert isinstance(hit, Pick) and hit.part_id == box.part_id


def test_a_near_miss_still_picks_the_origin_sphere(qtbot: QtBot, viewport: Viewport) -> None:
    """A joint origin sits on the face it snapped from: a click just beside its sphere must
    pick the origin, not that face (whose snap ignores the origin's rotation)."""
    from vtkmodules.vtkRenderingCore import vtkCoordinate

    from rigidforge.viewport.widget import ORIGIN_PICK_SLOP_PX, OriginPick

    _shown(viewport, qtbot)
    box = _box_display()
    viewport.sync([box])
    viewport.plotter.view_xy()
    viewport.plotter.reset_camera()
    origin = uuid.uuid4()
    frame = np.eye(4)
    frame[:3, 3] = (0.02, 0.015, 0.02)  # on the top face
    viewport.sync_joint_origins({origin: frame})
    coordinate = vtkCoordinate()
    coordinate.SetCoordinateSystemToWorld()
    coordinate.SetValue(*frame[:3, 3])
    cx, cy = coordinate.GetComputedDoubleDisplayValue(viewport.plotter.renderer)
    bounds = viewport.origin_spheres[origin].GetBounds()
    coordinate.SetValue(frame[0, 3] + (bounds[1] - bounds[0]) / 2, frame[1, 3], frame[2, 3])
    ex, _ = coordinate.GetComputedDoubleDisplayValue(viewport.plotter.renderer)
    radius_px = abs(ex - cx)
    near = round(cx + radius_px + ORIGIN_PICK_SLOP_PX - 2)
    assert viewport.pick(near, round(cy)) == OriginPick(origin)
    far = round(cx + radius_px + ORIGIN_PICK_SLOP_PX + 15)
    hit = viewport.pick(far, round(cy))
    assert isinstance(hit, Pick) and hit.part_id == box.part_id


def test_hovering_emits_and_draws_the_outline_and_snap_points(
    qtbot: QtBot, viewport: Viewport
) -> None:
    from rigidforge.viewport.widget import Hover

    _shown(viewport, qtbot)
    viewport.sync([_box_display()])
    iren = viewport.plotter.iren.interactor
    iren.SetEventPosition(5, 5)
    viewport._on_mouse_move()  # off: nothing
    assert not viewport._hover_timer.isActive()  # pyright: ignore[reportPrivateUsage]
    viewport.set_hover_enabled(True)
    with qtbot.waitSignal(viewport.hovered, timeout=2000) as blocker:
        viewport._on_mouse_move()
    assert blocker.args is not None
    hover = blocker.args[0]
    assert isinstance(hover, Hover) and (hover.x, hover.y) == (5, 5)
    edges = np.array([[[0, 0, 0], [0.01, 0, 0]], [[0.01, 0, 0], [0.01, 0.01, 0]]], dtype=float)
    viewport.show_hover(edges, [(0.0, 0.0, 0.0), (0.01, 0.0, 0.0)], (0.01, 0.0, 0.0))
    assert viewport.hover_edges is not None and len(viewport.snap_actors) == 2
    big = viewport.snap_actors[-1].GetBounds()  # the active point, drawn last and larger
    small = viewport.snap_actors[0].GetBounds()
    assert big[1] - big[0] > small[1] - small[0]
    viewport.set_hover_enabled(False)
    assert viewport.hover_edges is None and viewport.snap_actors == []


def test_hint_text_is_settable_and_hidden_while_parts_show(
    viewport: Viewport, servo: LoadedStep
) -> None:
    from rigidforge.viewport.widget import EMPTY_HINT

    assert viewport.hint == EMPTY_HINT and _hint_shown(viewport)
    viewport.set_hint("Loading...")
    assert viewport.hint == "Loading..." and _hint_shown(viewport)
    viewport.set_hint(None)
    assert not _hint_shown(viewport)
    viewport.set_hint("Loading...")
    viewport.sync(displays(servo))
    assert not _hint_shown(viewport)  # parts are drawn
    viewport.clear()
    assert _hint_shown(viewport)


def test_camera_options_set_projection_and_rotate_style(
    viewport: Viewport, servo: LoadedStep
) -> None:
    viewport.sync(displays(servo))
    viewport.reset_camera()
    state = viewport.camera_state()
    viewport.set_options(ViewOptions(projection="orthographic", rotate_style="turntable"))
    camera = viewport.plotter.camera
    assert camera.parallel_projection and camera.parallel_scale > 0
    assert viewport.rotate_style == "turntable"
    assert viewport.set_camera_state(state)  # saved in perspective: the setting wins
    assert camera.parallel_projection
    viewport.set_options(ViewOptions())
    assert not camera.parallel_projection and viewport.rotate_style == "trackball"


def test_ortho_faces_switches_on_a_face_and_back_on_orbit(
    qtbot: QtBot, viewport: Viewport, servo: LoadedStep
) -> None:
    """Fusion 360's Perspective with Ortho Faces: a face click shows no perspective."""
    _shown(viewport, qtbot)  # a sized window: the trackball divides by its size
    viewport.sync(displays(servo))
    viewport.reset_camera()
    camera = viewport.plotter.camera
    assert viewport.options.projection == "ortho_faces" and not camera.parallel_projection
    distance = camera.distance
    half = math.tan(math.radians(camera.view_angle) / 2)
    viewport.look_from((0, -1, 0))  # FRONT
    assert camera.parallel_projection and viewport.face_ortho
    assert camera.parallel_scale == pytest.approx(distance * half)  # same size in view
    camera.parallel_scale = camera.parallel_scale / 2  # zoom in while orthographic
    viewport.look_from((1, -1, 1))  # a corner: perspective again, as zoomed
    assert not camera.parallel_projection and not viewport.face_ortho
    assert camera.distance == pytest.approx(distance / 2)
    viewport.look_from((1, 0, 0))  # RIGHT
    assert camera.parallel_projection
    _drag(viewport, 8, 0, steps=3)  # orbiting leaves the face: perspective
    assert not camera.parallel_projection and not viewport.face_ortho
    viewport.look_from((0, 0, 1))
    viewport.reset_camera()  # Home is a corner view: perspective
    assert not camera.parallel_projection


def test_plain_perspective_stays_perspective_on_faces(
    viewport: Viewport, servo: LoadedStep
) -> None:
    viewport.sync(displays(servo))
    viewport.set_options(ViewOptions(projection="perspective"))
    viewport.look_from((0, -1, 0))
    assert not viewport.plotter.camera.parallel_projection
    viewport.set_options(ViewOptions(projection="orthographic"))
    viewport.look_from((1, -1, 1))  # orthographic everywhere, corners too
    assert viewport.plotter.camera.parallel_projection


def test_default_view_points_x_to_the_upper_right_with_the_cube_up_there(
    qtbot: QtBot, viewport: Viewport, servo: LoadedStep
) -> None:
    from vtkmodules.vtkRenderingCore import vtkCoordinate

    _shown(viewport, qtbot)
    viewport.sync(displays(servo))
    viewport.reset_camera()
    renderer = viewport.plotter.renderer

    def screen(point: tuple[float, float, float]) -> np.ndarray:
        coordinate = vtkCoordinate()
        coordinate.SetCoordinateSystemToWorld()
        coordinate.SetValue(*point)
        return np.array(coordinate.GetComputedDoubleDisplayValue(renderer))

    centre = np.asarray(viewport.plotter.camera.focal_point)
    origin = screen(tuple(centre))
    x = screen(tuple(np.add(centre, (0.01, 0.0, 0.0)))) - origin
    y = screen(tuple(np.add(centre, (0.0, 0.01, 0.0)))) - origin
    z = screen(tuple(np.add(centre, (0.0, 0.0, 0.01)))) - origin
    assert x[0] > 0 and x[1] > 0  # display y grows upward: upper right
    assert y[0] < 0 and y[1] > 0  # upper left
    assert abs(z[0]) < 1e-6 and z[1] > 0  # straight up
    viewport.view_cube.follow(viewport.plotter.camera)
    x0, y0, x1, y1 = viewport.view_cube.renderer.GetViewport()
    assert x1 > 0.98 and y1 > 0.98 and x0 > 0.5 and y0 > 0.5  # the upper right corner


def _drag(viewport: Viewport, dx: int, dy: int, steps: int = 40) -> None:
    iren = viewport.plotter.iren.interactor
    x, y = 200, 150
    iren.SetEventInformation(x, y)
    iren.InvokeEvent("LeftButtonPressEvent")
    for _ in range(steps):
        x, y = x + dx, y + dy
        iren.SetEventInformation(x, y)
        iren.InvokeEvent("MouseMoveEvent")
    iren.InvokeEvent("LeftButtonReleaseEvent")


def _view_direction(viewport: Viewport) -> np.ndarray:
    camera = viewport.plotter.camera
    direction = np.subtract(camera.focal_point, camera.position)
    return direction / np.linalg.norm(direction)


@pytest.mark.parametrize("style", ["trackball", "turntable"])
def test_vtk_and_pyvista_keys_do_nothing_in_the_viewport(
    viewport: Viewport, servo: LoadedStep, style: str
) -> None:
    """r (reset camera), w (wireframe) and pyvista's v and + must not act: only the
    window's shortcuts do (M2 task 18 follow-up)."""
    viewport.sync(displays(servo))
    viewport.set_options(ViewOptions(rotate_style=style))  # type: ignore[arg-type]
    viewport.reset_camera()
    camera = viewport.plotter.camera
    camera.azimuth = 40.0
    before = viewport.camera_state()
    iren = viewport.plotter.iren.interactor
    for key in ("r", "w", "v", "s", "3", "plus"):
        iren.SetKeyCode(key[0] if len(key) == 1 else "+")
        iren.SetKeySym(key)
        iren.InvokeEvent("KeyPressEvent")
        iren.InvokeEvent("CharEvent")
    assert viewport.camera_state() == before
    assert all(v.actor.prop.style == "Surface" for v in viewport.parts.values())
    assert all(v.edges.GetProperty().GetLineWidth() == EDGE_WIDTH for v in viewport.parts.values())


def test_turntable_stops_short_of_straight_down_and_up(
    viewport: Viewport, servo: LoadedStep
) -> None:
    from rigidforge.viewport.widget import TURNTABLE_MARGIN_DEG

    viewport.sync(displays(servo))
    viewport.reset_camera()
    viewport.set_options(ViewOptions(rotate_style="turntable"))
    limit = math.cos(math.radians(TURNTABLE_MARGIN_DEG))
    for dy in (12, -12):
        _drag(viewport, 0, dy)
        direction = _view_direction(viewport)
        assert abs(direction[2]) == pytest.approx(limit, abs=1e-6)
        assert viewport.plotter.camera.up == pytest.approx((0.0, 0.0, 1.0))
    _drag(viewport, 10, 0)  # sideways orbits about z: the height stays
    assert abs(_view_direction(viewport)[2]) == pytest.approx(limit, abs=1e-6)


def test_switching_to_turntable_stands_the_camera_upright(
    viewport: Viewport, servo: LoadedStep
) -> None:
    from rigidforge.viewport.widget import TURNTABLE_MARGIN_DEG

    viewport.sync(displays(servo))
    viewport.plotter.view_xy()  # looking straight down, y up on screen
    viewport.set_options(ViewOptions(rotate_style="turntable"))
    direction = _view_direction(viewport)
    assert direction[2] == pytest.approx(-math.cos(math.radians(TURNTABLE_MARGIN_DEG)))
    assert viewport.plotter.camera.up == pytest.approx((0.0, 0.0, 1.0))


def _cube_centre(viewport: Viewport) -> tuple[int, int]:
    width, height = viewport.plotter.render_window.GetSize()
    x0, y0, x1, y1 = viewport.view_cube.renderer.GetViewport()
    return int((x0 + x1) / 2 * width), int((y0 + y1) / 2 * height)


def test_view_cube_follows_the_camera_and_picks_the_region_in_front(
    qtbot: QtBot, viewport: Viewport, servo: LoadedStep
) -> None:
    from rigidforge.viewport.view_cube import REGIONS

    _shown(viewport, qtbot)
    viewport.sync(displays(servo))
    viewport.reset_camera()
    viewport.plotter.render()
    cube = viewport.view_cube.renderer.GetActiveCamera()
    own = np.subtract(cube.GetPosition(), cube.GetFocalPoint())
    main = _view_direction(viewport)
    assert np.allclose(own / np.linalg.norm(own), -main, atol=1e-9)
    region = viewport._cube_region(*_cube_centre(viewport))
    assert region is not None and REGIONS[region] == (-1, -1, 1)  # the corner facing us
    assert viewport._cube_region(5, 5) is None  # far from the corner


def test_clicking_the_view_cube_turns_the_camera_not_the_selection(
    qtbot: QtBot, viewport: Viewport, servo: LoadedStep
) -> None:
    _shown(viewport, qtbot)
    viewport.sync(displays(servo))
    viewport.reset_camera()
    viewport.plotter.render()
    focal = np.asarray(viewport.plotter.camera.focal_point)
    clicks: list[object] = []
    viewport.clicked.connect(lambda pick, _additive: clicks.append(pick))
    iren = viewport.plotter.iren.interactor
    viewport.look_from((0, 0, 1))  # top: the cube shows its TOP face in the middle
    viewport.plotter.render()
    viewport.look_from((1, 0, 0))
    viewport.plotter.render()
    x, y = _cube_centre(viewport)
    iren.SetEventInformation(x, y)
    viewport._on_mouse_move()
    hovered = viewport.view_cube.hovered
    assert hovered is not None
    iren.InvokeEvent("LeftButtonPressEvent")
    iren.InvokeEvent("LeftButtonReleaseEvent")
    assert clicks == []  # the cube took the click
    assert _view_direction(viewport) == pytest.approx((-1.0, 0.0, 0.0), abs=1e-6)
    assert np.allclose(viewport.plotter.camera.focal_point, focal)


def test_looking_from_each_kind_of_region(viewport: Viewport, servo: LoadedStep) -> None:
    viewport.sync(displays(servo))
    viewport.reset_camera()
    distance = viewport.plotter.camera.distance
    viewport.look_from((0, 0, 1))  # top: straight down, +y up on screen
    assert _view_direction(viewport) == pytest.approx((0.0, 0.0, -1.0))
    assert viewport.plotter.camera.up == pytest.approx((0.0, 1.0, 0.0))
    viewport.look_from((1, -1, 0))  # an edge: between front and right, level
    assert _view_direction(viewport) == pytest.approx((-1 / math.sqrt(2), 1 / math.sqrt(2), 0.0))
    assert viewport.plotter.camera.up == pytest.approx((0.0, 0.0, 1.0))
    assert viewport.plotter.camera.distance == pytest.approx(distance)
    viewport.set_options(ViewOptions(rotate_style="turntable"))
    viewport.look_from((0, 0, -1))  # bottom, with the turntable: stops at its margin
    from rigidforge.viewport.widget import TURNTABLE_MARGIN_DEG

    z = _view_direction(viewport)[2]
    assert z == pytest.approx(math.cos(math.radians(TURNTABLE_MARGIN_DEG)))


def test_ortho_faces_leaves_the_face_on_a_turntable_orbit_but_not_a_click(
    qtbot: QtBot, viewport: Viewport, servo: LoadedStep
) -> None:
    _shown(viewport, qtbot)
    viewport.sync(displays(servo))
    viewport.set_options(ViewOptions(rotate_style="turntable"))
    viewport.look_from((0, -1, 0))
    camera = viewport.plotter.camera
    assert camera.parallel_projection
    _drag(viewport, 1, 0, steps=2)  # within the click slop: still the face view
    assert camera.parallel_projection and viewport.face_ortho
    _drag(viewport, 6, 0, steps=3)
    assert not camera.parallel_projection and not viewport.face_ortho


def _ray_hits(viewport: Viewport, x: int, y: int) -> bool:
    """Whether the ray through display point (x, y) crosses any shown part's triangles
    (an exact ray cast, independent of the picker)."""
    from vtkmodules.vtkCommonCore import vtkPoints
    from vtkmodules.vtkFiltersGeneral import vtkOBBTree

    renderer = viewport.plotter.renderer
    ends = []
    for depth in (0.0, 1.0):
        renderer.SetDisplayPoint(x, y, depth)
        renderer.DisplayToWorld()
        world = renderer.GetWorldPoint()
        ends.append([world[i] / world[3] for i in range(3)])
    for view in viewport.parts.values():
        matrix = np.array(
            [[view.actor.GetMatrix().GetElement(i, j) for j in range(4)] for i in range(4)]
        )
        tree = vtkOBBTree()
        tree.SetDataSet(view.actor.mapper.dataset.transform(matrix, inplace=False))
        tree.BuildLocator()
        points = vtkPoints()
        if tree.IntersectWithLine(ends[0], ends[1], points, None) and points.GetNumberOfPoints():
            return True
    return False


def test_a_click_beside_the_parts_picks_nothing(
    qtbot: QtBot, viewport: Viewport, servo: LoadedStep
) -> None:
    """M4 task 9, item 4: a click on empty space beside small parts (millimetre triangles)
    picked a part, because the picker's tolerance accepted triangles far from the ray."""
    _shown(viewport, qtbot)
    viewport.sync(displays(servo))
    viewport.reset_camera()
    width, height = viewport.plotter.window_size
    wrong = [
        (x, y)
        for x in range(4, width, width // 16)
        for y in range(4, height, height // 12)
        if isinstance(viewport.pick(x, y), Pick) != _ray_hits(viewport, x, y)
    ]
    assert wrong == []
