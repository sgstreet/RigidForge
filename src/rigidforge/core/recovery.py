"""Lock file, autosave recovery file and stale-source check for an open project (M2 task 13).

Design doc section 7, "Save mechanics". Headless (no Qt), so the GUI's rules can be tested
without a display.

- **Lock file** ``rforge.lock`` in the project directory: JSON with the PID, host, user and
  start time of the process that has the project open. ``acquire_lock`` creates it
  atomically (``O_EXCL``). A lock left by a dead process on this host is stale and is taken
  over; a live process's lock, or one from another host (whose process cannot be checked),
  is reported to the caller, which asks the user. Only a warning: nothing stops a second
  writer that chooses to go ahead.
- **Recovery file** ``project.recovery.json`` beside ``project.json``: the unsaved model,
  written atomically by the GUI's autosave while there are unsaved edits, and deleted on
  save or when the user discards their edits. If it is still there when the project is
  opened, the last session ended without saving (usually a crash), and the GUI offers it.
  It records the hash of the ``project.json`` it was based on, so the offer can say when
  that file has changed since.
- **Stale sources**: a part's ``PartSource.original_path`` is a hint to the file it was
  imported from. ``stale_sources`` reports originals that now differ from the project's
  copy (changed in CAD since import) or are gone. Nothing is re-imported (that is M4).
"""

import getpass
import json
import os
import socket
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, cast

from pydantic import ValidationError

from rigidforge.core.model import RobotModel
from rigidforge.core.project import (
    PROJECT_FILE,
    ProjectError,
    atomic_write_bytes,
    migrate,
    sha256_bytes,
    sha256_file,
)

LOCK_FILE = "rforge.lock"
RECOVERY_FILE = "project.recovery.json"
RECOVERY_FORMAT = "rigidforge-recovery"
RECOVERY_VERSION = 1


# --- Lock file ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LockInfo:
    """Who holds a project open."""

    pid: int
    host: str
    user: str
    started: str
    """ISO 8601 time the lock was taken."""

    def describe(self) -> str:
        return f"{self.user} on {self.host} (process {self.pid}, since {self.started})"


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _user() -> str:
    try:
        return getpass.getuser()
    except (KeyError, OSError):
        return "unknown"


def this_process() -> LockInfo:
    return LockInfo(os.getpid(), socket.gethostname(), _user(), _now())


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # it exists, owned by someone else
    except OSError:
        return False
    return True


def read_lock(project: Path) -> LockInfo | None:
    """The lock's holder, or ``None`` when there is no lock. An unreadable lock file counts
    as held by an unknown process on an unknown host."""
    path = project / LOCK_FILE
    try:
        data = json.loads(path.read_bytes())
        return LockInfo(
            int(data["pid"]), str(data["host"]), str(data["user"]), str(data["started"])
        )
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError):
        return LockInfo(0, "unknown", "unknown", "unknown")


def lock_is_stale(lock: LockInfo) -> bool:
    """True when the holder is a process on this host that no longer runs."""
    return lock.host == socket.gethostname() and not _pid_alive(lock.pid)


def lock_is_ours(lock: LockInfo) -> bool:
    return lock.host == socket.gethostname() and lock.pid == os.getpid()


def held_by_other(project: Path) -> LockInfo | None:
    """The holder if another live (or uncheckable) process holds the project, else ``None``."""
    lock = read_lock(project)
    if lock is None or lock_is_ours(lock) or lock_is_stale(lock):
        return None
    return lock


def acquire_lock(project: Path, force: bool = False) -> LockInfo | None:
    """Take the project's lock. Returns ``None`` on success, or the other holder.

    A stale lock is replaced. ``force`` replaces a live one too (the user chose to open
    anyway). The project directory must exist.
    """
    path = project / LOCK_FILE
    mine = this_process()
    data = json.dumps(mine.__dict__, sort_keys=True).encode()
    for _ in range(2):
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        except FileExistsError:
            other = read_lock(project)
            if other is not None and not (force or lock_is_ours(other) or lock_is_stale(other)):
                return other
            path.unlink(missing_ok=True)
            continue
        with os.fdopen(fd, "wb") as file:
            file.write(data)
        return None
    other = read_lock(project)
    return other if other is not None and not lock_is_ours(other) else None


def release_lock(project: Path) -> None:
    """Remove the lock if this process holds it (never someone else's)."""
    lock = read_lock(project)
    if lock is not None and lock_is_ours(lock):
        (project / LOCK_FILE).unlink(missing_ok=True)


# --- Recovery file -----------------------------------------------------------------------


@dataclass(frozen=True)
class Recovery:
    model: RobotModel
    written: str
    """ISO 8601 time of the autosave."""
    base_hash: str | None
    """sha256 of the ``project.json`` the edits started from (``None`` if there was none)."""
    pending_assets: dict[str, Path] = field(default_factory=dict[str, Path])
    """An untitled project's imported files not yet copied into a project: asset name to the
    original file (``Document.pending_assets``; M4 task 5)."""

    def base_changed(self, project: Path) -> bool:
        """Whether ``project.json`` is no longer the file these edits started from."""
        current = project / PROJECT_FILE
        now = sha256_file(current) if current.is_file() else None
        return now != self.base_hash


def write_recovery(project: Path, model: RobotModel, base_hash: str | None) -> None:
    """Write the unsaved model to the project's recovery file, atomically."""
    write_recovery_file(project / RECOVERY_FILE, model, base_hash)


