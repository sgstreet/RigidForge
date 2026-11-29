"""The worker process pool, without Qt (M2 task 2; headless since task 27).

Design (design doc section 6, item 13):

- A ``ProcessPoolExecutor`` with the **spawn** context runs job functions from
  ``rigidforge.jobs`` (picklable arguments and results: BREP bytes in, numpy arrays out).
- Nothing reports from another thread: a future's done-callback only queues it, and
  ``poll()``, called by the front end on its own thread (the Qt GUI's main thread, from a
  timer while ``busy``), drains the progress queue and reports finished, failed and
  cancelled jobs through the ``on_*`` events. So callbacks may touch widgets or VTK.
- Progress comes back through a multiprocessing queue, read by ``poll``.
- OCCT calls cannot be interrupted, so cancelling a running job kills the pool's processes
  and replaces the pool, then resubmits the other unfinished jobs. A queued job is just
  cancelled.
- If a worker process dies (a crash in native code), the pool breaks. The pool is replaced
  and every unfinished job resubmitted. A job that was running when the pool broke counts
  an attempt (every job does, if none is known to have started); after ``MAX_ATTEMPTS``
  it fails with ``WorkerCrashed``.
"""

import multiprocessing as mp
import os
import sys
from collections.abc import Callable
from concurrent.futures import Future, ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass
from pathlib import Path
from queue import Empty, SimpleQueue
from typing import Any

from rigidforge.app.events import Event
from rigidforge.jobs import START_PHASE, init_worker, run_job

MAX_ATTEMPTS = 2
POLL_MS = 50
"""How often a front end should call ``poll`` while the pool is ``busy``."""


class WorkerCrashed(RuntimeError):
    """A worker process died while running the job."""


@dataclass
class _Job:
    id: int
    function: Callable[..., Any]
    args: tuple[Any, ...]
    future: "Future[Any] | None" = None
    started: bool = False
    attempts: int = 0


def worker_python() -> str:
    """The interpreter worker processes are started with (M4 task 2).

    Spawning runs ``sys.executable``. In a Briefcase package that is the app's launcher
    (``/usr/bin/rigidforge`` in the ``.deb``), not Python: each worker would start the GUI
    again with Python's own arguments (``-B -S -I -c ...``), which it rejects. Then use the
    interpreter the launcher embeds, found under ``sys.base_prefix``. In a normal install
    (or the AppImage, whose launcher runs Python itself) this is ``sys.executable``.
    """
    executable = Path(sys.executable)
    if executable.name.startswith("python"):
        return str(executable)
    major, minor = sys.version_info[:2]
    for name in (f"python{major}.{minor}", f"python{major}", "python"):
        candidate = Path(sys.base_prefix) / "bin" / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return str(executable)


