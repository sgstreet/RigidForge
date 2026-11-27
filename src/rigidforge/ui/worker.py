"""The worker pool behind Qt signals (M2 task 2; the pool itself is headless since task 27).

``rigidforge.app.workers.WorkerPool`` runs the jobs and reports only from ``poll``. This
service polls it from a ``QTimer`` on the main thread while jobs are unfinished, and turns
its events into Qt signals, so ``progress``, ``finished``, ``failed`` and ``cancelled``
always arrive on the main thread, the only thread allowed to touch Qt widgets or VTK.
"""

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal

from rigidforge.app.workers import (
    MAX_ATTEMPTS,
    POLL_MS,
    WorkerCrashed,
    WorkerPool,
    default_worker_count,
)

__all__ = ["MAX_ATTEMPTS", "WorkerCrashed", "WorkerService", "default_worker_count"]


class WorkerService(QObject):
    """Runs job functions in worker processes and reports back on the main thread."""

    progress = Signal(int, str, float)
    """(job id, phase, fraction 0..1)."""
    finished = Signal(int, object)
    """(job id, result)."""
    failed = Signal(int, str)
    """(job id, message). The job raised, or its worker crashed ``MAX_ATTEMPTS`` times."""
    cancelled = Signal(int)

    def __init__(self, max_workers: int | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.pool = WorkerPool(max_workers)
        self.pool.on_progress.connect(self.progress.emit)
        self.pool.on_finished.connect(self.finished.emit)
        self.pool.on_failed.connect(self.failed.emit)
        self.pool.on_cancelled.connect(self.cancelled.emit)
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self.pool.poll)
        self.pool.on_idle.connect(self._timer.stop)

    def submit(self, function: Callable[..., Any], *args: Any) -> int:
        """Run ``function(*args)`` in a worker process. Returns the job id.

        ``function`` must be importable at module level (spawned workers import it by name).
        """
        job_id = self.pool.submit(function, *args)
        self._timer.start()
        return job_id

    def cancel(self, job_id: int) -> bool:
        """Cancel a queued or running job. Returns False if it is unknown or already done."""
        return self.pool.cancel(job_id)

    @property
    def max_workers(self) -> int:
        return self.pool.max_workers

    def set_max_workers(self, count: int) -> None:
        self.pool.set_max_workers(count)

    def active_jobs(self) -> list[int]:
        return self.pool.active_jobs()

    def shutdown(self) -> None:
        """Stop all workers at once (on application exit). Pending jobs report nothing."""
        self._timer.stop()
        self.pool.shutdown()
