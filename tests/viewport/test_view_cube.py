"""View cube geometry and views (M2 task 19), without rendering."""

import numpy as np
import pytest

pytest.importorskip("pyvista")

from rigidforge.viewport.view_cube import (
    FACE_LABELS,
    MARGIN,
    PIXELS,
    REGION,
    REGIONS,
    corner_viewport,
    cube_mesh,
    label_transform,
    region_kind,
    region_view,
)

pytestmark = pytest.mark.gui


def test_26_regions_of_three_kinds() -> None:
    kinds = [region_kind(d) for d in REGIONS]
    assert len(REGIONS) == 26
    assert (kinds.count("face"), kinds.count("edge"), kinds.count("corner")) == (6, 12, 8)


def test_cube_is_a_closed_chamfered_box_facing_each_view() -> None:
    mesh = cube_mesh()
    regions = np.asarray(mesh.cell_data[REGION])
    assert mesh.n_cells == 6 * 2 + 12 * 2 + 8 and set(regions) == set(range(26))
    normals = mesh.compute_normals(
        cell_normals=True, point_normals=False, consistent_normals=False
    ).cell_data["Normals"]
    directions = np.array([REGIONS[r] for r in regions], dtype=np.float64)
    directions /= np.linalg.norm(directions, axis=1)[:, None]
    assert np.allclose(normals, directions, atol=1e-9)  # each piece faces its view, outward
    cleaned = mesh.clean()
    assert cleaned.is_manifold and cleaned.n_open_edges == 0


def test_corner_stays_a_fixed_size_at_the_top_right() -> None:
    x0, y0, x1, y1 = corner_viewport(1000, 800)
    assert (x1 - x0) * 1000 == pytest.approx(PIXELS)
    assert (y1 - y0) * 800 == pytest.approx(PIXELS)
    assert (1 - x1) * 1000 == pytest.approx(MARGIN) and (1 - y1) * 800 == pytest.approx(MARGIN)
    x0, _, x1, _ = corner_viewport(1000, 800, scale=2.0)  # HiDPI: twice the device pixels
    assert (x1 - x0) * 1000 == pytest.approx(2 * PIXELS)
    x0, y0, x1, y1 = corner_viewport(150, 120)  # a tiny window: at most half of it
    assert (x1 - x0) * 150 == pytest.approx(60) and (y1 - y0) * 120 == pytest.approx(60)


def test_region_views_keep_z_up_except_top_and_bottom() -> None:
    towards, up = region_view((1, -1, 1))
    assert towards == pytest.approx(np.array([1, -1, 1]) / np.sqrt(3))
    assert up == pytest.approx((0, 0, 1))
    for top in ((0, 0, 1), (0, 0, -1)):
        assert region_view(top)[1] == pytest.approx((0, 1, 0))


@pytest.mark.parametrize("normal", list(FACE_LABELS))
def test_labels_read_from_outside(normal: tuple[int, int, int]) -> None:
    matrix = label_transform(normal)
    right, up, out = matrix[:3, 0], matrix[:3, 1], matrix[:3, 2]
    assert np.cross(right, up) == pytest.approx(out)  # not mirrored seen from outside
    assert out == pytest.approx(normal)
    assert up == pytest.approx(region_view(normal)[1])  # upright in that face's view


def test_faces_are_named_for_a_z_up_robot() -> None:
    assert FACE_LABELS[(0, 0, 1)] == "TOP" and FACE_LABELS[(0, -1, 0)] == "FRONT"
    assert FACE_LABELS[(1, 0, 0)] == "RIGHT"
