"""File > Re-import Source File and Refresh From Source File (M3 task 5).

The new file loads in a worker like an import; ``app.reimport`` matches it and applies the
result. This module only runs the job, shows the report dialog (where the user decides what
happens to parts whose piece is gone: keep them on the old file, delete them, or use a new
piece instead) and logs the outcome. The window's ``choose_reimport_file`` and
``choose_reimport`` show the file chooser and the dialog; tests replace them.
"""

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from rigidforge.app import reimport as reimport_view
from rigidforge.app.action_log import action
from rigidforge.app.reimport import ReimportPlan
from rigidforge.core.project import asset_path
from rigidforge.core.recovery import StaleSource
from rigidforge.core.reimport import LeafPath, parts_of_asset
from rigidforge.importers.tessellation import (
    DEFAULT_ANGULAR_DEFLECTION,
    DEFAULT_LINEAR_DEFLECTION,
)
from rigidforge.jobs import LoadedStep, SourceComparison, compare_source_files, load_step

if TYPE_CHECKING:
    from rigidforge.ui.main_window import MainWindow

KEEP = "keep"
DELETE = "delete"


@dataclass
class ReimportChoice:
    """What the user chose in the report dialog for the pieces gone from the new file."""

    remaps: dict[LeafPath, LeafPath] = field(default_factory=dict[LeafPath, LeafPath])
    delete: set[LeafPath] = field(default_factory=set[LeafPath])


def _path(path: LeafPath) -> str:
    return "/".join(path) or "(the whole file)"


