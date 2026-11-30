"""Where a project lives: a single file or a folder, behind one interface (issue #9; design
doc section 7, "Single-file projects").

- ``FileStore``: ``robot.rforge``, a ZIP container (``core.container``). Its assets are
  extracted into a content-addressed folder shared by every project
  (``$XDG_CACHE_HOME/rigidforge/assets``). Its lock, recovery file, workspace and backup go
  in a per-project folder under ``$XDG_STATE_HOME/rigidforge/projects/`` and its caches
  under ``$XDG_CACHE_HOME/rigidforge/projects/``, both keyed by the file's path, so nothing
  but the export folder is written beside the file.
- ``FolderStore``: the ``robot.rforge/`` folder (``core.project``), with everything inside
  it, as before issue #9. Kept for projects in version control.

Front ends hold a ``ProjectStore`` and work from ``asset_files`` (asset name to a local
file), never from ``assets/`` directly, so the two kinds behave alike.
"""

import hashlib
import os
import tempfile
from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from rigidforge.core.container import (
    extract_asset,
    read_container,
    write_container,
)
from rigidforge.core.model import RobotModel
from rigidforge.core.project import (
    ASSETS_DIR,
    CACHE_DIR,
    PROJECT_FILE,
    PROJECT_SUFFIX,
    LoadedProject,
    ProjectError,
    add_asset,
    asset_name,
    asset_path,
    atomic_write_bytes,
    copy_asset,
    dumps_model,
    load_project,
    parse_project,
    remove_unused_assets,
    save_project,
    sha256_file,
)

EXPORT_DIR = "export"
"""A folder project's default export folder, inside it."""
EXPORT_SUFFIX = "-export"
"""A single-file project's default export folder is ``<name>-export`` beside it."""
BACKUP_FILE = "project.rforge.bak"
PATH_NOTE = "path.txt"
_KEY_CHARS = 16


def state_home() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")


def cache_home() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")


def shared_assets_dir() -> Path:
    """Extracted and imported assets of single-file and untitled projects, by content name.

    Safe to delete while RigidForge is not running: files are extracted again on open."""
    return cache_home() / "rigidforge" / "assets"


def project_key(path: Path) -> str:
    """The name of a single-file project's state and cache folders: from its resolved path."""
    return hashlib.sha256(str(path.resolve()).encode()).hexdigest()[:_KEY_CHARS]


@dataclass(frozen=True)
class Opened:
    """A loaded project and the local files of its assets."""

    loaded: LoadedProject
    asset_files: dict[str, Path]


def stage_asset(source: Path) -> tuple[str, str, Path]:
    """Copy ``source`` into the shared asset folder (for a project that has no ``assets/``
    of its own) and return ``(name, sha256, file)``. An existing copy with the same bytes is
    reused."""
    digest = sha256_file(source)
    name = asset_name(source, digest)
    folder = shared_assets_dir()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / name
    if not (target.is_file() and sha256_file(target) == digest):
        atomic_write_bytes(target, source.read_bytes())
    return name, digest, target


class ProjectStore(ABC):
    """A project's location and how to read and write it."""

    folder: bool = False

    def __init__(self, path: Path) -> None:
        self.path = path.resolve()

    def __repr__(self) -> str:
        return f"{type(self).__name__}({str(self.path)!r})"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, ProjectStore) and (
            (type(self), self.path) == (type(other), other.path)
        )

    def __hash__(self) -> int:
        return hash((type(self), self.path))

    @property
    def name(self) -> str:
        """The project's name: the file or folder name without ``.rforge``."""
        return self.path.name.removesuffix(PROJECT_SUFFIX) or "robot"

    @property
    @abstractmethod
    def side_dir(self) -> Path:
        """Where the lock, recovery file and workspace go (made by ``prepare``)."""

    @property
    @abstractmethod
    def cache_dir(self) -> Path:
        """Derived data (``geometry/``, ``collision/``): regenerable."""

    @property
    @abstractmethod
    def export_dir(self) -> Path:
        """The default export folder."""

    @abstractmethod
    def exists(self) -> bool:
        """Whether a saved project is there."""

    @abstractmethod
    def disk_hash(self) -> str | None:
        """sha256 of what is saved now, to notice outside edits (``None``: nothing saved)."""

    @abstractmethod
    def open(self) -> Opened:
        """Load the project and make its assets available as local files."""

    @abstractmethod
    def save(self, model: RobotModel, assets: Mapping[str, Path]) -> tuple[str, list[str]]:
        """Save ``model`` with the assets it uses, taken from ``assets`` (name to file; it may
        name more, such as those the undo history uses). Returns the new ``disk_hash`` and
        the assets that could not be written (the save goes ahead regardless)."""

    @abstractmethod
    def import_asset(self, source: Path) -> tuple[str, str, Path]:
        """Copy an imported file where this project keeps its assets: ``(name, sha256,
        local file)``."""

    def prepare(self) -> None:
        """Make ``side_dir`` (before taking the lock or writing a recovery file)."""
        self.side_dir.mkdir(parents=True, exist_ok=True)


