"""File > Export in the window (M2 task 14). Dialogs are answered by the test."""

from collections.abc import Sequence
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from pytestqt.qtbot import QtBot

from rigidforge.core import edits
from rigidforge.core.model import Density, RobotModel
from rigidforge.ui.export_dialog import ExportDialog, ExportSettings
from rigidforge.ui.main_window import MainWindow

pytestmark = pytest.mark.gui

HORN = Path(__file__).parent.parent / "data" / "hexapod-leg" / "xl330-drive-horn.step"


class Asked:
    def __init__(self) -> None:
        self.asked: list[tuple[str, str]] = []

    def __call__(self, title: str, text: str, choices: Sequence[str]) -> str:
        self.asked.append((title, text))
        return "Don't Save" if "Don't Save" in choices else choices[-1]


def _window_with_link(qtbot: QtBot) -> tuple[MainWindow, Asked]:
    window = MainWindow()
    asked = Asked()
    window.ask = asked  # type: ignore[method-assign]
    qtbot.addWidget(window)
    window.import_step(HORN)
    qtbot.waitUntil(lambda: bool(window.document.model.parts), timeout=60_000)

    def make_link(model: RobotModel) -> None:
        edits.make_link_from_parts(model, [p.id for p in model.parts])
        for part in model.parts:
            part.mass = Density(density=1240.0)

    window.document.execute("Make link", make_link)
    return window, asked


def test_export_runs_in_the_worker_and_reports(qtbot: QtBot, tmp_path: Path) -> None:
    window, asked = _window_with_link(qtbot)  # untitled: the asset is still pending
    out = tmp_path / "out"
    window.choose_export_settings = (  # type: ignore[method-assign]
        lambda settings, issues, blocked: ExportSettings(
            out, ("urdf", "mjcf"), True, "dae", "coarse"
        )
    )
    assert window.exporter.open_dialog() is not None
    qtbot.waitUntil(lambda: window.exporter.job is None, timeout=60_000)
    name = window.document.model.name
    assert (out / f"{name}.urdf").is_file() and (out / f"{name}.xml").is_file()
    assert any((out / "meshes").glob("*.dae")) and any((out / "meshes").glob("*.stl"))
    title, text = asked.asked[-1]
    assert title == "Export Finished", text
    assert "MuJoCo compiles the MJCF" in text
    assert window.exporter.default_settings() == ExportSettings(
        out.resolve(), ("urdf", "mjcf"), True, "dae", "coarse"
    )
    window.close()


def test_missing_mass_blocks_the_export(qtbot: QtBot, tmp_path: Path) -> None:
    window, _ = _window_with_link(qtbot)
    part = window.document.model.parts[0].id

    def clear(model: RobotModel) -> None:
        next(p for p in model.parts if p.id == part).mass = None

    window.document.execute("Clear mass", clear)
    issues, blocked = window.exporter.issues()
    assert blocked and any("no mass source" in i for i in issues)
    assert window.exporter.run(ExportSettings(tmp_path / "out")) is None
    window.close()


def test_validation_errors_block_the_export(qtbot: QtBot, tmp_path: Path) -> None:
    window, asked = _window_with_link(qtbot)
    link = window.document.model.links[0]
    window.document.execute("Add link", lambda m: edits.add_link(m, link.name))  # same name
    issues, blocked = window.exporter.issues()
    assert blocked and any(i.startswith("Error") for i in issues)
    assert window.exporter.run(ExportSettings(tmp_path / "out")) is None
    assert asked.asked[-1][0] == "Export"
    assert not (tmp_path / "out").exists()
    window.close()


def test_dialog_collects_settings(qtbot: QtBot, tmp_path: Path) -> None:
    dialog = ExportDialog(ExportSettings(tmp_path), ["Warning: something"], blocked=False)
    qtbot.addWidget(dialog)
    assert dialog.export_button.isEnabled()
    dialog.mjcf.setChecked(False)
    dialog.urdf_mesh.setCurrentIndex(dialog.urdf_mesh.findData("dae"))
    assert dialog.settings() == ExportSettings(tmp_path, ("urdf",), True, "dae")
    dialog.urdf_mesh.setCurrentIndex(dialog.urdf_mesh.findData("dae_link"))
    assert dialog.settings().urdf_visual_format == "dae_link"
    assert dialog.settings().mesh_detail == "medium"  # the default
    assert ExportDialog(ExportSettings(tmp_path), [], False).settings().urdf_visual_format == (
        "dae_link"
    )  # one COLLADA file per link by default
    dialog.detail.setCurrentIndex(dialog.detail.findData("coarse"))
    assert dialog.settings().mesh_detail == "coarse"
    dialog.urdf.setChecked(False)
    assert not dialog.export_button.isEnabled()  # nothing to export
    dialog.urdf.setChecked(True)
    dialog.meshes.setChecked(False)
    assert not dialog.urdf_mesh.isEnabled() and not dialog.detail.isEnabled()
    blocked = ExportDialog(ExportSettings(tmp_path), ["Error: bad"], blocked=True)
    qtbot.addWidget(blocked)
    assert not blocked.export_button.isEnabled()


