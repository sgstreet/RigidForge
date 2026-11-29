"""File menu behaviour: new, open, save, save as, autosave recovery and closing (M2 task 13;
headless since task 27).

``ProjectFiles`` drives the headless pieces (``core.project`` for ``project.json`` and
assets, ``core.recovery`` for the lock file, recovery file and stale sources) and asks the
user, and tells the rest of the front end what happened, through a ``FilesHost`` (the Qt
GUI's ``MainWindow``; tests replace its ``ask``). It runs no timer: the front end calls
``autosave`` every ``AUTOSAVE_MS`` (the Qt GUI's ``ui/project_files.py`` does, from a
``QTimer``).

Rules (design doc section 7, "Save mechanics"):

- **Open** a ``*.rforge/`` directory. If another live RigidForge holds its lock, offer
  read-only or open anyway. If a recovery file is left from a session that did not save,
  offer to recover it (as one undoable step, so the project shows unsaved changes) or to
  discard it. Then load the geometry from ``assets/`` in worker processes, report missing
  or altered assets, and say which source files changed in CAD since import (a hint; no
  re-import yet).
- **Save** writes into the open directory, after asking if ``project.json`` changed on disk
  since it was read. Untitled, never-saved (a directory from the command line with no
  ``project.json`` yet) or read-only projects go to **Save As**, which takes a new
  (or empty) directory, adds ``.rforge`` to its name if missing, copies the assets and
  moves the lock.
- **Autosave** writes the recovery file every ``AUTOSAVE_MS`` while there are unsaved
  edits (only for a project with a directory, opened read-write). Saving, discarding the
  edits, or undoing back to the saved state removes it.
- **An untitled project** (M4 task 5) has no directory, so it autosaves to
  ``untitled_folder`` instead, one file per running RigidForge (named by its process id),
  with the original paths of the files it imported. A file whose process no longer runs is
  offered at the next start (``offer_untitled_recovery``), before any project is opened.
- Leaving a project (New, Open, close) asks to save unsaved edits first, then saves
  ``workspace.json``, removes the recovery file and releases the lock.
- **The joint slider pose** is view state kept in ``workspace.json``, not an undo step,
  but it is what the project reopens in, so moving it counts as an unsaved change: Save
  keeps it, Don't Save puts back the pose last saved (or opened). The camera and panel
  layout are saved on close without asking.
"""

import hashlib
import shutil
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol
from uuid import UUID

from rigidforge.app.action_log import action
from rigidforge.app.document import Document
from rigidforge.app.events import Event
from rigidforge.core.project import (
    PROJECT_FILE,
    PROJECT_SUFFIX,
    LoadedProject,
    ProjectError,
    check_assets,
    dumps_model,
    load_project,
)
from rigidforge.core.recovery import (
    StaleSource,
    acquire_lock,
    held_by_other,
    left_untitled_recoveries,
    project_file_hash,
    read_recovery,
    read_recovery_file,
    release_lock,
    remove_recovery,
    stale_sources,
    untitled_recovery_path,
    write_recovery,
    write_recovery_file,
)

AUTOSAVE_MS = 30_000

SAVE = "Save"
DONT_SAVE = "Don't Save"
CANCEL = "Cancel"
OK = "OK"
READ_ONLY = "Open Read-Only"
OPEN_ANYWAY = "Open Anyway"
RECOVER = "Recover"
OPEN_COPY = "Open Copy"
NEW_COPY = "New Copy"
DISCARD = "Discard"
OVERWRITE = "Overwrite"


class FilesHost(Protocol):
    """What ``ProjectFiles`` needs from the front end."""

    def ask(self, title: str, text: str, choices: Sequence[str]) -> str:
        """Show ``text`` and return the choice made (one of ``choices``)."""
        ...

    def log(self, message: str) -> None: ...
    def update_title(self) -> None: ...
    def cancel_imports(self) -> None: ...
    def choose_directory(self, title: str) -> Path | None: ...
    def choose_save_path(self, title: str) -> Path | None: ...
    def save_workspace(self) -> bool: ...
    def load_workspace(self) -> None: ...
    def reset_workspace(self) -> None: ...
    def note_recent(self, path: Path) -> None: ...
    def load_project_geometry(self) -> int: ...


