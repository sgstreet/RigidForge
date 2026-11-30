"""Mesh files in exports (M2 task 14): STL and COLLADA writers, and meshes from the B-Rep."""

from pathlib import Path
from typing import Any

import numpy as np
import pytest
from lxml import etree

from rigidforge.core.colour import linear_to_srgb
from rigidforge.core.model import CollisionShape, Density, RobotModel
from rigidforge.core.project import PROJECT_SUFFIX
from rigidforge.core.store import FolderStore
from rigidforge.exporters.mesh_files import dae_bytes, stl_bytes
from rigidforge.jobs import export_model
from rigidforge.pipeline import (
    MESH_DETAILS,
    ProjectAssets,
    build_project,
    check_mjcf,
    export_name,
    export_project,
    link_meshes,
    parse_mesh_detail,
)

type Leg = tuple[Path, RobotModel]

PRODUCTS = 14
"""Distinct products among the 39 leaves of ``coxa-link.step``."""
NAME = "coxa-link"
"""The model's name (from the STEP file), which exports take by default."""
"""The fixture project's name; exported URDF and MJCF files are named after it."""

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
    project = tmp_path_factory.mktemp("p") / f"coxa{PROJECT_SUFFIX}"
    return project, build_project(DATA / "coxa-link.step", FolderStore(project))


def test_export_writes_meshes_mujoco_and_urdf_load(leg_link: Leg, tmp_path: Path) -> None:
    import yourdfpy

    project, model = leg_link
    result = export_project(
        model,
        ProjectAssets.folder(project),
        tmp_path,
        ["urdf", "mjcf"],
        True,
        urdf_visual_format="stl",
    )
    meshes = sorted(p for p in result.written if p.parent.name == "meshes")
    assert meshes and all(p.suffix == ".stl" for p in meshes)
    products = {tuple(p.source.assembly_path) for p in model.parts}
    assert len(products) == len(model.parts)  # 39 placed leaves
    # copies of one product (the M2 screws) share a file: a mesh, and (the default collision
    # shape since schema version 8) one convex hull
    assert len(meshes) == 2 * PRODUCTS
    assert sum(1 for p in meshes if p.stem.endswith("-0")) == PRODUCTS
    xml = tmp_path / f"{NAME}.xml"
    assert check_mjcf(xml) is None
    mujoco: Any = pytest.importorskip("mujoco")
    m = mujoco.MjModel.from_xml_path(str(xml))
    assert m.nmesh == len(meshes)
    assert m.ngeom == 2 * len(model.parts)  # a visual and a collision geom per part
    urdf = yourdfpy.URDF.load(str(tmp_path / f"{NAME}.urdf"))
    assert len(urdf.scene.geometry) == len(model.parts)

    again = tmp_path / "again"
    export_project(
        model,
        ProjectAssets.folder(project),
        again,
        ["urdf", "mjcf"],
        True,
        urdf_visual_format="stl",
    )
    for path in result.written:
        assert (again / path.relative_to(tmp_path)).read_bytes() == path.read_bytes()


def test_exported_files_are_named_after_the_model_or_the_given_name(
    leg_link: Leg, tmp_path: Path
) -> None:
    """By default the model's name; front ends pass the project's (``ProjectStore.name``)."""
    project, model = leg_link
    assert model.name == NAME and export_name(model.name) == NAME
    written = export_project(
        model, ProjectAssets.folder(project), tmp_path / "a", ["urdf", "mjcf"]
    ).written
    assert sorted(p.name for p in written) == [f"{NAME}.urdf", f"{NAME}.xml"]
    urdf = etree.parse(tmp_path / "a" / f"{NAME}.urdf").getroot()
    assert urdf.get("name") == model.name  # the robot keeps the model's name
    named = export_project(
        model, ProjectAssets.folder(project), tmp_path / "b", ["urdf"], name="leg one"
    ).written
    assert [p.name for p in named] == ["leg_one.urdf"]