def test_default_folder_is_beside_the_project(qtbot: QtBot, tmp_path: Path) -> None:
    window, _ = _window_with_link(qtbot)
    name = window.document.model.name
    assert window.exporter.default_settings().out == Path.home() / f"{name}-export"  # untitled
    assert window.files.save_as(tmp_path / "walker")
    project = tmp_path / "walker.rforge"
    assert window.document.project_path == project and project.is_file()
    # a single file: the export folder goes beside it (issue #9)
    assert window.exporter.default_settings() == ExportSettings(tmp_path / "walker-export")
    assert window.exporter.run(window.exporter.default_settings()) is not None
    qtbot.waitUntil(lambda: window.exporter.job is None, timeout=60_000)
    names = sorted(p.name for p in (tmp_path / "walker-export").iterdir() if p.is_file())
    assert names == ["walker.urdf", "walker.xml"]  # named after the project
    window.close()


def test_default_folder_follows_the_project_through_save_as(qtbot: QtBot, tmp_path: Path) -> None:
    """User report on PR #11: a project saved as a new file kept exporting into the old
    project's export folder. The default folder is remembered as "the default", not as a
    path, and a remembered folder that is another project's default is ignored."""
    window, _ = _window_with_link(qtbot)
    assert window.files.save_as(tmp_path / "walker", folder=True)
    assert window.exporter.run(window.exporter.default_settings()) is not None
    qtbot.waitUntil(lambda: window.exporter.job is None, timeout=60_000)
    assert window.files.save_as(tmp_path / "walker")
    assert window.exporter.default_settings().out == tmp_path / "walker-export"
    # a workspace from before the fix, holding the folder project's export folder
    stale = {"out": str(tmp_path / "walker" / "export"), "formats": ["urdf"]}
    window.workspace = window.workspace.model_copy(update={"export": stale})
    settings = window.exporter.default_settings()
    assert settings.out == tmp_path / "walker-export" and settings.formats == ("urdf",)
    custom = {"out": str(tmp_path / "mine"), "formats": ["urdf"]}
    window.workspace = window.workspace.model_copy(update={"export": custom})
    assert window.exporter.default_settings().out == tmp_path / "mine"  # the user's choice
    window.close()


def test_sdf_is_offered_and_checked_by_gazebo(qtbot: QtBot, tmp_path: Path) -> None:
    """M3 task 2: SDF is a third format; the report says whether ``gz sdf -k`` accepts it."""
    import shutil

    dialog = ExportDialog(ExportSettings(tmp_path), [], blocked=False)
    qtbot.addWidget(dialog)
    assert not dialog.sdf.isChecked()  # off by default
    dialog.urdf.setChecked(False)
    dialog.mjcf.setChecked(False)
    assert not dialog.export_button.isEnabled()
    dialog.sdf.setChecked(True)
    assert dialog.export_button.isEnabled() and dialog.settings().formats == ("sdf",)

    window, asked = _window_with_link(qtbot)
    out = tmp_path / "out"
    window.choose_export_settings = (  # type: ignore[method-assign]
        lambda settings, issues, blocked: ExportSettings(out, ("sdf",), True, "stl", "coarse")
    )
    assert window.exporter.open_dialog() is not None
    qtbot.waitUntil(lambda: window.exporter.job is None, timeout=60_000)
    name = window.document.model.name
    assert (out / f"{name}.sdf").is_file() and any((out / "meshes").glob("*.stl"))
    title, text = asked.asked[-1]
    if shutil.which("gz"):
        assert title == "Export Finished" and "Gazebo accepts the SDF" in text, text
    else:
        assert "not checked" in text
    assert window.exporter.default_settings().formats == ("sdf",)  # remembered
    window.close()


def test_usd_is_offered_and_checked(qtbot: QtBot, tmp_path: Path) -> None:
    """M3 task 3: USD is a fourth format; the report says whether the package opens."""
    dialog = ExportDialog(ExportSettings(tmp_path), [], blocked=False)
    qtbot.addWidget(dialog)
    assert not dialog.usd.isChecked()
    for box in (dialog.urdf, dialog.mjcf):
        box.setChecked(False)
    dialog.usd.setChecked(True)
    assert dialog.export_button.isEnabled() and dialog.settings().formats == ("usd",)

    window, asked = _window_with_link(qtbot)
    out = tmp_path / "out"
    window.choose_export_settings = (  # type: ignore[method-assign]
        lambda settings, issues, blocked: ExportSettings(out, ("usd",), True, "stl", "coarse")
    )
    assert window.exporter.open_dialog() is not None
    qtbot.waitUntil(lambda: window.exporter.job is None, timeout=60_000)
    assert any((out / "usd").glob("*.usda")) and (out / "usd" / "payloads" / "base.usda").is_file()
    title, text = asked.asked[-1]
    assert title == "Export Finished" and "The USD package opens" in text, text
    window.close()