class ReimportDialog(QDialog):
    """The change report, with a choice for each piece gone from the new file."""

    def __init__(self, plan: ReimportPlan, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Re-import Source File")
        self.setObjectName("reimport_dialog")
        self.plan = plan
        layout = QVBoxLayout(self)
        summary = QLabel(reimport_view.plan_text(plan))
        summary.setWordWrap(True)
        layout.addWidget(summary)

        changed = plan.changed
        self.table = QTableWidget(len(changed), 5)
        self.table.setObjectName("reimport_changes")
        self.table.setHorizontalHeaderLabels(
            ["Piece", "Matched by", "Volume", "Centre moved (mm)", "Placement"]
        )
        for row, change in enumerate(changed):
            cells = [
                _path(change.old),
                str(change.how),
                f"{change.volume_change * 100:+.2f} %",
                f"{change.com_shift * 1000:.3f}",
                f"{change.moved * 1000:.3f} mm, {math.degrees(change.turned):.2f}°",
            ]
            for column, text in enumerate(cells):
                self.table.setItem(row, column, QTableWidgetItem(text))
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.setVisible(bool(changed))
        layout.addWidget(self.table)

        self.orphans: dict[LeafPath, QComboBox] = {}
        if plan.matching.orphans:
            form = QFormLayout()
            layout.addLayout(form)
            for orphan in plan.matching.orphans:
                combo = QComboBox()
                combo.addItem("Keep its parts on the old file", KEEP)
                combo.addItem("Delete its parts", DELETE)
                for added in plan.matching.added:
                    combo.addItem(f"Use the new {_path(added)}", added)
                self.orphans[orphan] = combo
                form.addRow(f"{_path(orphan)}:", combo)
        for warning in plan.warnings:
            note = QLabel(f"Warning: {warning}")
            note.setWordWrap(True)
            layout.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.ok = buttons.addButton("Re-import", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(640, 420)

    def choice(self) -> ReimportChoice:
        result = ReimportChoice()
        for orphan, combo in self.orphans.items():
            data = combo.currentData()
            if data == DELETE:
                result.delete.add(orphan)
            elif isinstance(data, tuple):
                result.remaps[orphan] = data  # pyright: ignore[reportArgumentType]
        return result


class Reimporter(QObject):
    """Runs a re-import: load the new file in the worker, report, apply on OK."""

    def __init__(self, window: "MainWindow") -> None:
        super().__init__(window)
        self.window = window
        self.job: int | None = None
        self._pending: tuple[str, Path] | None = None
        self.queue: list[tuple[str, Path]] = []
        """Re-imports waiting their turn (one runs at a time), from the open-time offer."""
        window.worker.finished.connect(self._on_finished)
        window.worker.failed.connect(self._on_failed)
        window.worker.cancelled.connect(self._on_cancelled)

    def choose_and_start(self, asset: str) -> int | None:
        """File > Re-import Source File: pick the new file, starting at the original."""
        original = reimport_view.original_file(self.window.document, asset)
        path = self.window.choose_reimport_file(original)
        return self.start(asset, path) if path is not None else None

    def refresh(self, asset: str) -> int | None:
        """File > Refresh From Source File: re-read the file the parts came from."""
        original = reimport_view.original_file(self.window.document, asset)
        if original is None or not original.is_file():
            where = str(original) if original is not None else "(not recorded)"
            self.window.ask(
                "Refresh From Source File",
                f"The source file is not there any more:\n\n{where}\n\n"
                "Use Re-import Source File to choose its new place.",
                ["OK"],
            )
            return None
        return self.start(asset, original)

    def start_queue(self, items: list[tuple[str, Path]]) -> None:
        """Re-import these files one after another (each still shows its report)."""
        self.queue.extend(items)
        self._next()

    def _next(self) -> None:
        if self.job is not None or not self.queue:
            return
        if self.window.geometry_loading():  # the old geometry is needed to match against
            QTimer.singleShot(250, self._next)
            return
        asset, path = self.queue.pop(0)
        if self.start(asset, path) is None:
            self._next()

    def start(self, asset: str, path: Path) -> int | None:
        if self.job is not None or not parts_of_asset(self.window.document.model, asset):
            return None
        action(f"re-import: {asset} from {path}")
        cache = self.window.geometry_cache_dir()
        self.job = self.window.worker.submit(
            load_step,
            str(path),
            None,
            DEFAULT_LINEAR_DEFLECTION,
            DEFAULT_ANGULAR_DEFLECTION,
            str(cache) if cache is not None else None,
        )
        self._pending = (asset, path)
        self.window.log(f"Re-importing {path.name}...")
        self.window.progress_bar.setFormat(f"{path.name}: %p%")
        self.window.show_busy(True)
        return self.job

    def _done(self, job_id: int) -> tuple[str, Path] | None:
        if job_id != self.job:
            return None
        self.job = None
        self.window.show_busy(False)
        pending, self._pending = self._pending, None
        return pending

    def _on_finished(self, job_id: int, result: Any) -> None:
        pending = self._done(job_id)
        if pending is None or not isinstance(result, LoadedStep):
            return
        asset, path = pending
        doc = self.window.document
        plan = reimport_view.plan_reimport(doc, asset, result, path)
        if isinstance(plan, str):
            self.window.log(f"Re-import of {path.name} refused: {plan}")
            self.window.ask("Re-import Source File", plan, ["OK"])
            self._next()
            return
        choice = self.window.choose_reimport(plan)
        if choice is None:
            self.window.log(f"Re-import of {path.name} cancelled")
            self._next()
            return
        outcome = reimport_view.apply_plan(doc, plan, choice.remaps, choice.delete)
        links = {p.link for p in doc.model.parts if p.id in set(outcome.updated) and p.link}
        warnings = reimport_view.frame_warnings(doc, doc.model, set(links))
        lines = [
            f"Re-imported {path.name}: {len(outcome.updated)} parts updated, "
            f"{len(outcome.added)} added, {len(outcome.deleted)} deleted, "
            f"{len(outcome.kept_orphans)} kept on the old file."
        ]
        lines += [f"Warning: {w}" for w in [*plan.warnings, *warnings]]
        text = "\n".join(lines)
        self.window.log(text)
        if warnings:
            self.window.ask("Re-import Finished", text, ["OK"])
        self._next()

    def _on_failed(self, job_id: int, message: str) -> None:
        pending = self._done(job_id)
        if pending is not None:
            self.window.log(f"Re-import of {pending[1].name} failed: {message}")
            self.window.ask(
                "Re-import Failed", f"{pending[1]} could not be read:\n\n{message}", ["OK"]
            )

    def _on_cancelled(self, job_id: int) -> None:
        if self._done(job_id) is not None:
            self.window.log("Re-import cancelled")
            self.queue.clear()


REIMPORT_NOW = "Re-import Now"
LATER = "Later"


class SourceChecker(QObject):
    """When a project opens, check source files whose hash changed (M3 task 6).

    A changed hash is not a change: CAD tools re-export unchanged parts with new bytes
    (M3 spike 2). Each file is compared with the project's copy by content in a worker
    (``jobs.compare_source_files``); files whose geometry is the same are only logged, and
    for real changes the user is offered a re-import now (one file after another, each
    with its report) or later (File > Re-import Source File or Refresh From Source File).
    """

    def __init__(self, window: "MainWindow") -> None:
        super().__init__(window)
        self.window = window
        self.jobs: dict[int, StaleSource] = {}
        self.results: list[tuple[StaleSource, SourceComparison | str]] = []
        window.worker.finished.connect(self._on_finished)
        window.worker.failed.connect(self._on_failed)
        window.worker.cancelled.connect(self._on_cancelled)

    def check(self, changed: list[StaleSource]) -> None:
        project = self.window.document.project_dir
        if project is None:
            return
        self.results = []
        for source in changed:
            job = self.window.worker.submit(
                compare_source_files, str(asset_path(project, source.asset)), source.original_path
            )
            self.jobs[job] = source

    def _record(self, job_id: int, result: SourceComparison | str) -> None:
        source = self.jobs.pop(job_id)
        self.results.append((source, result))
        if not self.jobs:
            self._report()

    def _on_finished(self, job_id: int, result: Any) -> None:
        if job_id in self.jobs and isinstance(result, SourceComparison):
            self._record(job_id, result)

    def _on_failed(self, job_id: int, message: str) -> None:
        if job_id in self.jobs:
            self._record(job_id, message)

    def _on_cancelled(self, job_id: int) -> None:
        self.jobs.pop(job_id, None)

    def _report(self) -> None:
        real: list[tuple[StaleSource, SourceComparison]] = []
        for source, result in self.results:
            name = Path(source.original_path).name
            if isinstance(result, str):
                self.window.log(f"Could not compare {name} with the project's copy: {result}")
            elif result.identical:
                self.window.log(
                    f"{name} was saved again since import, but its geometry is unchanged: "
                    "nothing to re-import"
                )
            else:
                real.append((source, result))
        if not real:
            return
        lines = "\n".join(
            f"  {Path(s.original_path).name}: {c.changed} changed, {c.gone} gone, "
            f"{c.added} new ({s.parts} parts use it)"
            for s, c in real
        )
        count = len(real)
        text = (
            f"{count} source file{'s' * (count != 1)} changed in CAD since import:\n\n{lines}"
            "\n\nRe-import now to see each change report, or later with File > Refresh From "
            "Source File. Until then the project keeps the copies it imported."
        )
        self.window.log(text)
        if self.window.ask("Source Files Changed", text, [REIMPORT_NOW, LATER]) == REIMPORT_NOW:
            self.window.reimporter.start_queue([(s.asset, Path(s.original_path)) for s, _c in real])
