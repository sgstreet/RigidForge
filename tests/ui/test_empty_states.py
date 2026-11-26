"""Import error dialogs and empty states (M2 task 15). Dialogs are answered by the test."""

from collections.abc import Sequence
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from pytestqt.qtbot import QtBot

from rigidforge.ui.main_window import MainWindow
from rigidforge.viewport.widget import EMPTY_HINT

pytestmark = pytest.mark.gui

HORN = Path(__file__).parent.parent / "data" / "hexapod-leg" / "xl330-drive-horn.step"


class Asked:
    def __init__(self) -> None:
        self.asked: list[tuple[str, str]] = []

    def __call__(self, title: str, text: str, choices: Sequence[str]) -> str:
        self.asked.append((title, text))
        return "Don't Save" if "Don't Save" in choices else choices[-1]


def _window(qtbot: QtBot) -> tuple[MainWindow, Asked]:
    window = MainWindow()
    asked = Asked()
    window.ask = asked  # type: ignore[method-assign]
    qtbot.addWidget(window)
    return window, asked


def test_new_project_shows_how_to_start(qtbot: QtBot) -> None:
    window, _ = _window(qtbot)
    assert window.tree.is_empty and window.tree.model().rowCount() == 0
    assert window.viewport.hint == EMPTY_HINT
    window.import_step(HORN)
    assert window.viewport.hint == "Loading..."
    qtbot.waitUntil(lambda: bool(window.document.model.parts), timeout=60_000)
    assert not window.tree.is_empty and window.tree.model().rowCount() > 0
    window.close()


def test_unreadable_file_explains_itself(qtbot: QtBot, tmp_path: Path) -> None:
    window, asked = _window(qtbot)
    bad = tmp_path / "bracket.stl"
    bad.write_text("solid bracket\nendsolid bracket\n")
    job = window.import_step(bad)
    qtbot.waitUntil(lambda: job not in window._imports, timeout=60_000)
    title, text = asked.asked[-1]
    assert title == "Import Failed"
    assert text.startswith("bracket.stl is not a STEP file that RigidForge can read."), text
    assert "this file ends in .stl" in text
    assert window.viewport.hint == EMPTY_HINT  # back to how to start
    assert window.tree.is_empty
    window.close()


def test_missing_project_geometry_is_reported_once(qtbot: QtBot) -> None:
    window, asked = _window(qtbot)
    window._geometry_jobs.update({901: ("d1", "a-1.step"), 902: ("d2", "b-2.step")})
    window._on_job_failed(901, "StepImportError: could not read STEP file: /p/a-1.step")
    assert not asked.asked  # waits for the other file
    window._on_job_failed(902, "WorkerCrashed: the worker process died")
    title, text = asked.asked[-1]
    assert title == "Some Geometry Is Missing"
    assert "of 2 files" in text and "• a-1.step:" in text and "• b-2.step:" in text
    assert len(asked.asked) == 1
    window.close()