class FolderStore(ProjectStore):
    """A ``*.rforge/`` folder: ``project.json``, ``assets/`` and the side files inside."""

    folder = True

    @property
    def side_dir(self) -> Path:
        return self.path

    @property
    def cache_dir(self) -> Path:
        return self.path / CACHE_DIR

    @property
    def export_dir(self) -> Path:
        return self.path / EXPORT_DIR

    def exists(self) -> bool:
        return (self.path / PROJECT_FILE).is_file()

    def disk_hash(self) -> str | None:
        try:
            return hashlib.sha256((self.path / PROJECT_FILE).read_bytes()).hexdigest()
        except FileNotFoundError:
            return None

    def open(self) -> Opened:
        loaded = load_project(self.path)
        return Opened(loaded, self.local_assets(p.source.asset for p in loaded.model.parts))

    def local_assets(self, names: Iterable[str]) -> dict[str, Path]:
        files: dict[str, Path] = {}
        for name in names:
            try:
                files[name] = asset_path(self.path, name)
            except ProjectError:
                continue  # an unsafe name: reported by the asset check
        return files

    def save(self, model: RobotModel, assets: Mapping[str, Path]) -> tuple[str, list[str]]:
        self.path.mkdir(parents=True, exist_ok=True)
        problems: list[str] = []
        for name in sorted(assets):
            source = assets[name]
            try:
                target = asset_path(self.path, name)
                if source.resolve() == target:
                    continue
                if source.is_file():
                    copy_asset(self.path, name, source)
            except (OSError, ProjectError) as exc:
                problems.append(f"{name}: {exc}")
        held = {**self.local_assets(p.source.asset for p in model.parts), **assets}
        problems.extend(_missing(model, held))
        digest = save_project(model, self.path)
        remove_unused_assets(model, self.path, keep=assets)
        return digest, problems

    def import_asset(self, source: Path) -> tuple[str, str, Path]:
        name, digest = add_asset(self.path, source)
        return name, digest, self.path / ASSETS_DIR / name


def _missing(model: RobotModel, assets: Mapping[str, Path]) -> list[str]:
    names = sorted({p.source.asset for p in model.parts})
    return [f"{n}: no file to copy it from" for n in names if not _usable(assets.get(n))]


def _usable(file: Path | None) -> bool:
    return file is not None and file.is_file()


