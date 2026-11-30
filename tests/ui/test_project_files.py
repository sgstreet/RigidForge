"""Save, open and recover in the window (M2 task 13). Dialogs are answered by the test."""

import json
import os
import shutil
import socket
from collections.abc import Sequence
from pathlib import Path
from uuid import uuid4

import pytest

pytest.importorskip("PySide6")

from pytestqt.qtbot import QtBot

from rigidforge.core import edits
from rigidforge.core.container import is_container
from rigidforge.core.project import PROJECT_FILE, load_project
from rigidforge.core.recovery import LOCK_FILE, RECOVERY_FILE, read_lock
from rigidforge.core.store import FileStore
from rigidforge.ui.main_window import MainWindow
from rigidforge.ui.project_files import (
    CANCEL,
    DONT_SAVE,
    OVERWRITE,
    READ_ONLY,
    RECOVER,
    SAVE,
)

pytestmark = pytest.mark.gui

HORN = Path(__file__).parent.parent / "data" / "hexapod-leg" / "xl330-drive-horn.step"


class Answers:
    """Answers dialogs by title, and records every question."""

    def __init__(self, **by_title: str) -> None:
        self.by_title = {k.replace("_", " "): v for k, v in by_title.items()}
        self.asked: list[tuple[str, str]] = []

    def __call__(self, title: str, text: str, choices: Sequence[str]) -> str:
        self.asked.append((title, text))
        answer = self.by_title.get(title)
        if answer is not None:
            assert answer in choices, (title, choices)
            return answer
        return DONT_SAVE if DONT_SAVE in choices else choices[-1]

    def titles(self) -> list[str]:
        return [t for t, _ in self.asked]


def _window(qtbot: QtBot, answers: Answers | None = None) -> MainWindow:
    window = MainWindow()
    window.ask = answers or Answers()  # type: ignore[method-assign]
    qtbot.addWidget(window)
    return window


def _import(qtbot: QtBot, window: MainWindow, path: Path = HORN) -> None:
    window.import_step(path)
    qtbot.waitUntil(lambda: bool(window.document.model.parts), timeout=60_000)


def _saved_project(qtbot: QtBot, tmp_path: Path) -> Path:
    window = _window(qtbot)
    _import(qtbot, window)
    assert window.files.save_as(tmp_path / "robot", folder=True)  # folder internals checked
    window.close()
    return tmp_path / "robot"


def test_save_as_writes_the_project_and_its_assets(qtbot: QtBot, tmp_path: Path) -> None:
    window = _window(qtbot)
    _import(qtbot, window)
    window.document.execute("Make link", lambda m: edits.make_link_from_parts(m, [m.parts[0].id]))
    assert window.windowTitle().startswith("RigidForge *")
    assert window.files.save_as(tmp_path / "robot", folder=True)
    project = tmp_path / "robot"
    assert load_project(project).model == window.document.model
    (asset,) = (project / "assets").iterdir()
    assert asset.name == window.document.model.parts[0].source.asset
    assert read_lock(project).pid == os.getpid()  # type: ignore[union-attr]
    assert window.windowTitle() == "robot - RigidForge"
    assert window.document.undo_stack.is_clean()
    window.close()
    assert not (project / LOCK_FILE).exists()
    assert (project / "workspace.json").exists()


def test_reopen_loads_model_and_geometry(qtbot: QtBot, tmp_path: Path) -> None:
    project = _saved_project(qtbot, tmp_path)
    window = _window(qtbot)
    assert window.files.open(project)
    assert len(window.document.model.parts) == 1
    qtbot.waitUntil(lambda: bool(window.viewport.parts), timeout=60_000)
    assert window.document.undo_stack.is_clean()
    assert window.mass.parts or window.document.units  # unit results came with the geometry


def test_save_on_an_untitled_project_asks_where(qtbot: QtBot, tmp_path: Path) -> None:
    window = _window(qtbot)
    asked: list[str] = []
    window.choose_save_path = lambda title, suggested, folder: (
        asked.append(title),
        (tmp_path / "a.rforge", False),
    )[1]  # type: ignore[method-assign]
    assert window.files.save()
    assert asked == ["Save Project As"] and is_container(tmp_path / "a.rforge")


def test_save_as_refuses_a_non_empty_directory(qtbot: QtBot, tmp_path: Path) -> None:
    answers = Answers()
    window = _window(qtbot, answers)
    target = tmp_path / "x.rforge"
    target.mkdir()
    (target / "other.txt").write_text("not a project")
    assert not window.files.save_as(target)
    assert answers.titles() == ["Save Project As"]
    assert not (target / PROJECT_FILE).exists()


