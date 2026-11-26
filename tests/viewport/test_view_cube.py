"""View cube geometry and views (M2 task 19), without rendering."""

import numpy as np
import pytest

pytest.importorskip("pyvista")

from rigidforge.viewport.view_cube import (
    FACE_LABELS,
    REGION,
    REGIONS,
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


def test_cube_cells_point_toward_their_region_and_out() -> None:
    mesh = cube_mesh()
    regions = np.asarray(mesh.cell_data[REGION])
    assert mesh.n_cells == 6 * 9 * 2 and set(regions) == set(range(26))
    centres = mesh.cell_centers().points
    directions = np.array([REGIONS[r] for r in regions], dtype=np.float64)
    assert np.all(np.einsum("ij,ij->i", centres, directions) > 0)
    normals = mesh.compute_normals(
        cell_normals=True, point_normals=False, consistent_normals=False
    ).cell_data["Normals"]
    assert np.all(np.einsum("ij,ij->i", normals, centres) > 0)  # outward
    corner_cells = [k for k, r in enumerate(regions) if REGIONS[r] == (1, 1, 1)]
    assert len(corner_cells) == 6  # one small square on each of the three faces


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
