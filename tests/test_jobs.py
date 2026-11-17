"""Worker-process jobs, run in-process (M2 task 2). The process pool is tested in tests/ui."""

import pickle
from pathlib import Path
from typing import Any

import pytest

from rigidforge import jobs
from rigidforge.importers.step import read_step
from rigidforge.jobs import START_PHASE, LoadedStep, load_step, report_progress, run_job
from rigidforge.testing.jobs import sleep_job

HEXAPOD = Path(__file__).parent / "data" / "hexapod-leg"


class _ListQueue:
    def __init__(self) -> None:
        self.items: list[Any] = []

    def put_nowait(self, item: Any) -> None:
        self.items.append(item)


def test_report_progress_is_a_no_op_outside_a_pool() -> None:
    report_progress("anything", 0.5)  # no queue, no job: must not raise


def test_run_job_tags_progress_with_the_job_id(monkeypatch: pytest.MonkeyPatch) -> None:
    queue = _ListQueue()
    monkeypatch.setattr(jobs, "_progress_queue", queue)
    assert run_job(7, sleep_job, 0.0, 2) == "slept 0.0"
    assert queue.items == [(7, START_PHASE, 0.0), (7, "sleep", 0.5), (7, "sleep", 1.0)]
    report_progress("after", 2.0)  # no current job any more
    assert len(queue.items) == 3


def test_progress_is_clamped_and_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    class Broken:
        def put_nowait(self, item: Any) -> None:
            raise OSError("closed")

    queue = _ListQueue()
    monkeypatch.setattr(jobs, "_progress_queue", queue)
    run_job(1, report_progress, "p", 3.0)
    assert queue.items[-1] == (1, "p", 1.0)
    monkeypatch.setattr(jobs, "_progress_queue", Broken())
    run_job(1, report_progress, "p", 0.5)


def test_load_step_matches_the_importer_and_pickles() -> None:
    path = HEXAPOD / "xl330-drive-horn.step"
    loaded = load_step(path)
    direct = read_step(path)
    assert isinstance(loaded, LoadedStep)
    assert set(loaded.products) == set(direct.products)
    assert [leaf.path for leaf in loaded.leaves] == [leaf.path for leaf in direct.leaves]
    assert loaded.scale_to_si == direct.scale_to_si
    for product in loaded.products.values():
        assert product.mesh.triangle_count > 0
        assert product.mesh.untriangulated_faces == ()
        assert len(product.faces) == product.mesh.face_count
        assert b"Triangulations 0\n" in product.brep  # BREP sent without meshes
    assert loaded.triangle_count == sum(p.mesh.triangle_count for p in loaded.products.values())
    clone = pickle.loads(pickle.dumps(loaded))
    assert clone.products.keys() == loaded.products.keys()