def test_unsaved_changes_are_asked_about(qtbot: QtBot, tmp_path: Path) -> None:
    answers = Answers(Unsaved_Changes=CANCEL)
    window = _window(qtbot, answers)
    window.document.execute("Add link", lambda m: edits.add_link(m))
    assert not window.files.new()
    assert window.document.model.links
    answers.by_title["Unsaved Changes"] = DONT_SAVE
    assert window.files.new()
    assert not window.document.model.links and window.document.undo_stack.is_clean()


def test_autosave_then_recover_after_a_crash(qtbot: QtBot, tmp_path: Path) -> None:
    project = _saved_project(qtbot, tmp_path)
    window = _window(qtbot)
    window.files.open(project)
    assert not window.files.autosave()  # nothing unsaved
    window.document.execute("Rename", lambda m: setattr(m, "name", "edited"))
    assert window.files.autosave()
    assert not window.files.autosave()  # unchanged since the last one
    recovery = (project / RECOVERY_FILE).read_bytes()
    window.document.undo_stack.undo()
    assert not window.files.autosave() and not (project / RECOVERY_FILE).exists()
    window.close()

    # a crash: the recovery file and a dead process's lock are left behind
    (project / RECOVERY_FILE).write_bytes(recovery)
    lock = {"pid": 2**22 - 7, "host": socket.gethostname(), "user": "u", "started": "t"}
    (project / LOCK_FILE).write_text(json.dumps(lock))
    answers = Answers(Recover_Unsaved_Changes=RECOVER)
    again = _window(qtbot, answers)
    assert again.files.open(project)
    assert answers.titles() == ["Recover Unsaved Changes"]
    assert again.document.model.name == "edited"
    assert not again.document.undo_stack.is_clean()
    again.document.undo_stack.undo()
    assert again.document.model.name == "robot"
    assert read_lock(project).pid == os.getpid()  # type: ignore[union-attr]


def test_discarding_a_recovery_removes_it(qtbot: QtBot, tmp_path: Path) -> None:
    project = _saved_project(qtbot, tmp_path)
    window = _window(qtbot)
    window.files.open(project)
    window.document.execute("Rename", lambda m: setattr(m, "name", "edited"))
    window.files.autosave()
    recovery = (project / RECOVERY_FILE).read_bytes()
    window.close()
    (project / RECOVERY_FILE).write_bytes(recovery)
    again = _window(qtbot, Answers(Recover_Unsaved_Changes="Discard"))
    assert again.files.open(project)
    assert again.document.model.name == "robot"
    assert not (project / RECOVERY_FILE).exists()


def test_a_project_open_elsewhere_can_be_opened_read_only(qtbot: QtBot, tmp_path: Path) -> None:
    project = _saved_project(qtbot, tmp_path)
    lock = {"pid": os.getppid(), "host": socket.gethostname(), "user": "u", "started": "t"}
    (project / LOCK_FILE).write_text(json.dumps(lock))
    answers = Answers(Project_In_Use=CANCEL)
    window = _window(qtbot, answers)
    assert not window.files.open(project)
    answers.by_title["Project In Use"] = READ_ONLY
    assert window.files.open(project)
    assert window.document.read_only and "(read-only)" in window.windowTitle()
    assert not window.files.save()  # goes to Save As, which the test declines
    assert not window.files.autosave()
    window.close()
    assert read_lock(project).pid == os.getppid()  # type: ignore[union-attr]


def test_outside_edits_are_not_overwritten_silently(qtbot: QtBot, tmp_path: Path) -> None:
    project = _saved_project(qtbot, tmp_path)
    answers = Answers(Project_Changed_on_Disk=CANCEL)
    window = _window(qtbot, answers)
    window.files.open(project)
    text = (project / PROJECT_FILE).read_text().replace('"robot"', '"outside"')
    (project / PROJECT_FILE).write_text(text)
    window.document.execute("Add link", lambda m: edits.add_link(m))
    assert not window.files.save()
    answers.by_title["Project Changed on Disk"] = OVERWRITE
    assert window.files.save()
    assert load_project(project).model.links


def test_changed_sources_are_hinted(qtbot: QtBot, tmp_path: Path) -> None:
    original = tmp_path / "horn.step"
    shutil.copy(HORN, original)
    window = _window(qtbot)
    _import(qtbot, window, original)
    window.files.save_as(tmp_path / "robot")
    window.close()
    with original.open("a") as file:
        file.write("/* edited */\n")
    answers = Answers()
    again = _window(qtbot, answers)
    again.files.open(tmp_path / "robot.rforge")
    assert "changed since import" in again.log_view.toPlainText()
    # only a comment was added: the content check finds the same geometry (M3 task 6)
    qtbot.waitUntil(lambda: not again.source_checker.jobs, timeout=60_000)
    assert "geometry is unchanged" in again.log_view.toPlainText()
    assert "Source Files Changed" not in answers.titles()


