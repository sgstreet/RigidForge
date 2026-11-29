"""Recovery of an untitled project's unsaved edits (M4 task 5), headless."""

import json
import subprocess
import sys
from pathlib import Path

from test_app_files_workers_settings import Host

from rigidforge.app.document import Document
from rigidforge.app.files import CANCEL, DISCARD, DONT_SAVE, RECOVER, ProjectFiles
from rigidforge.core import edits
from rigidforge.core.recovery import left_untitled_recoveries, untitled_recovery_path
from rigidforge.testing.models import two_mount_leg


def _dead_pid() -> int:
    """The id of a process that has just ended."""
    done = subprocess.Popen([sys.executable, "-c", "pass"])
    done.wait()
    return done.pid


def _edited(folder: Path, tmp_path: Path) -> tuple[ProjectFiles, Document, Host]:
    """An untitled project with one unsaved edit and one imported file not yet copied."""
    doc, host = Document(), Host()
    files = ProjectFiles(doc, host, folder)
    doc.set_model(two_mount_leg())
    doc.execute("add", lambda m: edits.add_link(m))
    source = tmp_path / "bracket.step"
    source.write_text("ISO-10303-21;")
    doc.pending_assets["bracket-0123456789ab.step"] = source
    return files, doc, host


def _crash(folder: Path) -> Path:
    """Make this process's untitled recovery file look left by a process that died."""
    left = untitled_recovery_path(folder, _dead_pid())
    untitled_recovery_path(folder).rename(left)
    return left


def test_autosave_keeps_an_untitled_project_and_the_next_start_recovers_it(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "recovery"
    files, doc, _host = _edited(folder, tmp_path)
    assert files.autosave()
    mine = untitled_recovery_path(folder)
    data = json.loads(mine.read_text())
    assert data["pending_assets"] == {"bracket-0123456789ab.step": str(tmp_path / "bracket.step")}
    assert left_untitled_recoveries(folder) == []  # this process is still running
    assert not files.autosave()  # nothing new since
    left = _crash(folder)

    again, host2 = Document(), Host([RECOVER])
    files2 = ProjectFiles(again, host2, folder)
    assert files2.offer_untitled_recovery()
    assert host2.asked == ["Recover Unsaved Project"]
    assert again.project_dir is None and again.model == doc.model and files2.model_dirty
    assert again.pending_assets == doc.pending_assets
    assert not left.exists() and untitled_recovery_path(folder).is_file()  # now this one's
    again.undo_stack.undo()  # back to an empty untitled project
    assert again.model.links == []


def test_discard_and_cancel(tmp_path: Path) -> None:
    folder = tmp_path / "recovery"
    files, _doc, _host = _edited(folder, tmp_path)
    assert files.autosave()
    left = _crash(folder)
    later = ProjectFiles(Document(), Host([CANCEL]), folder)
    assert not later.offer_untitled_recovery() and left.is_file()  # kept for next time
    discard = ProjectFiles(Document(), Host([DISCARD]), folder)
    assert not discard.offer_untitled_recovery() and not left.exists()
    assert not ProjectFiles(Document(), Host(), None).offer_untitled_recovery()  # no folder


def test_quitting_keeps_closing_and_saving_remove(tmp_path: Path) -> None:
    folder = tmp_path / "recovery"
    files, _doc, _host = _edited(folder, tmp_path)
    note = files.close_quietly()
    assert note.startswith("unsaved edits to the untitled project kept for recovery")
    assert untitled_recovery_path(folder).is_file()

    files, _doc, _host = _edited(folder, tmp_path)
    assert files.autosave()
    files.window = Host([DONT_SAVE])
    assert files.close() and not untitled_recovery_path(folder).exists()  # Don't Save

    files, doc, host = _edited(folder, tmp_path)
    assert files.autosave()
    host.save_path = tmp_path / "saved"
    assert files.save() and not untitled_recovery_path(folder).exists()  # now in a project
    assert doc.project_dir == tmp_path / "saved.rforge"


def test_without_a_folder_quitting_says_the_edits_are_lost(tmp_path: Path) -> None:
    doc, host = Document(), Host()
    files = ProjectFiles(doc, host)
    doc.execute("add", lambda m: edits.add_link(m))
    assert not files.autosave()
    assert files.close_quietly() == "unsaved edits to the untitled project were lost"