def test_flags_choose_visual_and_collision(leg_link: Leg) -> None:
    project, model = leg_link
    model = model.model_copy(deep=True)
    model.parts[0].visual = False
    model.parts[1].collision = False
    model.parts[2].visual = model.parts[2].collision = False
    built = link_meshes(model, ProjectAssets.folder(project))
    visual = {r.uri for refs in built.visuals.values() for r in refs}
    collision = {r.uri for refs in built.collisions.values() for r in refs}
    count = sum(len(refs) for refs in built.visuals.values())
    assert count == len(model.parts) - 2
    assert sum(len(refs) for refs in built.collisions.values()) == len(model.parts) - 2
    assert visual and collision


def test_collada_visuals_for_urdf_keep_mjcf_on_stl(leg_link: Leg, tmp_path: Path) -> None:
    project, model = leg_link
    result = export_project(
        model,
        ProjectAssets.folder(project),
        tmp_path,
        ["urdf", "mjcf"],
        meshes=True,
        urdf_visual_format="dae",
    )
    urdf = (tmp_path / f"{NAME}.urdf").read_text()
    xml = (tmp_path / f"{NAME}.xml").read_text()
    assert ".dae" in urdf and ".stl" in urdf  # visuals COLLADA, collisions STL
    assert ".dae" not in xml
    assert check_mjcf(tmp_path / f"{NAME}.xml") is None
    dae = sorted(p for p in result.written if p.suffix == ".dae")
    assert len(dae) == PRODUCTS

    only_urdf = tmp_path / "urdf-only"
    model = model.model_copy(deep=True)  # the fixture is shared
    for part in model.parts:
        part.collision = False
    written = export_project(
        model,
        ProjectAssets.folder(project),
        only_urdf,
        ["urdf"],
        meshes=True,
        urdf_visual_format="dae",
    ).written
    assert not any(p.suffix == ".stl" for p in written)  # nothing uses STL then


