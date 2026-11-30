"""Collision hulls and coacd pieces, their cache and their export (M3 task 4)."""

from pathlib import Path

import numpy as np
import pytest
import trimesh
from lxml import etree

from rigidforge import collision_cache
from rigidforge.collision_cache import CollisionState
from rigidforge.core.model import CollisionShape, RobotModel
from rigidforge.core.store import FolderStore
from rigidforge.physics import collision
from rigidforge.physics.collision import CollisionError, collision_geometry, convex_hull
from rigidforge.pipeline import ProjectAssets, build_project, compute_collisions, export_project

DATA = Path(__file__).parent.parent / "data" / "hexapod-leg"


def _l_shape() -> trimesh.Trimesh:
    """An L made of two boxes: concave, so one hull overfills it."""
    a = trimesh.creation.box((0.1, 0.02, 0.02))
    a.apply_translation((0.05, 0.0, 0.01))
    b = trimesh.creation.box((0.02, 0.02, 0.1))
    b.apply_translation((0.01, 0.0, 0.07))
    mesh = trimesh.util.concatenate([a, b])
    assert isinstance(mesh, trimesh.Trimesh)
    return mesh


def test_hull_and_pieces_of_a_concave_shape() -> None:
    mesh = _l_shape()
    hull = convex_hull(mesh.vertices, mesh.faces)
    solid = trimesh.Trimesh(hull.vertices, hull.triangles)
    assert solid.is_watertight and solid.is_convex
    assert solid.volume > 1.5 * (0.1 * 0.02 * 0.02 + 0.02 * 0.02 * 0.1)  # fills the corner
    pieces = collision_geometry(mesh.vertices, mesh.faces, CollisionShape.PIECES, 0.05)
    assert len(pieces) >= 2
    volume = sum(trimesh.Trimesh(p.vertices, p.triangles).volume for p in pieces)
    assert volume < 0.6 * solid.volume  # the pieces follow the L
    again = collision_geometry(mesh.vertices, mesh.faces, CollisionShape.PIECES, 0.05)
    assert [len(p.triangles) for p in again] == [len(p.triangles) for p in pieces]  # seeded
    same = collision_geometry(mesh.vertices, mesh.faces, CollisionShape.MESH, 0.05)
    assert len(same) == 1 and len(same[0].triangles) == len(mesh.faces)
    with pytest.raises(CollisionError):
        convex_hull(np.zeros((3, 3)), np.array([[0, 1, 2]]))


@pytest.fixture(scope="module")
def coxa(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, RobotModel]:
    project = tmp_path_factory.mktemp("collision") / "coxa.rforge"
    return project, build_project(DATA / "coxa-link.step", FolderStore(project))


def _frame(model: RobotModel) -> RobotModel:
    """A copy whose two coxa frames collide as coacd pieces and everything else as a mesh."""
    model = model.model_copy(deep=True)
    for part in model.parts:
        frame = part.source.assembly_path[-1].startswith("coxa-frame")
        part.collision_shape = CollisionShape.PIECES if frame else CollisionShape.MESH
        part.collision_threshold = 0.1
    return model


def test_cache_states(coxa: tuple[Path, RobotModel], tmp_path: Path) -> None:
    source, built = coxa
    project = tmp_path / "p.rforge"
    import shutil

    shutil.copytree(source, project)
    model = _frame(built)
    frame = next(p for p in model.parts if p.collision_shape is CollisionShape.PIECES)
    screw = next(p for p in model.parts if p.collision_shape is CollisionShape.MESH)
    assert collision_cache.status(project / "cache", screw).state is CollisionState.MESH
    assert collision_cache.status(project / "cache", frame).state is CollisionState.NOT_COMPUTED
    assert collision_cache.status(None, frame).state is CollisionState.NOT_COMPUTED
    counts = compute_collisions(model, ProjectAssets.folder(project), [frame.id, screw.id])
    assert set(counts) == {frame.id} and counts[frame.id] >= 2  # mesh parts are skipped
    state = collision_cache.status(project / "cache", frame)
    assert state.state is CollisionState.COMPUTED and state.pieces == counts[frame.id]
    frame.collision_threshold = 0.2  # a setting changed: the result no longer fits
    assert collision_cache.status(project / "cache", frame).state is CollisionState.OUT_OF_DATE
    frame.collision_threshold = 0.1
    assert collision_cache.status(project / "cache", frame).state is CollisionState.COMPUTED


def test_export_writes_one_collision_per_piece_and_reuses_the_cache(
    coxa: tuple[Path, RobotModel], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project, built = coxa
    model = _frame(built)
    frames = [p for p in model.parts if p.collision_shape is CollisionShape.PIECES]
    assert len(frames) == 2  # two placed copies of one printed frame
    out = tmp_path / "out"
    export_project(
        model,
        ProjectAssets.folder(project),
        out,
        ["urdf", "sdf"],
        meshes=True,
        mesh_detail="coarse",
    )
    sig = collision_cache.signature(frames[0])
    pieces = collision_cache.load(project / "cache", sig)
    assert pieces is not None and len(pieces) >= 2
    hull_files = sorted((out / "meshes").glob("coxa-frame*-[0-9].stl"))
    assert len(hull_files) == len(pieces)  # the two copies share one set of files
    urdf = etree.parse(out / "coxa-link.urdf").getroot()
    collisions = urdf.findall("link/collision")
    frame_link = next(lk for lk in model.links if lk.id == frames[0].link)
    per_frame = urdf.findall(f"link[@name='{frame_link.name}']/collision")
    assert len(per_frame) == len(pieces)
    others = sum(1 for p in model.parts if p.collision_shape is CollisionShape.MESH)
    assert len(collisions) == others + 2 * len(pieces)
    sdf = etree.parse(out / "coxa-link.sdf").getroot()
    assert len(sdf.findall("model/link/collision")) == len(collisions)

    def fail(*_args: object) -> None:
        raise AssertionError("recomputed instead of using the cache")

    monkeypatch.setattr("rigidforge.pipeline.collision_geometry", fail)
    again = tmp_path / "again"
    export_project(
        model,
        ProjectAssets.folder(project),
        again,
        ["urdf", "sdf"],
        meshes=True,
        mesh_detail="coarse",
    )
    for path in hull_files:
        assert (again / "meshes" / path.name).read_bytes() == path.read_bytes()
    assert collision.COLLISION_VERSION >= 1