def test_undo_past_a_save_keeps_the_asset(qtbot: QtBot, tmp_path: Path) -> None:
    window = _window(qtbot)
    _import(qtbot, window)
    window.files.save_as(tmp_path / "robot", folder=True)
    window.document.undo_stack.undo()  # the import
    assert not window.document.model.parts
    window.files.save()
    assert list((tmp_path / "robot" / "assets").iterdir())  # undo history uses it
    window.document.undo_stack.redo()
    assert window.files.save()


def test_open_refuses_a_directory_without_a_project(qtbot: QtBot, tmp_path: Path) -> None:
    answers = Answers()
    window = _window(qtbot, answers)
    assert not window.files.open(tmp_path)
    assert answers.titles() == ["Open Project"]


def test_save_in_a_never_saved_directory_asks_where(qtbot: QtBot, tmp_path: Path) -> None:
    window = _window(qtbot)
    window.files.open(tmp_path, create=True)  # rforge-gui <dir> on a directory without a project
    asked: list[str] = []
    window.choose_save_path = lambda title, suggested, folder: (asked.append(title), None)[1]  # type: ignore[method-assign]
    assert not window.files.save()
    assert asked == ["Save Project As"] and not (tmp_path / PROJECT_FILE).exists()
    window.choose_save_path = lambda title, suggested, folder: (tmp_path / "leg", False)  # type: ignore[method-assign]
    assert window.files.save()
    assert (tmp_path / "leg.rforge").is_file()  # Save As writes a single file (issue #9)
    assert window.project_path == tmp_path / "leg.rforge"
    assert window.files.save()  # now saves in place without asking


def test_a_moved_pose_is_an_unsaved_change(qtbot: QtBot, tmp_path: Path) -> None:
    project = _saved_project(qtbot, tmp_path)
    joint = uuid4()
    answers = Answers()
    window = _window(qtbot, answers)
    assert window.files.open(project)
    assert not window.files.dirty
    window.document.set_joint_position(joint, 0.5)
    assert window.files.dirty and not window.files.model_dirty
    assert window.windowTitle().startswith("robot*")
    assert not window.files.autosave()  # the pose alone is not recovered
    window.close()  # Don't Save: workspace.json keeps the pose last saved
    assert answers.titles() == ["Unsaved Changes"]

    window = _window(qtbot, Answers(Unsaved_Changes=SAVE))
    assert window.files.open(project)
    assert window.document.joint_positions == {}
    window.document.set_joint_position(joint, 0.5)
    window.close()  # Save keeps it

    answers = Answers()
    window = _window(qtbot, answers)
    assert window.files.open(project)
    assert window.document.joint_positions == {joint: 0.5}
    assert not window.files.dirty
    window.close()
    assert answers.titles() == []


def test_quitting_an_untitled_project_with_a_moved_pose_asks(qtbot: QtBot) -> None:
    answers = Answers()
    window = _window(qtbot, answers)
    window.document.set_joint_position(uuid4(), 0.25)
    assert window.windowTitle() == "RigidForge *"
    window.close()
    assert answers.titles() == ["Unsaved Changes"]


def test_opening_a_project_fills_its_geometry_cache(qtbot: QtBot, tmp_path: Path) -> None:
    """M2 task 25: the second open reads the workers' results from cache/geometry."""
    from rigidforge.ui.main_window import MainWindow

    frame = Path(__file__).parent.parent / "data" / "hexapod-leg" / "coxa-frame.step"
    window = MainWindow()
    qtbot.addWidget(window)
    assert window.geometry_cache_dir() is None  # untitled: no cache
    window.import_step(frame)
    qtbot.waitUntil(lambda: bool(window.document.model.parts), timeout=60_000)
    project = tmp_path / "frame"
    assert window.files.save_as(project, folder=True)
    cache = project / "cache" / "geometry"
    assert window.geometry_cache_dir() == cache.resolve()
    for _ in range(2):
        assert window.files.new()
        assert window.files.open(project)
        qtbot.waitUntil(lambda: not window._geometry_jobs, timeout=60_000)
        assert window.document.geometry and len(window.viewport.parts) == 1
        assert len(list(cache.glob("*.pickle"))) == 1


