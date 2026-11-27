"""Worker service: process pool behind Qt signals (M2 task 2). Headless with pytest-qt."""

import os
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QThread
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from rigidforge.jobs import LoadedStep, load_step
from rigidforge.testing.jobs import crash_job, echo_job, fail_job, pid_job, sleep_job
from rigidforge.ui.worker import MAX_ATTEMPTS, WorkerService, default_worker_count

pytestmark = pytest.mark.gui

HEXAPOD = Path(__file__).parent.parent / "data" / "hexapod-leg"
TIMEOUT_MS = 60_000


class Recorder:
    """Collects every signal, noting whether it arrived on the main thread."""

    def __init__(self, service: WorkerService) -> None:
        self.events: list[tuple[str, int, Any]] = []
        self.off_main_thread = 0
        service.finished.connect(lambda j, r: self._add("finished", j, r))
        service.failed.connect(lambda j, m: self._add("failed", j, m))
        service.cancelled.connect(lambda j: self._add("cancelled", j, None))
        service.progress.connect(lambda j, p, f: self._add("progress", j, (p, f)))

    def _add(self, kind: str, job_id: int, value: Any) -> None:
        app = QApplication.instance()
        if app is None or QThread.currentThread() is not app.thread():
            self.off_main_thread += 1
        self.events.append((kind, job_id, value))

    def final(self, job_id: int) -> tuple[str, Any] | None:
        for kind, j, value in self.events:
            if j == job_id and kind != "progress":
                return kind, value
        return None

    def wait(self, qtbot: QtBot, *job_ids: int) -> None:
        qtbot.waitUntil(lambda: all(self.final(j) is not None for j in job_ids), timeout=TIMEOUT_MS)


@pytest.fixture
def service(qtbot: QtBot):  # type: ignore[no-untyped-def]
    worker = WorkerService(max_workers=2)
    yield worker
    worker.shutdown()


def test_result_and_progress_arrive_on_the_main_thread(
    qtbot: QtBot, service: WorkerService
) -> None:
    rec = Recorder(service)
    job = service.submit(sleep_job, 0.4, 4)
    rec.wait(qtbot, job)
    assert rec.final(job) == ("finished", "slept 0.4")
    fractions = [v[1] for k, j, v in rec.events if k == "progress" and j == job]
    assert fractions == sorted(fractions) and fractions[-1] == 1.0
    assert rec.off_main_thread == 0
    assert service.active_jobs() == []


def test_jobs_run_in_other_processes(qtbot: QtBot, service: WorkerService) -> None:
    rec = Recorder(service)
    job = service.submit(pid_job)
    rec.wait(qtbot, job)
    final = rec.final(job)
    assert final is not None and final[0] == "finished" and final[1] != os.getpid()


def test_exception_in_job_is_reported(qtbot: QtBot, service: WorkerService) -> None:
    rec = Recorder(service)
    bad, good = service.submit(fail_job, "nope"), service.submit(echo_job, 5)
    rec.wait(qtbot, bad, good)
    assert rec.final(bad) == ("failed", "ValueError: nope")
    assert rec.final(good) == ("finished", 5)


def test_cancel_running_job_kills_it_and_keeps_others(qtbot: QtBot, service: WorkerService) -> None:
    rec = Recorder(service)
    long_job = service.submit(sleep_job, 60.0, 600)
    other = service.submit(sleep_job, 1.0, 2)
    qtbot.waitUntil(lambda: any(k == "progress" and j == long_job for k, j, _ in rec.events))
    assert service.cancel(long_job)
    assert rec.final(long_job) == ("cancelled", None)  # immediate, not after 60 s
    rec.wait(qtbot, other)
    assert rec.final(other) == ("finished", "slept 1.0")  # resubmitted on the new pool
    assert not service.cancel(long_job)
    # The service still works after the pool was replaced.
    again = service.submit(echo_job, "ok")
    rec.wait(qtbot, again)
    assert rec.final(again) == ("finished", "ok")


def test_cancel_queued_job(qtbot: QtBot) -> None:
    single = WorkerService(max_workers=1)
    try:
        rec = Recorder(single)
        first = single.submit(sleep_job, 1.0, 2)
        queued = single.submit(echo_job, "never")
        assert single.cancel(queued)
        rec.wait(qtbot, first, queued)
        assert rec.final(queued) == ("cancelled", None)
        assert rec.final(first) == ("finished", "slept 1.0")
    finally:
        single.shutdown()


def test_worker_crash_fails_the_job_after_retries(qtbot: QtBot, service: WorkerService) -> None:
    rec = Recorder(service)
    crash = service.submit(crash_job)
    rec.wait(qtbot, crash)
    final = rec.final(crash)
    assert final is not None and final[0] == "failed" and "WorkerCrashed" in final[1]
    assert MAX_ATTEMPTS >= 1
    after = service.submit(echo_job, 1)
    rec.wait(qtbot, after)
    assert rec.final(after) == ("finished", 1)


def test_load_step_in_a_worker(qtbot: QtBot, service: WorkerService) -> None:
    rec = Recorder(service)
    job = service.submit(load_step, str(HEXAPOD / "coxa-frame.step"))
    rec.wait(qtbot, job)
    final = rec.final(job)
    assert final is not None and final[0] == "finished"
    loaded = final[1]
    assert isinstance(loaded, LoadedStep) and loaded.triangle_count > 0
    phases = [v[0] for k, j, v in rec.events if k == "progress" and j == job]
    assert phases[0] == "read" and phases[-1] == "tessellate"


def test_shutdown_is_final(qtbot: QtBot) -> None:
    worker = WorkerService(max_workers=1)
    worker.submit(sleep_job, 30.0, 300)
    worker.shutdown()
    worker.shutdown()
    with pytest.raises(RuntimeError):
        worker.submit(echo_job, 1)


def test_worker_count_changes_once_the_running_job_finishes(
    qtbot: QtBot, service: WorkerService
) -> None:
    rec = Recorder(service)
    job = service.submit(sleep_job, 0.4, 2)
    service.set_max_workers(1)
    assert service.max_workers == 1
    rec.wait(qtbot, job)
    assert rec.final(job) == ("finished", "slept 0.4")  # not restarted by the resize
    assert service.pool._executor._max_workers == 1  # type: ignore[attr-defined]
    after = service.submit(sleep_job, 0.1, 1)
    rec.wait(qtbot, after)
    assert rec.final(after) == ("finished", "slept 0.1")
    service.set_max_workers(0)  # automatic
    assert service.max_workers == default_worker_count()