class ProjectFiles:
    def __init__(
        self, document: Document, host: FilesHost, untitled_folder: Path | None = None
    ) -> None:
        self.window = host
        self.untitled_folder = untitled_folder
        """Where an untitled project's unsaved edits are autosaved (``None``: nowhere)."""
        """The front end (named for the Qt GUI's main window)."""
        self.document = document
        self._autosaved: str | None = None
        """Hash of the model last written to the recovery file (``None``: none written)."""
        self.saved_pose: dict[UUID, float] = dict(self.document.joint_positions)
        """The joint slider pose as last opened or saved."""
        self.document.on_pose_changed.connect(host.update_title)
        self.on_sources_changed = Event[list[StaleSource]]()
        """After an open: source files whose hash differs from the project's copy (M3 task 6).
        The front end compares them by content and offers a re-import of the real changes."""

    # -- state ---------------------------------------------------------------------------

    @property
    def model_dirty(self) -> bool:
        """Unsaved model edits (what the recovery file holds)."""
        return not self.document.undo_stack.is_clean()

    @property
    def pose_dirty(self) -> bool:
        return self.document.joint_positions != self.saved_pose

    @property
    def dirty(self) -> bool:
        """Anything Save would keep that is not saved: model edits or a moved pose."""
        return self.model_dirty or self.pose_dirty

    def mark_pose_saved(self) -> None:
        self.saved_pose = dict(self.document.joint_positions)
        self.window.update_title()

    def _name(self) -> str:
        directory = self.document.project_dir
        return directory.name if directory is not None else "the untitled project"

    # -- leaving the current project -----------------------------------------------------

    def maybe_save(self) -> bool:
        """Ask to save unsaved edits. Returns False if the user cancelled."""
        if not self.dirty:
            return True
        choice = self.window.ask(
            "Unsaved Changes",
            f"Save the changes to {self._name()} before closing it?",
            [SAVE, DONT_SAVE, CANCEL],
        )
        action(f"unsaved changes: {choice}")
        if choice == SAVE:
            return self.save()
        if choice == DONT_SAVE:
            self.document.set_joint_positions(self.saved_pose)  # workspace.json keeps the old one
            return True
        return False

    def _leave(self) -> None:
        """Let go of the open project (after ``maybe_save``)."""
        self.window.cancel_imports()
        directory = self.document.project_dir
        if directory is not None and not self.document.read_only:
            self.window.save_workspace()
            remove_recovery(directory)
            release_lock(directory)
        self._remove_untitled_recovery()
        self._autosaved = None

    def _untitled_path(self) -> Path | None:
        folder = self.untitled_folder
        return untitled_recovery_path(folder) if folder is not None else None

    def _remove_untitled_recovery(self) -> None:
        path = self._untitled_path()
        if path is not None:
            path.unlink(missing_ok=True)

    def close_quietly(self) -> str:
        """Let go of the project without asking (Ctrl+C or SIGTERM, M2 task 24): unsaved
        edits go to the recovery file (offered when the project is next opened), the
        workspace is saved and the lock released. Returns a line for the terminal."""
        self.window.cancel_imports()
        doc = self.document
        directory = doc.project_dir
        if directory is None:
            kept = self.autosave() or self._autosaved is not None
            self._autosaved = None
            if kept:
                where = self._untitled_path()
                return f"unsaved edits to the untitled project kept for recovery in {where}"
            return "unsaved edits to the untitled project were lost" if self.model_dirty else ""
        if doc.read_only or not directory.is_dir():
            self._autosaved = None
            return ""
        self.window.save_workspace()
        kept = self.autosave() or self._autosaved is not None
        release_lock(directory)
        self._autosaved = None
        return f"unsaved edits kept for recovery in {directory}" if kept else ""

    def close(self) -> bool:
        """For the window's close: returns False if the user cancelled."""
        if not self.maybe_save():
            return False
        self._leave()
        return True

    # -- new and open --------------------------------------------------------------------

    def new(self) -> bool:
        if not self.maybe_save():
            return False
        self._leave()
        self.document.reset(None)
        self.window.reset_workspace()
        self.mark_pose_saved()
        self.window.log("New project")
        self.window.update_title()
        return True

    def open_dialog(self) -> bool:
        path = self.window.choose_directory("Open Project")
        return self.open(path) if path is not None else False

    def open_sample(self, sample: Path, folder: Path) -> Path | None:
        """Copy the sample project ``sample`` into ``folder`` and open the copy (M4 task 6;
        the installed sample may be read-only). If a copy is already there, ask whether to
        open it or make a new one beside it; a copy is never overwritten. Returns the
        project opened, or ``None``."""
        if not (sample / PROJECT_FILE).is_file():
            self.window.ask("Sample Project", f"The sample project is missing ({sample}).", [OK])
            return None
        target = folder / sample.name
        if target.exists():
            choice = self.window.ask(
                "Sample Project",
                f"{target} already holds a copy of the sample.\n\n"
                "Open that copy (with any changes you made), or make a new copy?",
                [OPEN_COPY, NEW_COPY, CANCEL],
            )
            action(f"sample project: {choice}")
            if choice == CANCEL:
                return None
            if choice == NEW_COPY:
                n = 2
                while (folder / f"{sample.stem}-{n}{sample.suffix}").exists():
                    n += 1
                target = folder / f"{sample.stem}-{n}{sample.suffix}"
        if not target.exists():
            folder.mkdir(parents=True, exist_ok=True)
            shutil.copytree(sample, target, ignore=shutil.ignore_patterns("cache", "*.lock"))
            self.window.log(f"Copied the sample project to {target}")
        return target if self.open(target) else None

    def open(self, path: Path, create: bool = False) -> bool:
        """Open the project directory ``path``. ``create`` (the command line) accepts a
        directory without ``project.json`` as a new project there."""
        path = path.resolve()
        action(f"open project: {path}")
        has_file = (path / PROJECT_FILE).is_file()
        if not has_file and not (create and (path.is_dir() or not path.exists())):
            self.window.ask(
                "Open Project", f"{path} is not a RigidForge project (no {PROJECT_FILE}).", [OK]
            )
            return False
        if not self.maybe_save():
            return False

        read_only = False
        force = False
        other = held_by_other(path) if path.is_dir() else None
        if other is not None:
            choice = self.window.ask(
                "Project In Use",
                f"{path.name} is open in another RigidForge: {other.describe()}.\n\n"
                "Open it read-only, or open it anyway? If both copies save, the last save "
                "wins.",
                [READ_ONLY, OPEN_ANYWAY, CANCEL],
            )
            action(f"project in use: {choice}")
            if choice not in (READ_ONLY, OPEN_ANYWAY):
                return False
            read_only = choice == READ_ONLY
            force = choice == OPEN_ANYWAY

        loaded = None
        if has_file:
            try:
                loaded = load_project(path)
            except ProjectError as exc:
                self.window.ask("Open Project", f"Could not open {path.name}:\n\n{exc}", [OK])
                return False
            read_only = read_only or loaded.read_only

        recovered = None
        discard = False
        if not read_only:
            try:
                recovery = read_recovery(path)
            except ProjectError as exc:
                recovery = None
                self.window.log(f"Recovery file not usable, left in place: {exc}")
            if recovery is not None:
                changed = (
                    "\n\nproject.json has been saved since, so recovering replaces that save."
                    if recovery.base_changed(path)
                    else ""
                )
                choice = self.window.ask(
                    "Recover Unsaved Changes",
                    f"{path.name} has unsaved changes from {recovery.written}, kept when "
                    f"RigidForge last closed without saving.{changed}\n\nRecover them? They "
                    "open as unsaved changes; undo goes back to the saved project.",
                    [RECOVER, DISCARD, CANCEL],
                )
                action(f"recovery: {choice}")
                if choice == RECOVER:
                    recovered = recovery.model
                elif choice == DISCARD:
                    discard = True
                else:
                    return False

        self._leave()
        path.mkdir(parents=True, exist_ok=True)
        if not read_only:
            holder = acquire_lock(path, force=force)
            if holder is not None:  # someone took it between the check and now
                read_only = True
                self.window.log(f"{path.name} was just opened by {holder.describe()}")
            if discard:
                remove_recovery(path)
        self.document.reset(
            path,
            loaded.model if loaded is not None else None,
            loaded.disk_hash if loaded is not None else None,
            read_only,
        )
        if recovered is not None:
            self.document.replace_model("Recover unsaved changes", recovered)
        self.window.load_workspace()
        self.mark_pose_saved()
        self._report_opened(path, loaded, read_only)
        if has_file:
            self.window.note_recent(path)
        self.window.load_project_geometry()
        return True

    def _report_opened(self, path: Path, loaded: LoadedProject | None, read_only: bool) -> None:
        log = self.window.log
        log(f"Opened {path}" + (" (read-only)" if read_only else ""))
        for warning in loaded.warnings if loaded is not None else []:
            log(warning)
        migrated = loaded.migrated_from if loaded is not None else None
        if migrated is not None:
            log(f"{PROJECT_FILE} is schema version {migrated}; saving writes the current one")
        model = self.document.model
        for problem in check_assets(model, path):
            what = {"missing": "is missing", "hash_mismatch": "has changed"}.get(
                problem.problem, "has an unsafe path"
            )
            log(f"Asset {problem.asset} (part {problem.part_name}) {what}")
        stale = stale_sources(model)
        for source in stale:
            if source.status == "missing":
                log(f"Source file not found (the project keeps its copy): {source.original_path}")
        changed = [s for s in stale if s.status == "changed"]
        if changed:
            lines = "\n".join(f"  {s.original_path} ({s.parts} parts)" for s in changed)
            log(f"Source files changed since import (checking what changed):\n{lines}")
            self.on_sources_changed.emit(changed)

    # -- save ----------------------------------------------------------------------------

    def has_project_file(self) -> bool:
        """Whether the open directory holds a saved project (False for an untitled project,
        or a directory given on the command line that was never saved)."""
        directory = self.document.project_dir
        return directory is not None and (directory / PROJECT_FILE).is_file()

    def save(self) -> bool:
        """Save in place, or ask where (Save As) for a project never saved, or read-only."""
        doc = self.document
        if doc.project_dir is None or doc.read_only or not self.has_project_file():
            return self.save_as()
        return self._save_into(doc.project_dir)

    def save_as(self, path: Path | None = None) -> bool:
        if path is None:
            path = self.window.choose_save_path("Save Project As")
            if path is None:
                return False
        path = path.resolve()
        if path.suffix != PROJECT_SUFFIX:
            path = path.with_name(path.name + PROJECT_SUFFIX)
        doc = self.document
        old = doc.project_dir
        same = old is not None and old.resolve() == path
        if path.exists() and not same:
            problem = None
            if not path.is_dir():
                problem = f"{path} is a file, not a directory."
            elif held_by_other(path) is not None:
                problem = f"{path.name} is open in another RigidForge."
            elif (path / PROJECT_FILE).is_file():
                choice = self.window.ask(
                    "Save Project As",
                    f"{path.name} already holds a project. Replace it?",
                    [OVERWRITE, CANCEL],
                )
                if choice != OVERWRITE:
                    return False
            elif any(path.iterdir()):
                problem = f"{path} is not empty. Choose a new or empty directory."
            if problem is not None:
                self.window.ask("Save Project As", problem, [OK])
                return False
        was_read_only = doc.read_only
        if not self._save_into(path, check_outside=same):
            return False
        if not same:
            if old is not None and not was_read_only:
                remove_recovery(old)
                release_lock(old)
            if old is None:  # an untitled project saved for the first time
                self._remove_untitled_recovery()
            holder = acquire_lock(path, force=True)
            if holder is not None:
                self.window.log(f"Could not take the lock of {path.name}")
        self.window.update_title()
        return True

    def _save_into(self, path: Path, check_outside: bool = True) -> bool:
        doc = self.document
        if check_outside:
            on_disk = project_file_hash(path)
            if on_disk is not None and on_disk != doc.disk_hash:
                choice = self.window.ask(
                    "Project Changed on Disk",
                    f"{PROJECT_FILE} in {path.name} was changed outside RigidForge since it "
                    "was opened. Overwrite it with this version?",
                    [OVERWRITE, CANCEL],
                )
                if choice != OVERWRITE:
                    return False
        try:
            problems = doc.save_to(path)
        except (OSError, ProjectError) as exc:
            self.window.ask("Save Project", f"Could not save {path.name}:\n\n{exc}", [OK])
            return False
        remove_recovery(path)
        self._autosaved = None
        self.window.save_workspace()  # the pose (and layout) go with the save
        self.mark_pose_saved()
        for problem in problems:
            self.window.log(f"Asset not copied: {problem}")
        self.window.log(f"Saved {path}")
        self.window.note_recent(path)
        return True

    # -- autosave ------------------------------------------------------------------------

    def autosave(self) -> bool:
        """Write the recovery file if there are unsaved edits it does not hold yet. Returns
        whether it wrote."""
        doc = self.document
        directory = doc.project_dir
        if directory is None:
            return self._autosave_untitled()
        if doc.read_only or not directory.is_dir():
            return False
        if not self.model_dirty:  # a moved pose alone is not worth recovering
            if self._autosaved is not None:
                remove_recovery(directory)
                self._autosaved = None
            return False
        digest = hashlib.sha256(dumps_model(doc.model)).hexdigest()
        if digest == self._autosaved:
            return False
        try:
            write_recovery(directory, doc.model, doc.disk_hash)
        except OSError as exc:
            self.window.log(f"Autosave failed: {exc}")
            return False
        self._autosaved = digest
        return True

    def _autosave_untitled(self) -> bool:
        path = self._untitled_path()
        if path is None:
            return False
        doc = self.document
        if not self.model_dirty:
            if self._autosaved is not None:
                path.unlink(missing_ok=True)
                self._autosaved = None
            return False
        digest = hashlib.sha256(dumps_model(doc.model)).hexdigest()
        if digest == self._autosaved:
            return False
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            write_recovery_file(path, doc.model, None, doc.pending_assets)
        except OSError as exc:
            self.window.log(f"Autosave failed: {exc}")
            return False
        self._autosaved = digest
        return True

    def offer_untitled_recovery(self) -> bool:
        """At start, before a project opens: offer an untitled project that a session left
        unsaved (newest first). Recover opens it as unsaved changes of a new untitled
        project; Discard deletes it; Cancel keeps it for the next start. Returns whether one
        was recovered."""
        folder = self.untitled_folder
        if folder is None or self.document.project_dir is not None or self.dirty:
            return False
        for path in left_untitled_recoveries(folder):
            try:
                recovery = read_recovery_file(path)
            except ProjectError as exc:
                self.window.log(f"Recovery file not usable, left in place: {exc}")
                continue
            if recovery is None:
                continue
            parts = len(recovery.model.parts)
            choice = self.window.ask(
                "Recover Unsaved Project",
                f"An untitled project ({parts} parts) has unsaved changes from "
                f"{recovery.written}, kept when RigidForge last closed without saving.\n\n"
                "Recover it? It opens as an untitled project with unsaved changes.",
                [RECOVER, DISCARD, CANCEL],
            )
            action(f"untitled recovery: {choice}")
            if choice == DISCARD:
                path.unlink(missing_ok=True)
                continue
            if choice != RECOVER:
                return False
            doc = self.document
            doc.reset(None)
            doc.replace_model("Recover unsaved changes", recovery.model)
            doc.pending_assets.update(recovery.pending_assets)
            missing = [str(src) for src in recovery.pending_assets.values() if not src.is_file()]
            path.unlink(missing_ok=True)
            self.autosave()  # under this process's name from now on
            self.window.log(f"Recovered an untitled project from {recovery.written}")
            if missing:
                self.window.log("Imported files no longer there: " + ", ".join(missing))
            self.window.update_title()
            self.window.load_project_geometry()
            return True
        return False