def test_a_new_window_offers_an_untitled_project_left_unsaved(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    """M4 task 5: an untitled project's edits survive a quit without saving (SIGTERM, a
    crash) and come back, with their geometry, when RigidForge starts again."""
    import subprocess
    import sys

    from rigidforge.core.recovery import untitled_recovery_path
    from rigidforge.ui.project_files import untitled_recovery_folder

    window = _window(qtbot)
    _import(qtbot, window)
    parts = len(window.document.model.parts)
    assert "kept for recovery" in window.files.close_quietly()
    folder = untitled_recovery_folder()
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()
    untitled_recovery_path(folder).rename(untitled_recovery_path(folder, gone.pid))
    window.document.undo_stack.clear()  # this window closes quietly at teardown

    answers = Answers(Recover_Unsaved_Project=RECOVER)
    monkeypatch.setattr(
        MainWindow, "ask", lambda self, title, text, choices: answers(title, text, choices)
    )
    again = MainWindow()
    qtbot.addWidget(again)
    assert answers.titles() == ["Recover Unsaved Project"]
    assert again.document.store is None and len(again.document.model.parts) == parts
    assert again.files.model_dirty
    qtbot.waitUntil(lambda: bool(again.document.geometry), timeout=60_000)
    again.document.undo_stack.clear()


def test_a_single_file_project_round_trips_with_nothing_beside_it(
    qtbot: QtBot, tmp_path: Path
) -> None:
    """Issue #9: Save As writes one file; the lock, workspace and caches go to XDG folders,
    and reopening loads the model and its geometry from the file."""
    work = tmp_path / "work"
    work.mkdir()
    window = _window(qtbot)
    _import(qtbot, window)
    assert window.files.save_as(work / "robot")
    project = work / "robot.rforge"
    store = FileStore(project)
    assert is_container(project) and window.document.store == store
    assert read_lock(store.side_dir).pid == os.getpid()  # type: ignore[union-attr]
    assert window.geometry_cache_dir() == store.cache_dir / "geometry"
    assert window.windowTitle() == "robot.rforge - RigidForge"
    window.close()
    assert not (store.side_dir / LOCK_FILE).exists()
    assert (store.side_dir / "workspace.json").exists()
    assert sorted(p.name for p in work.iterdir()) == ["robot.rforge"]

    again = _window(qtbot)
    assert again.files.open(project)
    assert again.document.model.parts and again.document.undo_stack.is_clean()
    qtbot.waitUntil(lambda: bool(again.viewport.parts), timeout=60_000)
    asset = again.document.model.parts[0].source.asset
    assert again.document.asset_file(asset) is not None
    assert again.exporter.default_settings().out == work / "robot-export"


def test_save_as_dialog_swaps_the_suffix_with_the_file_type(qtbot: QtBot, tmp_path: Path) -> None:
    """PR #11 review: choosing the folder type drops ``.rforge`` from the name, and choosing
    the file type puts it back (the user's report: it stayed on with the desktop's dialog)."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QComboBox, QLineEdit

    from rigidforge.ui.file_dialogs import FOLDER_FILTER, PROJECT_FILTER

    window = MainWindow()
    qtbot.addWidget(window)
    dialog = window.save_dialog("Save Project As", tmp_path / "leg.rforge", False)
    qtbot.addWidget(dialog)
    dialog.show()
    types = dialog.findChild(QComboBox, "fileTypeCombo")
    name = dialog.findChild(QLineEdit, "fileNameEdit")
    assert isinstance(types, QComboBox) and isinstance(name, QLineEdit)
    assert name.text() == "leg.rforge" and dialog.selectedNameFilter() == PROJECT_FILTER

    def pick(name_filter: str) -> None:  # with the keyboard, as a user does
        key = Qt.Key.Key_Down if name_filter == FOLDER_FILTER else Qt.Key.Key_Up
        types.setFocus()
        QTest.keyClick(types, key)
        assert types.currentText() == name_filter

    pick(FOLDER_FILTER)
    assert name.text() == "leg" and dialog.selectedNameFilter() == FOLDER_FILTER
    pick(PROJECT_FILTER)
    assert name.text() == "leg.rforge"
    dialog.reject()


def test_open_dialog_takes_a_project_folder_itself(qtbot: QtBot, tmp_path: Path) -> None:
    """PR #11 review: Qt's own Open dialog opens a project folder chosen in it, or the one
    being shown, instead of going into it; a file or an ordinary folder is Qt's to handle."""
    from rigidforge.core.store import FolderStore
    from rigidforge.testing.models import two_mount_leg
    from rigidforge.ui.file_dialogs import ProjectOpenDialog

    project = tmp_path / "leg"
    store = FolderStore(project)
    store.prepare()
    store.save(two_mount_leg(), {})
    (tmp_path / "plain").mkdir()
    dialog = ProjectOpenDialog(None, "Open Project", tmp_path)
    qtbot.addWidget(dialog)
    dialog.selectFile(str(project))
    assert dialog.folder_project() == project
    dialog.accept()
    assert dialog.result() and dialog.chosen() == project

    inside = ProjectOpenDialog(None, "Open Project", project)
    qtbot.addWidget(inside)
    assert inside.folder_project() == project  # Open with no name, inside the folder
    plain = ProjectOpenDialog(None, "Open Project", tmp_path)
    qtbot.addWidget(plain)
    plain.selectFile(str(tmp_path / "plain"))
    assert plain.folder_project() is None
