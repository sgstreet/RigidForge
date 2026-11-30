"""Cached collision hulls and coacd pieces, per project (M3 task 4).

Results live in ``collision/`` under a project's cache folder (``ProjectStore.cache_dir``:
``cache/`` in a project folder, an XDG folder for a single file; regenerable). Each is a ``.npz``
of plain arrays (``v0``, ``t0``, ``v1``, ...), loaded with ``allow_pickle=False``, so unlike
the geometry cache it needs no signature. A result is named by ``signature(part)``: a hash of
everything that decides it (the source file's hash, scale, path in the file, mirror, collision
shape, threshold and ``COLLISION_VERSION``), all read from the part itself, so a front end can
tell a part's state without reading its STEP file.

``index.json`` maps each part ID to the signature last computed for it. That gives the three
states the property panel shows: computed (a result exists for the part's signature), out of
date (the part was computed, but its geometry changed since), and not computed. Switching a
part's shape or threshold in the panel deletes the results no part uses any more (``prune``),
so the switched part reads as not computed.
"""

import contextlib
import hashlib
import io
import json
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from uuid import UUID

import numpy as np

from rigidforge.core.model import CollisionShape, Part
from rigidforge.core.project import atomic_write_bytes
from rigidforge.physics.collision import COLLISION_VERSION, ConvexPiece

CACHE_DIR = Path("collision")
"""Inside the project's cache folder."""
INDEX = "index.json"


class CollisionState(StrEnum):
    MESH = "mesh"
    """The part collides as its mesh: nothing to compute."""
    COMPUTED = "computed"
    NOT_COMPUTED = "not computed"
    OUT_OF_DATE = "out of date"


@dataclass(frozen=True)
class CollisionStatus:
    state: CollisionState
    pieces: int = 0
    """How many pieces the computed result has."""


def signature(part: Part) -> str:
    """The name of a part's collision result: everything that decides it."""
    src = part.source
    payload = {
        "sha256": src.sha256,
        "scale_to_si": src.scale_to_si,
        "path": list(src.assembly_path),
        "mirror": None if part.mirror is None else part.mirror.model_dump(mode="json"),
        "shape": str(part.collision_shape),
        "threshold": part.collision_threshold
        if part.collision_shape is CollisionShape.PIECES
        else None,
        "version": COLLISION_VERSION,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def cache_dir(cache: Path) -> Path:
    return cache / CACHE_DIR


def _file(cache: Path, sig: str) -> Path:
    return cache_dir(cache) / f"{sig}.npz"


def load(cache: Path, sig: str) -> list[ConvexPiece] | None:
    """The cached pieces for ``sig``, or ``None`` if missing or unreadable."""
    path = _file(cache, sig)
    try:
        with np.load(path, allow_pickle=False) as data:
            count = len([k for k in data.files if k.startswith("v")])
            pieces = [
                ConvexPiece(
                    np.asarray(data[f"v{i}"], np.float64), np.asarray(data[f"t{i}"], np.int64)
                )
                for i in range(count)
            ]
    except (OSError, ValueError, KeyError):
        return None
    return pieces or None


def _index(cache: Path) -> dict[str, str]:
    with contextlib.suppress(OSError, ValueError):
        data = json.loads((cache_dir(cache) / INDEX).read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items()}  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
    return {}


def store(cache: Path, part_ids: list[UUID], sig: str, pieces: list[ConvexPiece]) -> None:
    """Save ``pieces`` under ``sig`` and record it as the parts' latest result."""
    arrays: dict[str, np.ndarray] = {}
    for i, piece in enumerate(pieces):
        arrays[f"v{i}"] = piece.vertices
        arrays[f"t{i}"] = piece.triangles
    buffer = io.BytesIO()
    np.savez(buffer, **arrays)  # pyright: ignore[reportArgumentType]
    cache_dir(cache).mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(_file(cache, sig), buffer.getvalue())
    index = _index(cache)
    index.update({str(part_id): sig for part_id in part_ids})
    text = json.dumps(index, sort_keys=True, indent=2) + "\n"
    atomic_write_bytes(cache_dir(cache) / INDEX, text.encode("utf-8"))


def prune(cache: Path, keep: set[str]) -> int:
    """Delete every cached result whose signature is not in ``keep``, and forget it in the
    index (those parts then read as not computed). Returns how many files were deleted."""
    folder = cache_dir(cache)
    removed = 0
    for path in folder.glob("*.npz") if folder.is_dir() else ():
        if path.stem not in keep:
            with contextlib.suppress(OSError):
                path.unlink()
                removed += 1
    index = _index(cache)
    kept = {part: sig for part, sig in index.items() if sig in keep}
    if kept != index:
        text = json.dumps(kept, sort_keys=True, indent=2) + "\n"
        atomic_write_bytes(folder / INDEX, text.encode("utf-8"))
    return removed


def status(cache: Path | None, part: Part) -> CollisionStatus:
    """A part's collision state, from the cache alone (no geometry is read)."""
    if part.collision_shape is CollisionShape.MESH:
        return CollisionStatus(CollisionState.MESH)
    if cache is None:
        return CollisionStatus(CollisionState.NOT_COMPUTED)
    sig = signature(part)
    pieces = load(cache, sig)
    if pieces is not None:
        return CollisionStatus(CollisionState.COMPUTED, len(pieces))
    if str(part.id) in _index(cache):
        return CollisionStatus(CollisionState.OUT_OF_DATE)
    return CollisionStatus(CollisionState.NOT_COMPUTED)