def default_worker_count() -> int:
    """Half the CPUs (OCCT meshing is itself parallel), between 1 and 4."""
    return max(1, min(4, (os.cpu_count() or 2) // 2))


class WorkerPool:
    """Runs job functions in worker processes; reports through ``poll``."""

    def __init__(self, max_workers: int | None = None) -> None:
        self.on_progress = Event[int, str, float]()
        """(job id, phase, fraction 0..1)."""
        self.on_finished = Event[int, Any]()
        """(job id, result)."""
        self.on_failed = Event[int, str]()
        """(job id, message). The job raised, or its worker crashed ``MAX_ATTEMPTS`` times."""
        self.on_cancelled = Event[int]()
        self.on_idle = Event[()]()
        """The last job reported: the front end may stop calling ``poll``."""
        self._context = mp.get_context("spawn")
        self._context.set_executable(worker_python())
        self._max_workers = max_workers or default_worker_count()
        self._resize_when_idle = False
        self._jobs: dict[int, _Job] = {}
        self._next_id = 1
        self._generation = 0
        self._closed = False
        self._done: SimpleQueue[tuple[int, Future[Any]]] = SimpleQueue()
        """Futures that finished, queued by their done-callbacks (on the executor's thread)."""
        self._start_pool()

    # -- public API ------------------------------------------------------------------------

    def submit(self, function: Callable[..., Any], *args: Any) -> int:
        """Run ``function(*args)`` in a worker process. Returns the job id.

        ``function`` must be importable at module level (spawned workers import it by name).
        """
        if self._closed:
            raise RuntimeError("worker service is shut down")
        job = _Job(self._next_id, function, args)
        self._next_id += 1
        self._jobs[job.id] = job
        self._submit(job)
        return job.id

    def cancel(self, job_id: int) -> bool:
        """Cancel a queued or running job. Returns False if it is unknown or already done."""
        job = self._jobs.get(job_id)
        if job is None or job.future is None or job.future.done():
            return False
        if not job.future.cancel():  # running: only killing its process stops OCCT
            del self._jobs[job_id]
            self._restart_pool()
            self.on_cancelled.emit(job_id)
            self._check_idle()
        return True  # a queued job reports through poll with a cancelled future

    @property
    def max_workers(self) -> int:
        return self._max_workers

    def set_max_workers(self, count: int) -> None:
        """Use ``count`` worker processes (0: ``default_worker_count``). The pool is replaced
        now when idle, else once the running jobs finish, so no job is restarted."""
        count = count if count > 0 else default_worker_count()
        if count == self._max_workers or self._closed:
            return
        self._max_workers = count
        if self._jobs:
            self._resize_when_idle = True
        else:
            self._restart_pool()

    def active_jobs(self) -> list[int]:
        return sorted(self._jobs)

    @property
    def busy(self) -> bool:
        """Jobs are unfinished, so ``poll`` has something to report."""
        return bool(self._jobs) and not self._closed

    def poll(self) -> None:
        """Report progress and finished jobs (call it on the front end's own thread)."""
        self._drain_progress()
        while True:
            try:
                job_id, future = self._done.get_nowait()
            except Empty:
                break
            self._on_done(job_id, future)

    def shutdown(self) -> None:
        """Stop all workers at once (on application exit). Pending jobs report nothing."""
        if self._closed:
            return
        self._closed = True
        self._jobs.clear()
        self._kill_pool(self._executor, self._queue)

    # -- pool management -------------------------------------------------------------------

    def _start_pool(self) -> None:
        self._generation += 1
        self._queue: Any = self._context.Queue()
        self._executor = ProcessPoolExecutor(
            max_workers=self._max_workers,
            mp_context=self._context,
            initializer=init_worker,
            initargs=(self._queue,),
        )

    @staticmethod
    def _kill_pool(executor: ProcessPoolExecutor, queue: Any) -> None:
        # ``_processes`` is private, but it is the only handle on the worker processes and has
        # been stable across CPython 3.8 to 3.14; killing is the only way to stop OCCT calls.
        found: dict[int, Any] = getattr(executor, "_processes", None) or {}
        processes: list[Any] = list(found.values())
        for process in processes:
            process.kill()
        executor.shutdown(wait=False, cancel_futures=True)
        queue.cancel_join_thread()
        queue.close()

    def _restart_pool(self) -> None:
        """Replace the pool and resubmit every unfinished job on the new one."""
        self._drain_progress()
        old_executor, old_queue = self._executor, self._queue
        self._start_pool()
        self._kill_pool(old_executor, old_queue)
        for job in list(self._jobs.values()):
            job.started = False
            self._submit(job)

    def _submit(self, job: _Job) -> None:
        try:
            future = self._executor.submit(run_job, job.id, job.function, *job.args)
        except (BrokenProcessPool, RuntimeError):
            self._start_pool()
            future = self._executor.submit(run_job, job.id, job.function, *job.args)
        job.future = future
        future.add_done_callback(lambda f, job_id=job.id: self._done.put((job_id, f)))

    # -- main-thread handlers --------------------------------------------------------------

    def _drain_progress(self) -> None:
        while True:
            try:
                job_id, phase, fraction = self._queue.get_nowait()
            except (Empty, OSError, ValueError):
                break
            job = self._jobs.get(job_id)
            if job is None:
                continue
            if phase == START_PHASE:
                job.started = True
            else:
                self.on_progress.emit(job_id, phase, fraction)

    def _on_done(self, job_id: int, future: "Future[Any]") -> None:
        job = self._jobs.get(job_id)
        if self._closed or job is None or job.future is not future:
            return  # cancelled, resubmitted on a new pool, or shut down
        self._drain_progress()
        if future.cancelled():
            del self._jobs[job_id]
            self.on_cancelled.emit(job_id)
        elif (error := future.exception()) is None:
            del self._jobs[job_id]
            self.on_finished.emit(job_id, future.result())
        elif isinstance(error, BrokenProcessPool):
            self._handle_broken_pool()
        else:
            del self._jobs[job_id]
            self.on_failed.emit(job_id, f"{type(error).__name__}: {error}")
        self._check_idle()

    def _handle_broken_pool(self) -> None:
        """A worker died. Fail jobs that ran out of attempts and resubmit the rest.

        Jobs known to have started count an attempt. A process that dies at once may not
        have flushed its start message, so if no job is known to have started, every job
        counts one, which guarantees a crashing job cannot be retried forever.
        """
        jobs = list(self._jobs.values())
        suspects = [job for job in jobs if job.started] or jobs
        for job in suspects:
            job.attempts += 1
        for job in jobs:
            if job.attempts >= MAX_ATTEMPTS:
                del self._jobs[job.id]
                self.on_failed.emit(job.id, f"{WorkerCrashed.__name__}: the worker process died")
        self._restart_pool()

    def _check_idle(self) -> None:
        if not self._jobs:
            if self._resize_when_idle and not self._closed:
                self._resize_when_idle = False
                self._restart_pool()
            self.on_idle.emit()
