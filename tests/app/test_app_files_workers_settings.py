"""Opening and saving, the worker pool and settings, without Qt (M2 task 27)."""

import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from rigidforge.app.document import Document
from rigidforge.app.files import CANCEL, DONT_SAVE, RECOVER, SAVE, SAVE_AS, ProjectFiles
from rigidforge.app.settings import (
    JsonSettingsStore,
    Settings,
    add_recent,
    colour_name,
    load_settings,
    recent_projects,
    save_settings,
)
from rigidforge.app.theme import ViewOptions
from rigidforge.app.workers import WorkerPool
from rigidforge.core import edits
from rigidforge.core.recovery import RECOVERY_FILE
from rigidforge.core.store import FileStore, FolderStore
from rigidforge.testing.jobs import echo_job, fail_job, sleep_job
from rigidforge.testing.models import two_mount_leg


class Host:
    """A front end that answers every question from a script."""

    def __init__(self, answers: Sequence[str] = ()) -> None:
        self.answers = list(answers)
        self.asked: list[str] = []
        self.logged: list[str] = []
        self.save_path: Path | None = None
        self.save_as_folder = False
        """The kind the user picks in the save dialog."""
        self.save_folder: bool | None = None
        """The kind the save dialog was offered first."""
        self.suggested: Path | None = None
        self.open_path: Path | None = None
        self.open_start: Path | None = None

    def ask(self, title: str, text: str, choices: Sequence[str]) -> str:
        self.asked.append(title)
        return self.answers.pop(0) if self.answers else choices[-1]

    def log(self, message: str) -> None:
        self.logged.append(message)

    def update_title(self) -> None:
        pass

    def cancel_imports(self) -> None:
        pass

    def choose_project_file(self, title: str, start: Path) -> Path | None:
        self.open_start = start
        return self.open_path

    def choose_save_path(
        self, title: str, suggested: Path, folder: bool
    ) -> tuple[Path, bool] | None:
        self.suggested, self.save_folder = suggested, folder
        return (self.save_path, self.save_as_folder) if self.save_path is not None else None

    def save_workspace(self) -> bool:
        return True

    def load_workspace(self) -> None:
        pass

    def reset_workspace(self) -> None:
        pass

    def note_recent(self, path: Path) -> None:
        pass

    def load_project_geometry(self) -> int:
        return 0


def _files(answers: Sequence[str] = ()) -> tuple[ProjectFiles, Document, Host]:
    doc, host = Document(), Host(answers)
    doc.set_model(two_mount_leg())
    return ProjectFiles(doc, host), doc, host


def test_save_as_open_and_recover(tmp_path: Path) -> None:
    files, doc, host = _files()
    host.save_path = tmp_path / "leg"
    assert files.save()  # untitled: Save As, which adds .rforge
    project = tmp_path / "leg.rforge"
    assert doc.store == FileStore(project) and not files.dirty and project.is_file()
    assert host.save_folder is False  # a single file (issue #9)
    doc.execute("add", lambda m: edits.add_link(m))
    side = FileStore(project).side_dir  # XDG state, not beside the file
    assert files.autosave() and (side / RECOVERY_FILE).is_file()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["leg.rforge"]
    assert files.close_quietly().startswith("unsaved edits kept")

    again, doc2, host2 = _files([RECOVER])
    assert again.open(project)
    assert host2.asked == ["Recover Unsaved Changes"]
    assert len(doc2.model.links) == 4 and again.model_dirty  # recovered, not saved
    doc2.undo_stack.undo()
    assert len(doc2.model.links) == 3 and not again.model_dirty
    assert again.close()


def test_leaving_unsaved_edits_asks(tmp_path: Path) -> None:
    files, doc, host = _files([CANCEL, DONT_SAVE])
    doc.execute("add", lambda m: edits.add_link(m))
    assert not files.new()  # cancelled
    assert files.new()  # don't save
    assert host.asked == ["Unsaved Changes", "Unsaved Changes"] and doc.model.links == []
    assert SAVE != DONT_SAVE