def _stl_triangles(files: dict[str, bytes]) -> int:
    return sum((len(data) - 84) // 50 for uri, data in files.items() if uri.endswith(".stl"))


def test_mesh_detail_sets_the_triangle_count(leg_link: Leg, tmp_path: Path) -> None:
    project, model = leg_link
    model = model.model_copy(deep=True)
    for part in model.parts:  # hulls come from the fine tessellation whatever the detail
        part.collision_shape = CollisionShape.MESH
    counts = {
        d: _stl_triangles(link_meshes(model, ProjectAssets.folder(project), detail=d).files)
        for d in MESH_DETAILS
    }
    assert counts["coarse"] < counts["medium"] < counts["fine"]
    assert counts["medium"] < 0.6 * counts["fine"]  # about half on the hexapod links
    assert (
        link_meshes(model, ProjectAssets.folder(project)).files
        == link_meshes(model, ProjectAssets.folder(project), detail="medium").files
    )

    # Only the meshes change: masses come from the B-Rep, and the mesh files keep their names.
    fine = export_project(
        model,
        ProjectAssets.folder(project),
        tmp_path / "f",
        ["urdf", "mjcf"],
        True,
        mesh_detail="fine",
    )
    coarse = export_project(
        model,
        ProjectAssets.folder(project),
        tmp_path / "c",
        ["urdf", "mjcf"],
        True,
        mesh_detail="coarse",
    )
    for name in (f"{NAME}.urdf", f"{NAME}.xml"):
        assert (tmp_path / "f" / name).read_bytes() == (tmp_path / "c" / name).read_bytes()
    assert [p.relative_to(tmp_path / "f") for p in fine.written] == [
        p.relative_to(tmp_path / "c") for p in coarse.written
    ]
    assert check_mjcf(tmp_path / "c" / f"{NAME}.xml") is None


def test_mesh_detail_names_parse() -> None:
    assert [parse_mesh_detail(n) for n in ("fine", "coarse", "bogus")] == [
        "fine",
        "coarse",
        "medium",
    ]


def test_part_colours_are_written_as_srgb(leg_link: Leg) -> None:
    from rigidforge.importers.step import read_step

    project, model = leg_link
    built = link_meshes(model, ProjectAssets.folder(project))
    imported = read_step(DATA / "coxa-link.step")
    colours = {p.colour for p in imported.products.values() if p.colour is not None}
    rgba = {r.rgba for refs in built.visuals.values() for r in refs if r.rgba is not None}
    assert rgba
    expected = {(*linear_to_srgb(c), 1.0) for c in colours}
    assert rgba <= expected


def test_export_job_reports_the_mujoco_check(leg_link: Leg, tmp_path: Path) -> None:
    project, model = leg_link
    files = {n: str(f) for n, f in ProjectAssets.folder(project).files.items()}
    outcome = export_model(model.model_dump_json(), files, None, str(tmp_path), ["mjcf"], True)
    assert outcome.mjcf_checked and outcome.mujoco_error is None
    assert any(p.endswith(".xml") for p in outcome.written)
    outcome = export_model(model.model_dump_json(), files, None, str(tmp_path), ["urdf"], False)
    assert not outcome.mjcf_checked


def test_collada_scene_places_shared_geometry_with_own_colours() -> None:
    import collada
    import trimesh

    from rigidforge.exporters.mesh_files import DaeGeometry, DaeNode, dae_scene_bytes

    shift = np.eye(4)
    shift[:3, 3] = (2.0, 0.0, 0.0)
    data = dae_scene_bytes(
        [DaeGeometry("tetra", TETRA, TETRA_FACES)],
        [DaeNode("a", 0, rgba=(1.0, 0.0, 0.0, 1.0)), DaeNode("b", 0, shift, (0.0, 0.0, 1.0, 1.0))],
    )
    doc: Any = collada.Collada(trimesh.util.wrap_as_stream(data))
    assert len(doc.geometries) == 1  # stored once
    assert len(doc.scene.nodes) == 2
    assert sorted(tuple(e.diffuse) for e in doc.effects) == [(0, 0, 1, 1), (1, 0, 0, 1)]
    scene: Any = trimesh.load(trimesh.util.wrap_as_stream(data), file_type="dae", force="scene")
    np.testing.assert_allclose(scene.bounds, [[0, 0, 0], [3, 1, 1]], atol=1e-12)


def test_one_collada_file_per_link(leg_link: Leg, tmp_path: Path) -> None:
    import collada
    import yourdfpy

    from rigidforge.core import edits

    project, built = leg_link
    model = built.model_copy(deep=True)
    model.links, model.joints = [], []
    for part in model.parts:
        part.link = None
    edits.make_link_from_parts(model, [p.id for p in model.parts])
    for part in model.parts:
        part.mass = Density(density=1000.0)

    stl = export_project(
        model,
        ProjectAssets.folder(project),
        tmp_path / "stl",
        ["urdf"],
        meshes=True,
        urdf_visual_format="stl",
    )
    per_link = export_project(
        model,
        ProjectAssets.folder(project),
        tmp_path / "link",
        ["urdf", "mjcf"],
        meshes=True,
        urdf_visual_format="dae_link",
    )
    dae = [p for p in per_link.written if p.suffix == ".dae"]
    assert len(dae) == 1
    urdf_text = (tmp_path / "link" / f"{NAME}.urdf").read_text()
    assert urdf_text.count("<visual") == 1 and urdf_text.count("<collision") == len(model.parts)
    assert ".dae" not in (tmp_path / "link" / f"{NAME}.xml").read_text()
    assert check_mjcf(tmp_path / "link" / f"{NAME}.xml") is None
    doc: Any = collada.Collada(str(dae[0]))
    assert len(doc.geometries) == PRODUCTS and len(doc.scene.nodes) == len(model.parts)

    def bounds(out: Path) -> Any:
        return yourdfpy.URDF.load(str(out / f"{NAME}.urdf")).scene.bounds

    assert [p for p in stl.written if p.suffix == ".urdf"]
    np.testing.assert_allclose(bounds(tmp_path / "link"), bounds(tmp_path / "stl"), atol=1e-6)

    again = export_project(
        model, ProjectAssets.folder(project), tmp_path / "again", ["urdf"], meshes=True
    )  # default
    assert [p.read_bytes() for p in again.written if p.suffix == ".dae"] == [dae[0].read_bytes()]
