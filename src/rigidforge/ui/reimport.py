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

from PySide6.QtCore import QObject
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
from rigidforge.core.reimport import LeafPath, parts_of_asset
from rigidforge.importers.tessellation import (
    DEFAULT_ANGULAR_DEFLECTION,
    DEFAULT_LINEAR_DEFLECTION,
)
from rigidforge.jobs import LoadedStep, load_step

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
            return
        choice = self.window.choose_reimport(plan)
        if choice is None:
            self.window.log(f"Re-import of {path.name} cancelled")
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