def test_save_as_offers_the_project_s_own_name_and_kind(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """PR #11 review: one Save As dialog for both kinds, starting from the open project's
    name (an untitled one: its model's name, in the documents folder); only a single file
    takes the .rforge suffix."""
    home = tmp_path / "home"
    (home / "Documents").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    files, doc, host = _files()
    host.save_path = tmp_path / "leg"
    assert files.save_as()
    assert host.suggested == home / "Documents" / f"{doc.model.name}.rforge"
    assert host.save_folder is False and doc.store == FileStore(tmp_path / "leg.rforge")

    host.save_path, host.save_as_folder = tmp_path / "leg-git.rforge", True
    assert files.save_as()
    assert host.suggested == tmp_path / "leg.rforge"  # beside it, under its own name
    assert doc.store == FolderStore(tmp_path / "leg-git")  # no suffix on a folder
    assert (tmp_path / "leg-git" / "project.json").is_file()

    host.save_path = None
    assert not files.save_as()  # cancelled
    assert host.suggested == tmp_path / "leg-git" and host.save_folder is True


def test_save_as_never_names_a_folder_with_the_suffix(tmp_path: Path) -> None:
    """PR #11 review: Save As to a folder drops ``.rforge``, even onto a 0.5.0 folder named
    ``name.rforge/``; saving that folder in place keeps its name."""
    old = tmp_path / "leg.rforge"
    files, doc, _host = _files()
    assert files.save_as(old, folder=True)  # renamed below into a 0.5.0-style folder
    assert doc.store == FolderStore(tmp_path / "leg")
    FolderStore(tmp_path / "leg").path.rename(old)
    assert files.close()
    again, doc2, host2 = _files()
    assert again.open(old) and doc2.store == FolderStore(old)
    doc2.execute("add", lambda m: edits.add_link(m))
    assert again.save() and doc2.store == FolderStore(old)  # in place: keeps its name
    host2.save_path, host2.save_as_folder = old, True
    assert again.save_as()
    assert doc2.store == FolderStore(tmp_path / "leg") and old.is_dir()
    assert again.close()


def test_open_takes_a_folder_s_project_json_for_the_folder(tmp_path: Path) -> None:
    files, _doc, host = _files()
    host.save_path, host.save_as_folder = tmp_path / "leg", True
    assert files.save()
    other, doc2, host2 = _files()
    host2.open_path = tmp_path / "leg" / "project.json"
    assert other.open_dialog()
    assert doc2.store == FolderStore(tmp_path / "leg") and host2.open_start is not None
    assert files.close() and other.close()


def test_closing_a_read_only_project_offers_save_as(tmp_path: Path) -> None:
    """PR #11 review: a read-only project's edits cannot be saved to it, so closing offers
    Save As (a new project), never Save."""
    files, doc, host = _files()
    host.save_path = tmp_path / "leg"
    assert files.save()
    doc.read_only = True
    doc.execute("add", lambda m: edits.add_link(m))
    host.answers = [SAVE_AS]
    host.save_path = tmp_path / "copy"
    assert files.close()
    assert doc.store == FileStore(tmp_path / "copy.rforge") and not files.dirty
    assert len(FileStore(tmp_path / "copy.rforge").open().loaded.model.links) == 4
    assert len(FileStore(tmp_path / "leg.rforge").open().loaded.model.links) == 3


def _wait(pool: WorkerPool, done: dict[int, Any], ids: Sequence[int], seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while not all(i in done for i in ids) and time.monotonic() < deadline:
        pool.poll()
        time.sleep(0.02)


def test_worker_pool_reports_through_poll() -> None:
    pool = WorkerPool(max_workers=1)
    done: dict[int, Any] = {}
    progress: list[float] = []
    idle: list[None] = []
    pool.on_finished.connect(lambda job, result: done.__setitem__(job, result))
    pool.on_failed.connect(lambda job, message: done.__setitem__(job, message))
    pool.on_cancelled.connect(lambda job: done.__setitem__(job, "cancelled"))
    pool.on_progress.connect(lambda _job, _phase, fraction: progress.append(fraction))
    pool.on_idle.connect(lambda: idle.append(None))
    try:
        echo = pool.submit(echo_job, {"a": 1})
        slow = pool.submit(sleep_job, 0.2, 2)
        fail = pool.submit(fail_job, "nope")
        assert pool.busy and not done  # nothing arrives without poll
        _wait(pool, done, (echo, slow, fail), 60)
        assert done[echo] == {"a": 1} and done[slow] == "slept 0.2"
        assert done[fail] == "ValueError: nope" and progress == [0.5, 1.0]
        assert not pool.busy and idle
        running = pool.submit(sleep_job, 30.0, 300)
        assert pool.cancel(running) or running in done
        _wait(pool, done, (running,), 30)
        assert done[running] == "cancelled"
    finally:
        pool.shutdown()
    with pytest.raises(RuntimeError):
        pool.submit(echo_job, 1)


def test_settings_in_a_json_store(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    store = JsonSettingsStore(path)
    assert load_settings(store) == Settings()
    changed = Settings(
        view=ViewOptions(show_edges=False, selection_colour=(1.0, 0.5, 0.0)),
        recent_count=3,
        look="fusion",
        font="custom",
        font_family="Noto Serif",
        font_size=10.5,
        splash=False,
        splash_seconds=2.5,
        copy_matching_mass=False,
    )
    save_settings(changed, store)
    back = load_settings(JsonSettingsStore(path))
    assert back.copy_matching_mass is False
    assert back.view.show_edges is False and (back.recent_count, back.look) == (3, "fusion")
    assert (back.font, back.font_family, back.font_size) == ("custom", "Noto Serif", 10.5)
    assert back.splash is False and back.splash_seconds == 2.5
    assert Settings().splash_seconds == 5.0
    assert colour_name(back.view.selection_colour) == colour_name((1.0, 0.5, 0.0)) == "#ff8000"
    assert colour_name((0.1, 0.85, 1.0)) == "#1ad9ff"  # as QColor.fromRgbF(...).name()
    store = JsonSettingsStore(path)
    for name in ("a", "b", "a", "c", "d"):
        add_recent(tmp_path / name, 3, store)
    assert [p.name for p in recent_projects(store)] == ["d", "c", "a"]
    path.write_text('{"look": "aqua"}')
    assert load_settings(JsonSettingsStore(path)).look == "gnome"  # unknown look: default
    path.write_text('{"font": "comic", "font_family": "", "font_size": 99}')
    odd = load_settings(JsonSettingsStore(path))  # unknown or out of range: defaults
    assert (odd.font, odd.font_family, odd.font_size) == ("desktop", "Sans Serif", 9.0)
    path.write_text("not json")
    assert load_settings(JsonSettingsStore(path)) == Settings()  # unreadable: defaults


def test_workers_start_python_even_from_a_launcher(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """M4 task 2: in a Briefcase package ``sys.executable`` is the app's launcher, which
    must not be spawned as a worker; the embedded interpreter under the prefix is used."""
    import os
    import sys

    from rigidforge.app.workers import worker_python

    assert worker_python() == sys.executable  # a normal interpreter: unchanged
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    python = bin_dir / f"python{sys.version_info[0]}.{sys.version_info[1]}"
    python.write_text("")
    os.chmod(python, 0o755)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "rigidforge"))
    monkeypatch.setattr(sys, "base_prefix", str(tmp_path))
    assert worker_python() == str(python)