class FileStore(ProjectStore):
    """A single ``*.rforge`` file (``core.container``), side files in XDG folders."""

    @property
    def side_dir(self) -> Path:
        return state_home() / "rigidforge" / "projects" / project_key(self.path)

    @property
    def cache_dir(self) -> Path:
        return cache_home() / "rigidforge" / "projects" / project_key(self.path)

    @property
    def export_dir(self) -> Path:
        return self.path.parent / f"{self.name}{EXPORT_SUFFIX}"

    def exists(self) -> bool:
        return self.path.is_file()

    def disk_hash(self) -> str | None:
        try:
            return sha256_file(self.path)
        except FileNotFoundError:
            return None

    def prepare(self) -> None:
        super().prepare()
        note = self.side_dir / PATH_NOTE
        text = f"{self.path}\n"
        try:
            if not note.is_file() or note.read_text(encoding="utf-8") != text:
                atomic_write_bytes(note, text.encode())
        except OSError:
            pass  # only a note for a person looking

    def open(self) -> Opened:
        container = read_container(self.path)
        loaded = parse_project(container.project_json, self.path, f"{self.path}:{PROJECT_FILE}")
        loaded = replace(loaded, disk_hash=sha256_file(self.path))
        wanted: dict[str, str] = {}
        for part in loaded.model.parts:
            wanted.setdefault(part.source.asset, part.source.sha256)
        files: dict[str, Path] = {}
        held = set(container.assets)
        for name, digest in sorted(wanted.items()):
            if name not in held:
                continue  # missing: reported by the asset check
            files[name] = self._extract(name, digest)
        return Opened(loaded, files)

    def _extract(self, name: str, digest: str) -> Path:
        """Extract an asset into the shared folder, or reuse the copy already there. A copy
        whose bytes do not match the part's hash is kept in this project's own cache, so it
        never stands in for the real file in another project."""
        shared = shared_assets_dir()
        target = shared / name
        if target.is_file() and sha256_file(target) == digest:
            return target
        shared.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=shared, prefix=f".{name}.", suffix=".tmp")
        tmp = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as handle:
                extract_asset(self.path, name, handle)
                handle.flush()
                os.fsync(handle.fileno())
            if sha256_file(tmp) != digest:
                target = self.cache_dir / "mismatched" / name
                target.parent.mkdir(parents=True, exist_ok=True)
            os.chmod(tmp, 0o644)
            os.replace(tmp, target)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        return target

    def save(self, model: RobotModel, assets: Mapping[str, Path]) -> tuple[str, list[str]]:
        used = sorted({p.source.asset for p in model.parts})
        files = {n: assets[n] for n in used if _usable(assets.get(n))}
        problems = _missing(model, assets)
        self.prepare()
        try:
            write_container(
                self.path, dumps_model(model), files, backup=self.side_dir / BACKUP_FILE
            )
        except OSError as exc:
            raise ProjectError(f"cannot write {self.path}: {exc}") from exc
        return sha256_file(self.path), problems

    def import_asset(self, source: Path) -> tuple[str, str, Path]:
        return stage_asset(source)


def open_store(path: Path) -> ProjectStore:
    """The store for ``path`` as it is on disk: a folder is a ``FolderStore``; a file, or
    nothing yet, a ``FileStore``."""
    return FolderStore(path) if path.is_dir() else FileStore(path)


def is_project(path: Path) -> bool:
    """Whether ``path`` holds a saved project of either kind."""
    return open_store(path).exists()


def another_project_export(out: Path, store: "ProjectStore") -> bool:
    """Whether ``out`` is the default export folder of a project other than ``store``: a
    folder's ``export/``, or ``name-export`` beside ``name.rforge``. A remembered export
    folder like that came along from the project this one was saved from (Save As keeps
    the workspace), so the dialog uses ``store``'s own default instead (PR #11 review)."""
    if out == store.export_dir:
        return False
    if out.name == EXPORT_DIR and out.parent.is_dir() and is_project(out.parent):
        return True
    if out.name.endswith(EXPORT_SUFFIX):
        beside = out.with_name(out.name.removesuffix(EXPORT_SUFFIX) + PROJECT_SUFFIX)
        return beside.is_file() and is_project(beside)
    return False


def with_suffix(path: Path) -> Path:
    """``path`` with ``.rforge`` added if it does not end with it."""
    return path if path.suffix == PROJECT_SUFFIX else path.with_name(path.name + PROJECT_SUFFIX)


def project_path(path: Path, folder: bool) -> Path:
    """Where a project saved at ``path`` goes: a single file always ends with ``.rforge``; a
    folder never does (the suffix marks the single file, PR #11 review), even when typed or
    when Save As picks a 0.5.0 ``name.rforge/`` folder. Saving such a folder in place does
    not come through here, so it keeps its name."""
    if not folder:
        return with_suffix(path)
    if path.suffix == PROJECT_SUFFIX and path.stem:
        return path.with_name(path.stem)
    return path
