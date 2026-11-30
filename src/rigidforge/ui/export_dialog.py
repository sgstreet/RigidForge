"""File > Export (M2 task 14): choose the formats and folder, export in a worker process.

``ExportDialog`` collects ``ExportSettings`` and lists what validation and the live mass
properties report (errors block the export, warnings are listed). ``Exporter`` runs
``jobs.export_model`` in the worker service, so the window stays live while meshes are
tessellated, then reports the files written, the exporters' warnings, whether MuJoCo
compiles the MJCF and whether Gazebo's ``gz sdf -k`` accepts the SDF (M3 task 2). The
last settings are kept per project in ``workspace.json``.

The window's ``choose_export_settings`` shows the dialog; tests replace it.
"""

import contextlib
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from rigidforge.app.action_log import action
from rigidforge.app.settings import MESH_DETAIL_LABELS, MESH_FORMATS
from rigidforge.core.store import another_project_export
from rigidforge.core.validation import Severity, validate
from rigidforge.jobs import ExportOutcome, export_model
from rigidforge.ui.file_dialogs import existing_folder

if TYPE_CHECKING:
    from rigidforge.ui.main_window import MainWindow

"""The default export folder, inside the project directory."""
URDF = "urdf"
MJCF = "mjcf"
SDF = "sdf"
USD = "usd"
FORMATS = (URDF, MJCF, SDF, USD)


@dataclass(frozen=True)
class ExportSettings:
    out: Path
    formats: tuple[str, ...] = (URDF, MJCF)
    meshes: bool = True
    """Write visual and collision mesh files (``meshes/``) and reference them."""
    urdf_visual_format: str = "dae_link"
    """``"stl"``, ``"dae"`` or ``"dae_link"`` (one COLLADA per link) for URDF visuals.
    MJCF, SDF and collision meshes are always STL, because MuJoCo does not read COLLADA."""
    mesh_detail: str = "medium"
    """``"fine"``, ``"medium"`` or ``"coarse"`` STEP tessellation (``pipeline.MESH_DETAILS``)."""


class ExportDialog(QDialog):
    def __init__(
        self,
        settings: ExportSettings,
        issues: list[str],
        blocked: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export")
        self.setObjectName("export_dialog")
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)

        self.urdf = QCheckBox("URDF")
        self.urdf.setObjectName("export_urdf")
        self.urdf.setChecked(URDF in settings.formats)
        self.mjcf = QCheckBox("MJCF (MuJoCo)")
        self.mjcf.setObjectName("export_mjcf")
        self.mjcf.setChecked(MJCF in settings.formats)
        self.sdf = QCheckBox("SDF (Gazebo)")
        self.sdf.setObjectName("export_sdf")
        self.sdf.setChecked(SDF in settings.formats)
        targets = QHBoxLayout()
        targets.addWidget(self.urdf)
        targets.addWidget(self.mjcf)
        targets.addWidget(self.sdf)
        self.usd = QCheckBox("USD (Isaac Sim)")
        self.usd.setObjectName("export_usd")
        self.usd.setChecked(USD in settings.formats)
        self.usd.setToolTip(
            "A layered USD package in usd/ (geometry and physics layers), as Isaac Sim 6.2 "
            "lays out its assets"
        )
        targets.addWidget(self.usd)
        targets.addStretch()
        form.addRow("Formats", targets)

        self.meshes = QCheckBox("Write visual and collision meshes")
        self.meshes.setObjectName("export_meshes")
        self.meshes.setChecked(settings.meshes)
        form.addRow("Meshes", self.meshes)
        self.urdf_mesh = QComboBox()
        self.urdf_mesh.setObjectName("export_urdf_mesh_format")
        for key, label in MESH_FORMATS.items():
            self.urdf_mesh.addItem(label, key)
        index = self.urdf_mesh.findData(settings.urdf_visual_format)
        self.urdf_mesh.setCurrentIndex(max(0, index))
        self.urdf_mesh.setToolTip(
            "MJCF, SDF and collision meshes are always STL (MuJoCo reads no COLLADA)"
        )
        form.addRow("URDF visual meshes", self.urdf_mesh)
        self.detail = QComboBox()
        self.detail.setObjectName("export_mesh_detail")
        for key, label in MESH_DETAIL_LABELS.items():
            self.detail.addItem(label, key)
        self.detail.setCurrentIndex(max(0, self.detail.findData(settings.mesh_detail)))
        self.detail.setToolTip(
            "Tessellation of STEP parts, for visual and collision meshes. Coarser meshes load "
            "faster; mass properties do not change"
        )
        form.addRow("Mesh detail", self.detail)

        self.folder = QLineEdit(str(settings.out))
        self.folder.setObjectName("export_folder")
        browse = QPushButton("Browse...")
        browse.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.folder, 1)
        row.addWidget(browse)
        form.addRow("Folder", row)

        if issues:
            text = QLabel("\n".join(issues))
            text.setObjectName("export_issues")
            text.setWordWrap(True)
            text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            layout.addWidget(text)

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.export_button = self.buttons.addButton(
            "Export", QDialogButtonBox.ButtonRole.AcceptRole
        )
        self.export_button.setObjectName("export_button")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self._blocked = blocked
        for widget in (self.urdf, self.mjcf, self.sdf, self.usd, self.meshes):
            widget.toggled.connect(self._update)
        self.folder.textChanged.connect(self._update)
        self._update()

    def _browse(self) -> None:
        path = existing_folder(self, "Export Folder", self.folder.text())
        if path is not None:
            self.folder.setText(str(path))

    def _update(self) -> None:
        self.urdf_mesh.setEnabled(self.urdf.isChecked() and self.meshes.isChecked())
        self.detail.setEnabled(self.meshes.isChecked())
        ok = (
            not self._blocked
            and any(box.isChecked() for box in (self.urdf, self.mjcf, self.sdf, self.usd))
            and bool(self.folder.text().strip())
        )
        self.export_button.setEnabled(ok)

    def settings(self) -> ExportSettings:
        boxes = ((URDF, self.urdf), (MJCF, self.mjcf), (SDF, self.sdf), (USD, self.usd))
        formats = tuple(f for f, box in boxes if box.isChecked())
        return ExportSettings(
            Path(self.folder.text().strip()).expanduser(),
            formats,
            self.meshes.isChecked(),
            str(self.urdf_mesh.currentData()),
            str(self.detail.currentData()),
        )


