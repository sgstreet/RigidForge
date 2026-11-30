"""The property panel's Compute (M3 task 4): collision hulls or coacd pieces in a worker.

The computation and its cache are headless (``jobs.compute_collision_shapes``,
``rigidforge.collision_cache``); this only submits the job and refreshes the panel and the
viewport's collision shapes when it is done.
"""

from typing import TYPE_CHECKING, Any
from uuid import UUID

from PySide6.QtCore import QObject

from rigidforge.app.action_log import action
from rigidforge.jobs import compute_collision_shapes

if TYPE_CHECKING:
    from rigidforge.ui.main_window import MainWindow


class CollisionComputer(QObject):
    def __init__(self, window: "MainWindow") -> None:
        super().__init__(window)
        self.window = window
        self.job: int | None = None
        window.worker.progress.connect(self._on_progress)
        window.worker.finished.connect(self._on_finished)
        window.worker.failed.connect(self._on_failed)
        window.worker.cancelled.connect(self._on_cancelled)

    def compute(self, part_ids: list[UUID]) -> int | None:
        """Start computing; ``None`` if nothing to do, no project, or already running."""
        doc = self.window.document
        cache = doc.cache_dir
        if not part_ids or cache is None or self.job is not None:
            return None
        names = [p.name for p in doc.model.parts if p.id in set(part_ids)]
        action(f"compute collision shapes: {', '.join(names)}")
        self.job = self.window.worker.submit(
            compute_collision_shapes,
            doc.model.model_dump_json(),
            str(cache),
            {name: str(path) for name, path in doc.asset_files.items()},
            [str(i) for i in part_ids],
        )
        count = len(part_ids)
        self.window.log(f"Computing collision shapes for {count} part{'s' * (count != 1)}...")
        self.window.progress_bar.setFormat("Collision shapes: %p%")
        self.window.progress_bar.setValue(0)
        self.window.show_busy(True)
        return self.job

    def _done(self, job_id: int) -> bool:
        if job_id != self.job:
            return False
        self.job = None
        self.window.show_busy(False)
        return True

    def _on_progress(self, job_id: int, _phase: str, fraction: float) -> None:
        if job_id == self.job:
            self.window.progress_bar.setValue(round(100 * fraction))

    def _on_finished(self, job_id: int, result: Any) -> None:
        if not self._done(job_id):
            return
        counts: dict[str, int] = result if isinstance(result, dict) else {}
        pieces = sum(counts.values())
        self.window.log(
            f"Collision shapes computed: {len(counts)} part{'s' * (len(counts) != 1)}, "
            f"{pieces} piece{'s' * (pieces != 1)} (kept in the project's cache, "
            "not saved in the project)"
        )
        self.window.properties.rebuild()
        self.window.update_collision_shapes()

    def _on_failed(self, job_id: int, message: str) -> None:
        if self._done(job_id):
            self.window.log(f"Computing collision shapes failed: {message}")
            text = f"The collision shapes could not be computed:\n\n{message}"
            self.window.ask("Collision Shapes", text, ["OK"])
            self.window.properties.rebuild()

    def _on_cancelled(self, job_id: int) -> None:
        if self._done(job_id):
            self.window.log("Computing collision shapes cancelled")
