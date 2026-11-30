"""File menu behaviour: new, open, save, save as, autosave recovery and closing (M2 task 13;
headless since task 27).

``ProjectFiles`` drives the headless pieces (``core.store`` for the project, a single file or
a folder; ``core.recovery`` for the lock file, recovery file and stale sources) and asks the
user, and tells the rest of the front end what happened, through a ``FilesHost`` (the Qt
GUI's ``MainWindow``; tests replace its ``ask``). It runs no timer: the front end calls
``autosave`` every ``AUTOSAVE_MS`` (the Qt GUI's ``ui/project_files.py`` does, from a
``QTimer``).

Rules (design doc section 7, "Save mechanics"):

- **Open** a ``*.rforge`` file or a project folder (issue #9): one dialog for both, which
  takes a folder's ``project.json`` for the folder. If another live
  RigidForge holds its lock, offer read-only or open anyway. If a recovery file is left from
  a session that did not save, offer to recover it (as one undoable step, so the project
  shows unsaved changes) or to discard it. Then load the geometry from its assets in worker
  processes, report missing or altered assets, and say which source files changed in CAD
  since import (``on_sources_changed``).
- **Save** writes to the open project, after asking if it changed on disk since it was
  read. Untitled, never-saved (a path from the command line with nothing there yet) or
  read-only projects go to **Save As**, which writes a single file or a folder (the dialog
  offers both, starting from the open project's kind and name), adds ``.rforge`` to a
  file's name if missing (never to a new folder's), and moves the lock. Closing a read-only
  project with edits offers Save As, not Save.
- **The lock, recovery file and workspace** go in the store's ``side_dir``: inside a folder
  project, or a per-project XDG state folder for a single file.
- **Autosave** writes the recovery file every ``AUTOSAVE_MS`` while there are unsaved
  edits (only for a project opened read-write). Saving, discarding the edits, or undoing
  back to the saved state removes it.
- **An untitled project** (M4 task 5) has no place of its own, so it autosaves to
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
from rigidforge.app.places import documents_folder
from rigidforge.core.project import (
    PROJECT_FILE,
    PROJECT_SUFFIX,
    LoadedProject,
    ProjectError,
    check_asset_files,
    dumps_model,
)
from rigidforge.core.recovery import (
    StaleSource,
    acquire_lock,
    held_by_other,
    left_untitled_recoveries,
    read_recovery,
    read_recovery_file,
    release_lock,
    remove_recovery,
    stale_sources,
    untitled_recovery_path,
    write_recovery,
    write_recovery_file,
)
from rigidforge.core.store import (
    FileStore,
    FolderStore,
    ProjectStore,
    is_project,
    open_store,
    project_path,
)

AUTOSAVE_MS = 30_000

SAVE = "Save"
SAVE_AS = "Save As..."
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
    def choose_project_file(self, title: str, start: Path) -> Path | None:
        """A project to open, from a dialog starting in the folder ``start``."""
        ...

    def choose_save_path(
        self, title: str, suggested: Path, folder: bool
    ) -> tuple[Path, bool] | None:
        """Where to save, and whether as a folder: a dialog offering both kinds, starting at
        ``suggested`` with the kind ``folder`` chosen."""
        ...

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
        path = self.document.project_path
        return path.name if path is not None else "the untitled project"

    # -- leaving the current project -----------------------------------------------------

    def maybe_save(self) -> bool:
        """Ask to save unsaved edits. Returns False if the user cancelled."""
        if not self.dirty:
            return True
        if self.document.read_only:  # it cannot be saved in place: offer a new project
            text = (
                f"{self._name()} is open read-only, so your changes cannot be saved to it.\n\n"
                "Save them as a new project before closing it?"
            )
            choices = [SAVE_AS, DONT_SAVE, CANCEL]
        else:
            text = f"Save the changes to {self._name()} before closing it?"
            choices = [SAVE, DONT_SAVE, CANCEL]
        choice = self.window.ask("Unsaved Changes", text, choices)
        action(f"unsaved changes: {choice}")
        if choice == SAVE_AS:
            return self.save_as()
        if choice == SAVE:
            return self.save()
        if choice == DONT_SAVE:
            self.document.set_joint_positions(self.saved_pose)  # workspace.json keeps the old one
            return True
        return False

    def _leave(self) -> None:
        """Let go of the open project (after ``maybe_save``)."""
        self.window.cancel_imports()
        store = self.document.store
        if store is not None and not self.document.read_only:
            self.window.save_workspace()
            remove_recovery(store.side_dir)
            release_lock(store.side_dir)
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
        store = doc.store
        if store is None:
            kept = self.autosave() or self._autosaved is not None
            self._autosaved = None
            if kept:
                where = self._untitled_path()
                return f"unsaved edits to the untitled project kept for recovery in {where}"
            return "unsaved edits to the untitled project were lost" if self.model_dirty else ""
        if doc.read_only or not store.side_dir.is_dir():
            self._autosaved = None
            return ""
        self.window.save_workspace()
        kept = self.autosave() or self._autosaved is not None
        release_lock(store.side_dir)
        self._autosaved = None
        return f"unsaved edits kept for recovery in {store.side_dir}" if kept else ""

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

    def dialog_folder(self) -> Path:
        """Where the file dialogs start: beside the open project, inside a folder given on
        the command line that holds no project yet, else the documents folder."""
        path = self.document.project_path
        if path is None:
            return documents_folder()
        if not self.has_project_file() and path.is_dir():
            return path
        return path.parent

    def open_dialog(self) -> bool:
        """File > Open Project: a single file or a folder, told apart by what is on disk. A
        file dialog cannot choose a file or a folder, so a folder is opened by choosing its
        ``project.json``."""
        path = self.window.choose_project_file("Open Project", self.dialog_folder())
        if path is None:
            return False
        if path.name == PROJECT_FILE and is_project(path.parent):
            path = path.parent
        return self.open(path)

    def open_sample(self, sample: Path, folder: Path) -> Path | None:
        """Copy the sample project ``sample`` (a file or a folder) into ``folder`` and open
        the copy (M4 task 6; the installed sample may be read-only). If a copy is already
        there, ask whether to open it or make a new one beside it; a copy is never
        overwritten. Returns the project opened, or ``None``."""
        if not is_project(sample):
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
            if sample.is_dir():
                ignore = shutil.ignore_patterns("cache", "*.lock")
                shutil.copytree(sample, target, ignore=ignore)
            else:
                shutil.copyfile(sample, target)  # the new file's mode follows the umask
            self.window.log(f"Copied the sample project to {target}")
        return target if self.open(target) else None

    def open(self, path: Path, create: bool = False) -> bool:
        """Open the project file or folder ``path``. ``create`` (the command line) accepts a
        path with nothing there yet, or a folder without ``project.json``, as a new project
        there."""
        path = path.resolve()
        action(f"open project: {path}")
        store = open_store(path)
        exists = store.exists()
        if not exists and not (create and (path.is_dir() or not path.exists())):
            self.window.ask("Open Project", f"{path} is not a RigidForge project.", [OK])
            return False
        if not self.maybe_save():
            return False

        read_only = False
        force = False
        other = held_by_other(store.side_dir) if store.side_dir.is_dir() else None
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
        asset_files: dict[str, Path] = {}
        if exists:
            try:
                opened = store.open()
            except (OSError, ProjectError) as exc:
                self.window.ask("Open Project", f"Could not open {path.name}:\n\n{exc}", [OK])
                return False
            loaded, asset_files = opened.loaded, opened.asset_files
            read_only = read_only or loaded.read_only

        recovered = None
        discard = False
        if not read_only:
            try:
                recovery = read_recovery(store.side_dir)
            except ProjectError as exc:
                recovery = None
                self.window.log(f"Recovery file not usable, left in place: {exc}")
            if recovery is not None:
                changed = (
                    "\n\nThe project has been saved since, so recovering replaces that save."
                    if recovery.base_changed(store.disk_hash())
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
        if store.folder:
            path.mkdir(parents=True, exist_ok=True)
        if not read_only:
            store.prepare()
            holder = acquire_lock(store.side_dir, force=force)
            if holder is not None:  # someone took it between the check and now
                read_only = True
                self.window.log(f"{path.name} was just opened by {holder.describe()}")
            if discard:
                remove_recovery(store.side_dir)
        self.document.reset(
            store,
            loaded.model if loaded is not None else None,
            loaded.disk_hash if loaded is not None else None,
            read_only,
            asset_files,
        )
        if recovered is not None:
            self.document.replace_model("Recover unsaved changes", recovered)
        self.window.load_workspace()
        self.mark_pose_saved()
        self._report_opened(path, loaded, read_only)
        if exists:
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
            log(f"The project is schema version {migrated}; saving writes the current one")
        model = self.document.model
        for problem in check_asset_files(model, self.document.asset_files):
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
        """Whether the open project is saved (False for an untitled project, or a path given
        on the command line that was never saved)."""
        store = self.document.store
        return store is not None and store.exists()

    def save(self) -> bool:
        """Save in place, or ask where (Save As) for a project never saved, or read-only."""
        doc = self.document
        if doc.store is None or doc.read_only or not self.has_project_file():
            return self.save_as()
        return self._save_into(doc.store)

    def save_as(self, path: Path | None = None, folder: bool | None = None) -> bool:
        """Save As: a single file, or with ``folder`` a folder (for version control). Without
        ``path`` the user chooses both, starting from the open project's name and kind."""
        doc = self.document
        if path is None:
            kind = folder if folder is not None else doc.store is not None and doc.store.folder
            name = doc.store.name if doc.store is not None else doc.model.name
            suggested = self.dialog_folder() / (name if kind else name + PROJECT_SUFFIX)
            chosen = self.window.choose_save_path("Save Project As", suggested, kind)
            if chosen is None:
                return False
            path, folder = chosen
        folder = bool(folder)
        path = project_path(path.resolve(), folder)
        store: ProjectStore = FolderStore(path) if folder else FileStore(path)
        old = doc.store
        same = old is not None and old == store
        if path.exists() and not same:
            problem = self._replace_problem(store)
            if problem is not None:
                if problem:
                    self.window.ask("Save Project As", problem, [OK])
                return False
        was_read_only = doc.read_only
        if not self._save_into(store, check_outside=same):
            return False
        if not same:
            if old is not None and not was_read_only:
                remove_recovery(old.side_dir)
                release_lock(old.side_dir)
            if old is None:  # an untitled project saved for the first time
                self._remove_untitled_recovery()
            store.prepare()
            holder = acquire_lock(store.side_dir, force=True)
            if holder is not None:
                self.window.log(f"Could not take the lock of {path.name}")
        self.window.update_title()
        return True

    def _replace_problem(self, store: ProjectStore) -> str | None:
        """Why Save As cannot write over what is at ``store``'s path: a message, ``""`` when
        the user declined to replace it, or ``None`` to go ahead."""
        path = store.path
        if store.side_dir.is_dir() and held_by_other(store.side_dir) is not None:
            return f"{path.name} is open in another RigidForge."
        if store.folder:
            if not path.is_dir():
                return f"{path} is a file, not a folder."
            if not store.exists() and any(path.iterdir()):
                return f"{path} is not empty. Choose a new or empty folder."
        elif path.is_dir():
            return f"{path} is a folder. Choose a file name."
        if store.exists() or path.is_file():
            choice = self.window.ask(
                "Save Project As", f"{path.name} already exists. Replace it?", [OVERWRITE, CANCEL]
            )
            if choice != OVERWRITE:
                return ""
        return None

    def _save_into(self, store: ProjectStore, check_outside: bool = True) -> bool:
        doc = self.document
        path = store.path
        if check_outside:
            on_disk = store.disk_hash()
            if on_disk is not None and on_disk != doc.disk_hash:
                choice = self.window.ask(
                    "Project Changed on Disk",
                    f"{path.name} was changed outside RigidForge since it was opened. "
                    "Overwrite it with this version?",
                    [OVERWRITE, CANCEL],
                )
                if choice != OVERWRITE:
                    return False
        try:
            problems = doc.save_to(store)
        except (OSError, ProjectError) as exc:
            self.window.ask("Save Project", f"Could not save {path.name}:\n\n{exc}", [OK])
            return False
        remove_recovery(store.side_dir)
        self._autosaved = None
        self.window.save_workspace()  # the pose (and layout) go with the save
        self.mark_pose_saved()
        for problem in problems:
            self.window.log(f"Asset not saved: {problem}")
        self.window.log(f"Saved {path}")
        self.window.note_recent(path)
        return True

    # -- autosave ------------------------------------------------------------------------

    def autosave(self) -> bool:
        """Write the recovery file if there are unsaved edits it does not hold yet. Returns
        whether it wrote."""
        doc = self.document
        if doc.store is None:
            return self._autosave_untitled()
        directory = doc.store.side_dir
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
            write_recovery_file(path, doc.model, None, doc.asset_files)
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
        if folder is None or self.document.store is not None or self.dirty:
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
            doc.asset_files.update(recovery.pending_assets)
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