def write_recovery_file(
    path: Path,
    model: RobotModel,
    base_hash: str | None,
    pending_assets: Mapping[str, Path] | None = None,
) -> None:
    """Write a recovery file at ``path``, atomically (its folder must exist)."""
    data: dict[str, Any] = {
        "format": RECOVERY_FORMAT,
        "version": RECOVERY_VERSION,
        "written": _now(),
        "base_hash": base_hash,
        "model": model.model_dump(mode="json"),
    }
    if pending_assets:
        data["pending_assets"] = {name: str(src) for name, src in sorted(pending_assets.items())}
    text = json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
    atomic_write_bytes(path, text.encode())


def has_recovery(project: Path) -> bool:
    return (project / RECOVERY_FILE).is_file()


def read_recovery(project: Path) -> Recovery | None:
    """The project's recovery file, or ``None`` if there is none (see ``read_recovery_file``)."""
    return read_recovery_file(project / RECOVERY_FILE)


def read_recovery_file(path: Path) -> Recovery | None:
    """The recovery file's model, or ``None`` if there is none.

    Raises ``ProjectError`` if it cannot be read or does not hold a valid model. The model
    goes through the same schema migrations as ``project.json``.
    """
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ProjectError(f"cannot read {path}: {exc}") from exc
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise ProjectError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict) or cast("dict[str, Any]", data).get("format") != RECOVERY_FORMAT:
        raise ProjectError(f"{path} is not a RigidForge recovery file")
    data = cast("dict[str, Any]", data)
    model_data = data.get("model")
    if not isinstance(model_data, dict):
        raise ProjectError(f"{path} holds no model")
    migrated, _ = migrate(cast("dict[str, Any]", model_data))
    try:
        model = RobotModel.model_validate(migrated)
    except ValidationError as exc:
        raise ProjectError(f"{path} holds an invalid model: {exc.error_count()} error(s)") from exc
    base = data.get("base_hash")
    pending_data = data.get("pending_assets")
    pending: dict[str, Path] = {}
    if isinstance(pending_data, dict):
        for name, src in cast("dict[Any, Any]", pending_data).items():
            if isinstance(name, str) and isinstance(src, str):
                pending[name] = Path(src)
    return Recovery(
        model, str(data.get("written", "")), base if isinstance(base, str) else None, pending
    )


def remove_recovery(project: Path) -> None:
    (project / RECOVERY_FILE).unlink(missing_ok=True)


# --- Untitled projects (M4 task 5) --------------------------------------------------------

UNTITLED_PREFIX = "untitled-"
UNTITLED_SUFFIX = ".recovery.json"


def untitled_recovery_path(folder: Path, pid: int | None = None) -> Path:
    """Where this process (or ``pid``) autosaves an untitled project's unsaved edits.

    An untitled project has no directory of its own, so its recovery file lives in a
    per-user folder, one file per running RigidForge, named by its process id."""
    return folder / f"{UNTITLED_PREFIX}{os.getpid() if pid is None else pid}{UNTITLED_SUFFIX}"


def left_untitled_recoveries(folder: Path) -> list[Path]:
    """Untitled recovery files whose process no longer runs (it ended without saving),
    newest first. A file of a running RigidForge is its own business."""
    found: list[tuple[float, Path]] = []
    for path in folder.glob(f"{UNTITLED_PREFIX}*{UNTITLED_SUFFIX}"):
        pid_text = path.name.removeprefix(UNTITLED_PREFIX).removesuffix(UNTITLED_SUFFIX)
        if not pid_text.isdigit():
            continue
        pid = int(pid_text)
        if pid == os.getpid() or _pid_alive(pid):
            continue
        try:
            found.append((path.stat().st_mtime, path))
        except OSError:
            continue
    return [path for _mtime, path in sorted(found, reverse=True)]


# --- Outside edits -----------------------------------------------------------------------


def project_file_hash(project: Path) -> str | None:
    """sha256 of ``project.json`` now, or ``None`` if there is none."""
    path = project / PROJECT_FILE
    try:
        return sha256_bytes(path.read_bytes())
    except FileNotFoundError:
        return None


# --- Stale sources -----------------------------------------------------------------------


@dataclass(frozen=True)
class StaleSource:
    """A source file that no longer matches the project's copy of it."""

    asset: str
    original_path: str
    status: Literal["changed", "missing"]
    """``"changed"``: the file at the original path differs from the copy (edited in CAD
    since import). ``"missing"``: there is no file there now (moved or deleted)."""
    parts: int
    """How many of the model's parts come from it."""


def stale_sources(model: RobotModel) -> list[StaleSource]:
    """Originals that changed or disappeared since import, one entry per source file."""
    counts: dict[tuple[str, str, str], int] = {}
    for part in model.parts:
        src = part.source
        if src.original_path:
            key = (src.asset, src.sha256, src.original_path)
            counts[key] = counts.get(key, 0) + 1
    found: list[StaleSource] = []
    for (asset, digest, original), parts in sorted(counts.items()):
        path = Path(original)
        try:
            if not path.is_file():
                found.append(StaleSource(asset, original, "missing", parts))
            elif sha256_file(path) != digest:
                found.append(StaleSource(asset, original, "changed", parts))
        except OSError:
            found.append(StaleSource(asset, original, "missing", parts))
    return found
