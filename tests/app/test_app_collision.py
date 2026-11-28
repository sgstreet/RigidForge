"""Collision shapes in the headless app layer (M3 task 4): states, text and edits, no Qt."""

from pathlib import Path

import numpy as np

from rigidforge import collision_cache
from rigidforge.app import collision as view
from rigidforge.app.document import Document
from rigidforge.core.model import CollisionShape, Part, PartSource, RobotModel, SourceKind
from rigidforge.physics.collision import ConvexPiece


def _part(name: str, shape: CollisionShape) -> Part:
    source = PartSource(kind=SourceKind.STEP, asset=f"{name}.step", sha256=name[0] * 64)
    return Part(name=name, source=source, collision_shape=shape)


def _piece() -> ConvexPiece:
    vertices = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=np.float64)
    triangles = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]], dtype=np.int64)
    return ConvexPiece(vertices, triangles)


def test_states_text_and_display(tmp_path: Path) -> None:
    hull, pieces, mesh = (
        _part("hull", CollisionShape.HULL),
        _part("pieces", CollisionShape.PIECES),
        _part("mesh", CollisionShape.MESH),
    )
    assert view.summary(tmp_path, [mesh]) == "Exports: the mesh as it is (nothing to compute)"
    assert view.summary(tmp_path, [hull]) == (
        "Exports: a convex hull, not computed yet (export computes it)"
    )
    assert view.to_compute(tmp_path, [hull, pieces, mesh]) == [hull.id, pieces.id]
    collision_cache.store(tmp_path, [hull.id], collision_cache.signature(hull), [_piece()])
    collision_cache.store(
        tmp_path, [pieces.id], collision_cache.signature(pieces), [_piece(), _piece()]
    )
    assert view.summary(tmp_path, [hull]) == "Exports: a convex hull, computed (1 piece)"
    assert view.summary(tmp_path, [hull, pieces, mesh]) == (
        "Exports: 1 convex hull, 1 part in convex pieces, 1 mesh; 2 computed (3 pieces)"
    )
    pieces.collision_threshold = 0.3
    assert view.summary(tmp_path, [pieces]) == (
        "Exports: convex pieces, out of date (export recomputes it)"
    )
    assert view.summary(tmp_path, [hull, pieces]).endswith("1 computed (1 piece), 1 out of date")
    assert view.to_compute(tmp_path, [hull, pieces]) == [pieces.id]
    shown = view.display_pieces(tmp_path, [hull, pieces, mesh])
    assert set(shown) == {hull.id} and len(shown[hull.id]) == 1
    assert view.display_pieces(None, [hull]) == {}
    # switching clears what no part uses any more: the pieces' old result goes, the hull stays
    assert view.clear_unused(tmp_path, [hull, pieces, mesh]) == 1
    assert view.summary(tmp_path, [pieces]) == (
        "Exports: convex pieces, not computed yet (export computes it)"
    )
    assert view.summary(tmp_path, [hull]) == "Exports: a convex hull, computed (1 piece)"
    assert view.clear_unused(tmp_path, [hull, pieces, mesh]) == 0
    assert view.clear_unused(None, [hull]) == 0
    hull.collision = False  # no collision geometry at all: nothing to compute or show
    assert view.to_compute(tmp_path, [hull]) == [] and view.display_pieces(tmp_path, [hull]) == {}
    assert view.summary(tmp_path, [hull]) == "Exports no collision geometry (Collision mesh is off)"


def test_edits_are_undoable() -> None:
    doc = Document()
    part = _part("frame", CollisionShape.HULL)
    doc.set_model(RobotModel(name="r", parts=[part]))
    doc.execute("pieces", view.set_shape([part.id], CollisionShape.PIECES))
    doc.execute("threshold", view.set_threshold([part.id], 0.2))
    changed = doc.part(part.id)
    assert changed is not None
    assert changed.collision_shape is CollisionShape.PIECES and changed.collision_threshold == 0.2
    doc.undo_stack.undo()
    doc.undo_stack.undo()
    back = doc.part(part.id)
    assert back is not None and back.collision_shape is CollisionShape.HULL