class Exporter(QObject):
    """Runs exports in the worker service and reports the outcome."""

    def __init__(self, window: "MainWindow") -> None:
        super().__init__(window)
        self.window = window
        self.job: int | None = None
        self.settings: ExportSettings | None = None
        window.worker.progress.connect(self._on_progress)
        window.worker.finished.connect(self._on_finished)
        window.worker.failed.connect(self._on_failed)
        window.worker.cancelled.connect(self._on_cancelled)

    # -- settings ------------------------------------------------------------------------

    def default_settings(self) -> ExportSettings:
        """The last settings used for this project, or its default export folder
        (``ProjectStore.export_dir``: ``export/`` in a project folder, ``<name>-export``
        beside a single file, or in the home directory while the project is untitled) with
        the mesh defaults from Edit > Settings."""
        ws = self.window.workspace
        doc = self.window.document
        stored = ws.export
        user = self.window.settings
        out = self._default_out()
        settings = ExportSettings(
            out,
            urdf_visual_format=user.export_urdf_visual_format,
            mesh_detail=user.export_mesh_detail,
        )
        if isinstance(stored, dict):
            with contextlib.suppress(TypeError, ValueError):
                remembered = Path(str(stored.get("out", out)))
                if doc.store is not None and another_project_export(remembered, doc.store):
                    remembered = out
                settings = ExportSettings(
                    remembered,
                    tuple(f for f in stored.get("formats", settings.formats) if f in FORMATS),
                    bool(stored.get("meshes", settings.meshes)),
                    str(stored["urdf_visual_format"])
                    if stored.get("urdf_visual_format") in MESH_FORMATS
                    else settings.urdf_visual_format,
                    str(stored["mesh_detail"])
                    if stored.get("mesh_detail") in MESH_DETAIL_LABELS
                    else settings.mesh_detail,
                )
        return settings

    def _default_out(self) -> Path:
        doc = self.window.document
        if doc.store is not None:
            return doc.store.export_dir
        return Path.home() / f"{doc.model.name or 'robot'}-export"

    def _remember(self, settings: ExportSettings) -> None:
        """Keep the settings in the workspace. The default folder is kept as no folder, so
        it follows the project through Save As instead of pointing at the old one."""
        stored: dict[str, object] = {
            "formats": list(settings.formats),
            "meshes": settings.meshes,
            "urdf_visual_format": settings.urdf_visual_format,
            "mesh_detail": settings.mesh_detail,
        }
        if settings.out != self._default_out():
            stored["out"] = str(settings.out)
        self.window.workspace = self.window.workspace.model_copy(update={"export": stored})

    def issues(self) -> tuple[list[str], bool]:
        """Validation messages for the dialog, and whether errors block the export."""
        doc = self.window.document
        issues = [*validate(doc.model).issues, *doc.mass_properties().issues]
        lines = list(
            dict.fromkeys(
                f"{'Error' if i.severity is Severity.ERROR else 'Warning'}: {i.message}"
                for i in issues
            )
        )
        return lines, any(i.severity is Severity.ERROR for i in issues)

    # -- running -------------------------------------------------------------------------

    def open_dialog(self) -> int | None:
        if self.job is not None:
            self.window.ask("Export", "An export is already running.", ["OK"])
            return None
        issues, blocked = self.issues()
        settings = self.window.choose_export_settings(self.default_settings(), issues, blocked)
        if settings is None:
            return None
        return self.run(settings)

    def run(self, settings: ExportSettings) -> int | None:
        """Start an export. Returns the job id, or ``None`` if it was refused."""
        if not settings.formats:
            return None
        issues, blocked = self.issues()
        if blocked:
            errors = "\n".join(i for i in issues if i.startswith("Error"))
            self.window.ask("Export", f"Fix these problems first:\n\n{errors}", ["OK"])
            return None
        out = settings.out.resolve()
        settings = replace(settings, out=out)
        if out.exists() and not out.is_dir():
            self.window.ask("Export", f"{out} is a file, not a folder.", ["OK"])
            return None
        doc = self.window.document
        store = doc.store
        if store is not None and (out == store.path or out == store.side_dir):
            self.window.ask(
                "Export", "Choose a folder other than the project folder itself.", ["OK"]
            )
            return None
        self._remember(settings)
        action(f"export: {', '.join(settings.formats)} to {out}")
        self.settings = settings
        self.job = self.window.worker.submit(
            export_model,
            doc.model.model_dump_json(),
            {name: str(path) for name, path in doc.asset_files.items()},
            str(doc.cache_dir) if doc.cache_dir is not None else None,
            str(out),
            list(settings.formats),
            settings.meshes,
            settings.urdf_visual_format,
            settings.mesh_detail,
            store.name if store is not None else None,
        )
        self.window.log(
            f"Exporting {' and '.join(f.upper() for f in settings.formats)} to {out}..."
        )
        self.window.progress_bar.setFormat("Export: %p%")
        self.window.progress_bar.setValue(0)
        self.window.show_busy(True)
        return self.job

    def _done(self, job_id: int) -> bool:
        if job_id != self.job:
            return False
        self.job = None
        self.window.show_busy(False)
        return True

    def _on_progress(self, job_id: int, phase: str, fraction: float) -> None:
        if job_id == self.job:
            self.window.progress_bar.setValue(round(100 * fraction))

    def _on_finished(self, job_id: int, result: Any) -> None:
        if not self._done(job_id) or not isinstance(result, ExportOutcome):
            return
        out = self.settings.out if self.settings is not None else Path()
        meshes = sum(1 for p in result.written if Path(p).parent.name == "meshes")
        top = [Path(p).name for p in result.written if Path(p).parent == out]
        lines = [f"Wrote {', '.join(top)}" + (f" and {meshes} mesh files" if meshes else "")]
        lines.append(f"to {out}.")
        lines += [f"Warning: {w}" for w in result.warnings]
        if result.mjcf_checked:
            lines.append(
                "MuJoCo compiles the MJCF."
                if result.mujoco_error is None
                else f"MuJoCo could not compile the MJCF:\n{result.mujoco_error}"
            )
        if result.sdf_checked:
            lines.append(
                "Gazebo accepts the SDF (gz sdf -k)."
                if result.sdf_error is None
                else f"Gazebo rejects the SDF (gz sdf -k):\n{result.sdf_error}"
            )
        elif any(Path(p).suffix == ".sdf" for p in result.written):
            lines.append("The SDF was not checked: Gazebo's gz tool is not installed.")
        if result.usd_checked:
            lines.append(
                "The USD package opens, with its articulation and rigid bodies."
                if result.usd_error is None
                else f"The USD package has a problem:\n{result.usd_error}"
            )
        text = "\n".join(lines)
        self.window.log(text)
        ok = result.mujoco_error is None and result.sdf_error is None and result.usd_error is None
        title = "Export Finished" if ok else "Export Has Problems"
        self.window.ask(title, text, ["OK"])

    def _on_failed(self, job_id: int, message: str) -> None:
        if self._done(job_id):
            self.window.log(f"Export failed: {message}")
            self.window.ask("Export Failed", f"The export failed:\n\n{message}", ["OK"])

    def _on_cancelled(self, job_id: int) -> None:
        if self._done(job_id):
            self.window.log("Export cancelled")

    def cancel(self) -> None:
        if self.job is not None:
            self.window.worker.cancel(self.job)
