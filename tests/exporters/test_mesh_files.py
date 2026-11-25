"""Mesh files in exports (M2 task 14): STL and COLLADA writers, and meshes from the B-Rep."""

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from rigidforge.core.colour import linear_to_srgb
from rigidforge.core.model import RobotModel
from rigidforge.exporters.mesh_files import dae_bytes, stl_bytes
from rigidforge.jobs import export_model
from rigidforge.pipeline import build_project, check_mjcf, export_project, link_meshes

type Leg = tuple[Path, RobotModel]

DATA = Path(__file__).parent.parent / "data" / "hexapod-leg"
TETRA = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], float)
TETRA_FACES = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]])


def test_stl_is_binary_with_outward_normals() -> None:
    import trimesh

    data = stl_bytes(TETRA, TETRA_FACES)
    assert len(data) == 84 + 50 * 4
    assert int.from_bytes(data[80:84], "little") == 4
    first_normal = np.frombuffer(data[84:96], "<f4")
    np.testing.assert_allclose(first_normal, [0, 0, -1])
    mesh: Any = trimesh.load(trimesh.util.wrap_as_stream(data), file_type="stl")
    assert mesh.is_volume
    assert mesh.volume == pytest.approx(1 / 6)
    assert stl_bytes(TETRA, TETRA_FACES) == data


def test_collada_holds_the_mesh_and_colour() -> None:
    import collada
    import trimesh

    data = dae_bytes(TETRA, TETRA_FACES, "tetra", (0.2, 0.4, 0.6, 1.0))
    assert data == dae_bytes(TETRA, TETRA_FACES, "tetra", (0.2, 0.4, 0.6, 1.0))
    doc: Any = collada.Collada(trimesh.util.wrap_as_stream(data))
    assert doc.assetInfo.unitmeter == 1.0
    assert doc.assetInfo.upaxis == "Z_UP"
    triangles = doc.geometries[0].primitives[0]
    assert len(triangles) == 4
    np.testing.assert_allclose(doc.effects[0].diffuse, (0.2, 0.4, 0.6, 1.0))
    mesh: Any = trimesh.load(trimesh.util.wrap_as_stream(data), file_type="dae", force="mesh")
    assert mesh.volume == pytest.approx(1 / 6)


@pytest.fixture(scope="module")
def leg_link(tmp_path_factory: pytest.TempPathFactory) -> Leg:
    project = tmp_path_factory.mktemp("p") / "coxa.rforge"
    return project, build_project(DATA / "coxa-link.step", project)


def test_export_writes_meshes_mujoco_and_urdf_load(leg_link: Leg, tmp_path: Path) -> None:
    import yourdfpy

    project, model = leg_link
    result = export_project(model, project, tmp_path, ["urdf", "mjcf"], meshes=True)
    meshes = sorted(p for p in result.written if p.parent.name == "meshes")
    assert meshes and all(p.suffix == ".stl" for p in meshes)
    assert len(meshes) == len(model.parts)  # every part here has its own geometry key
    xml = tmp_path / f"{model.name}.xml"
    assert check_mjcf(xml) is None
    mujoco: Any = pytest.importorskip("mujoco")
    m = mujoco.MjModel.from_xml_path(str(xml))
    assert m.nmesh == len(meshes)
    urdf = yourdfpy.URDF.load(str(tmp_path / f"{model.name}.urdf"))
    assert len(urdf.scene.geometry) == len(model.parts)

    again = tmp_path / "again"
    export_project(model, project, again, ["urdf", "mjcf"], meshes=True)
    for path in result.written:
        assert (again / path.relative_to(tmp_path)).read_bytes() == path.read_bytes()


def test_flags_choose_visual_and_collision(leg_link: Leg) -> None:
    project, model = leg_link
    model = model.model_copy(deep=True)
    model.parts[0].visual = False
    model.parts[1].collision = False
    model.parts[2].visual = model.parts[2].collision = False
    built = link_meshes(model, project)
    visual = {r.uri for refs in built.visuals.values() for r in refs}
    collision = {r.uri for refs in built.collisions.values() for r in refs}
    assert len(visual) == len(model.parts) - 2
    assert len(collision) == len(model.parts) - 2
    assert not any(model.parts[2].name.replace("/", "_") in uri for uri in built.files)


def test_collada_visuals_for_urdf_keep_mjcf_on_stl(leg_link: Leg, tmp_path: Path) -> None:
    project, model = leg_link
    result = export_project(
        model, project, tmp_path, ["urdf", "mjcf"], meshes=True, urdf_visual_format="dae"
    )
    urdf = (tmp_path / f"{model.name}.urdf").read_text()
    xml = (tmp_path / f"{model.name}.xml").read_text()
    assert ".dae" in urdf and ".stl" in urdf  # visuals COLLADA, collisions STL
    assert ".dae" not in xml
    assert check_mjcf(tmp_path / f"{model.name}.xml") is None
    dae = sorted(p for p in result.written if p.suffix == ".dae")
    assert len(dae) == len(model.parts)

    only_urdf = tmp_path / "urdf-only"
    for part in model.parts:
        part.collision = False
    written = export_project(
        model, project, only_urdf, ["urdf"], meshes=True, urdf_visual_format="dae"
    ).written
    assert not any(p.suffix == ".stl" for p in written)  # nothing uses STL then


def test_part_colours_are_written_as_srgb(leg_link: Leg) -> None:
    from rigidforge.importers.step import read_step

    project, model = leg_link
    built = link_meshes(model, project)
    imported = read_step(DATA / "coxa-link.step")
    colours = {p.colour for p in imported.products.values() if p.colour is not None}
    rgba = {r.rgba for refs in built.visuals.values() for r in refs if r.rgba is not None}
    assert rgba
    expected = {(*linear_to_srgb(c), 1.0) for c in colours}
    assert rgba <= expected


def test_export_job_reports_the_mujoco_check(leg_link: Leg, tmp_path: Path) -> None:
    project, model = leg_link
    outcome = export_model(model.model_dump_json(), str(project), {}, str(tmp_path), ["mjcf"], True)
    assert outcome.mjcf_checked and outcome.mujoco_error is None
    assert any(p.endswith(".xml") for p in outcome.written)
    outcome = export_model(
        model.model_dump_json(), str(project), {}, str(tmp_path), ["urdf"], False
    )
    assert not outcome.mjcf_checked
