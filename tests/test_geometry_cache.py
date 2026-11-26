"""The project geometry cache (M2 task 25): reuse, keys, signatures."""

from pathlib import Path

import numpy as np
import pytest

from rigidforge import jobs
from rigidforge.geometry_cache import GeometryCache, cache_key, user_key_path
from rigidforge.importers.tessellation import (
    DEFAULT_ANGULAR_DEFLECTION,
    DEFAULT_LINEAR_DEFLECTION,
    face_edge_lines,
)

FRAME = Path(__file__).parent / "data" / "hexapod-leg" / "coxa-frame.step"
LIN, ANG = DEFAULT_LINEAR_DEFLECTION, DEFAULT_ANGULAR_DEFLECTION


def _load(cache: Path) -> jobs.LoadedStep:
    return jobs.load_step(str(FRAME), None, LIN, ANG, str(cache))


def test_second_load_comes_from_the_cache_without_occt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = _load(tmp_path)
    (entry,) = tmp_path.glob("*.pickle")
    assert entry.stat().st_size > 0
    monkeypatch.setattr(jobs, "read_step", lambda *a, **k: pytest.fail("read the STEP again"))
    second = _load(tmp_path)
    assert second.sha256 == first.sha256 and second.products.keys() == first.products.keys()
    product = next(iter(second.products.values()))
    assert np.array_equal(
        product.mesh.triangles, next(iter(first.products.values())).mesh.triangles
    )
    assert product.unit is not None and product.material is not None


def test_worker_computes_the_edges(tmp_path: Path) -> None:
    product = next(iter(_load(tmp_path).products.values()))
    assert product.edges is not None
    assert np.array_equal(product.edges, face_edge_lines(product.mesh))


def test_the_key_follows_every_input() -> None:
    base = cache_key("a" * 64, None, LIN, ANG)
    assert base.startswith("a" * 16)
    assert cache_key("a" * 64, None, LIN, ANG) == base
    for other in (
        cache_key("b" * 64, None, LIN, ANG),
        cache_key("a" * 64, 0.001, LIN, ANG),
        cache_key("a" * 64, None, LIN * 2, ANG),
        cache_key("a" * 64, None, LIN, ANG * 2),
    ):
        assert other != base


def test_tampered_or_foreign_entries_are_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = GeometryCache(tmp_path)
    key = cache_key("c" * 64, None, LIN, ANG)
    assert cache.put(key, {"x": 1}) and cache.get(key) == {"x": 1}
    entry = tmp_path / f"{key}.pickle"
    data = bytearray(entry.read_bytes())
    data[-1] ^= 0xFF
    entry.write_bytes(bytes(data))
    assert cache.get(key) is None  # changed after signing
    assert cache.put(key, {"x": 2})
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "someone-else"))
    assert cache.get(key) is None  # signed with another user's key
    assert user_key_path().is_relative_to(tmp_path / "someone-else")
    entry.write_bytes(b"not a cache entry")
    assert cache.get(key) is None


def test_user_key_is_private(tmp_path: Path) -> None:
    GeometryCache(tmp_path).put(cache_key("d" * 64, None, LIN, ANG), 1)
    assert user_key_path().stat().st_mode & 0o077 == 0


def test_a_new_entry_replaces_older_ones_for_the_same_file(tmp_path: Path) -> None:
    cache = GeometryCache(tmp_path)
    old = cache_key("e" * 64, None, LIN, ANG)
    new = cache_key("e" * 64, None, LIN / 2, ANG)
    other = cache_key("f" * 64, None, LIN, ANG)
    cache.put(old, 1)
    cache.put(other, 3)
    cache.put(new, 2)
    assert {p.stem for p in tmp_path.glob("*.pickle")} == {new, other}


def test_an_unwritable_cache_is_not_an_error(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x")
    assert not GeometryCache(blocker / "sub").put(cache_key("g" * 64, None, LIN, ANG), 1)
    loaded = jobs.load_step(str(FRAME), None, LIN, ANG, str(blocker / "sub"))
    assert loaded.products
