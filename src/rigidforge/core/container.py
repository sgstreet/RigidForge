"""The single-file project container: a ZIP like 3MF or ODF (issue #9; design doc section 7).

Layout, in this order::

    mimetype       "application/x-rigidforge", stored (not compressed), the first entry
    rforge.json    the manifest: {"container_version": 1, "format": "rigidforge-project"}
    project.json   the canonical model bytes, as in a project folder
    assets/<name>  copied source files, deflated, sorted by name

``mimetype`` comes first and uncompressed so that its name sits at byte 30 and its value at
byte 38 of the file, where shared-mime-info's magic rule looks for it: a desktop can tell a
project from any other ZIP. Every entry has the same fixed time and attributes, so equal
projects give byte-identical files.

Reading checks the mimetype and manifest, refuses a newer container version, ignores entries
it does not know (a later version may add some), and rejects asset names that are not a
plain file name inside ``assets/``.
"""

import json
import os
import tempfile
import zipfile
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, cast

from rigidforge.core.project import (
    ASSETS_DIR,
    PROJECT_FILE,
    ProjectError,
    fsync_dir,
    new_file_mode,
)

MIME_TYPE = "application/x-rigidforge"
MIMETYPE_ENTRY = "mimetype"
MANIFEST_ENTRY = "rforge.json"
CONTAINER_FORMAT = "rigidforge-project"
CONTAINER_VERSION = 1
_DATE = (1980, 1, 1, 0, 0, 0)
"""The earliest time a ZIP can hold: fixed, so saves are reproducible."""
_FILE_ATTR = 0o100644 << 16
"""A regular file, rw-r--r--, in the external attributes' Unix half."""
_CHUNK = 1 << 20


class ContainerError(ProjectError):
    """The file is not a RigidForge project container, or a damaged one."""


def manifest_bytes() -> bytes:
    data = {"container_version": CONTAINER_VERSION, "format": CONTAINER_FORMAT}
    return (json.dumps(data, sort_keys=True, indent=2) + "\n").encode()


def is_container(path: Path) -> bool:
    """Whether ``path`` is a file that starts like a project container (a cheap check of the
    first entry, as the desktop's magic rule does)."""
    try:
        with path.open("rb") as handle:
            head = handle.read(38 + len(MIME_TYPE))
    except OSError:
        return False
    return (
        head[:4] == b"PK\x03\x04"
        and head[30:38] == MIMETYPE_ENTRY.encode()
        and head[38:] == MIME_TYPE.encode()
    )


def _info(name: str, compress: int) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, date_time=_DATE)
    info.compress_type = compress
    info.external_attr = _FILE_ATTR
    info.create_system = 3  # Unix, so the attributes above are read as Unix modes
    return info


def _asset_entry(name: str) -> str:
    if not name or "/" in name or "\\" in name or name in (".", "..") or name.startswith("."):
        raise ContainerError(f"unsafe asset name: {name!r}")
    return f"{ASSETS_DIR}/{name}"


def write_container(
    path: Path, project_json: bytes, assets: Mapping[str, Path], backup: Path | None = None
) -> None:
    """Write a container to ``path`` atomically: a temp file beside it, fsync, rename.

    ``assets`` maps asset names to the files holding them. With ``backup``, the file being
    replaced is copied there first (one rotating backup). The new file gets the replaced
    file's mode, or 0666 less the umask.
    """
    try:
        mode = path.stat().st_mode & 0o7777
    except FileNotFoundError:
        mode = new_file_mode()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as handle:
            with zipfile.ZipFile(handle, "w") as archive:
                archive.writestr(_info(MIMETYPE_ENTRY, zipfile.ZIP_STORED), MIME_TYPE)
                archive.writestr(_info(MANIFEST_ENTRY, zipfile.ZIP_DEFLATED), manifest_bytes())
                archive.writestr(_info(PROJECT_FILE, zipfile.ZIP_DEFLATED), project_json)
                for name in sorted(assets):
                    info = _info(_asset_entry(name), zipfile.ZIP_DEFLATED)
                    with assets[name].open("rb") as src, archive.open(info, "w") as dst:
                        for chunk in iter(lambda: src.read(_CHUNK), b""):
                            dst.write(chunk)
            handle.flush()
            os.fsync(handle.fileno())
        if backup is not None and path.is_file():
            backup.parent.mkdir(parents=True, exist_ok=True)
            _copy_atomic(path, backup)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    fsync_dir(path.parent)


def _copy_atomic(source: Path, target: Path) -> None:
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as dst, source.open("rb") as src:
            for chunk in iter(lambda: src.read(_CHUNK), b""):
                dst.write(chunk)
            dst.flush()
            os.fsync(dst.fileno())
        os.replace(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


@dataclass(frozen=True)
class Container:
    """What a container holds: the project bytes and the asset entries by name."""

    project_json: bytes
    assets: tuple[str, ...]
    """Asset names (without ``assets/``), sorted."""


@contextmanager
def _open(path: Path) -> Generator[zipfile.ZipFile]:
    try:
        archive = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise ContainerError(f"{path} is not a RigidForge project file: {exc}") from exc
    try:
        yield archive
    finally:
        archive.close()


def _check_manifest(path: Path, archive: zipfile.ZipFile) -> None:
    names = archive.namelist()
    if not names or names[0] != MIMETYPE_ENTRY:
        raise ContainerError(f"{path} is not a RigidForge project file (no mimetype first)")
    try:
        mimetype = archive.read(MIMETYPE_ENTRY).decode().strip()
        manifest: Any = json.loads(archive.read(MANIFEST_ENTRY))
    except (KeyError, ValueError, zipfile.BadZipFile) as exc:
        raise ContainerError(f"{path} has no valid manifest: {exc}") from exc
    if mimetype != MIME_TYPE or not isinstance(manifest, dict):
        raise ContainerError(f"{path} is not a RigidForge project file")
    manifest = cast(dict[str, Any], manifest)
    version = manifest.get("container_version")
    if manifest.get("format") != CONTAINER_FORMAT or not isinstance(version, int):
        raise ContainerError(f"{path} has an invalid manifest")
    if version > CONTAINER_VERSION:
        raise ContainerError(
            f"{path} is container version {version}, newer than this RigidForge reads "
            f"({CONTAINER_VERSION}): update RigidForge to open it"
        )


def read_container(path: Path) -> Container:
    """Read the manifest, ``project.json`` and the list of assets.

    Raises ``ContainerError`` for a file that is not a container, a newer container version,
    a missing ``project.json`` or an unsafe asset name.
    """
    with _open(path) as archive:
        _check_manifest(path, archive)
        try:
            project_json = archive.read(PROJECT_FILE)
        except KeyError as exc:
            raise ContainerError(f"{path} holds no {PROJECT_FILE}") from exc
        except (OSError, zipfile.BadZipFile) as exc:
            raise ContainerError(f"{path}: cannot read {PROJECT_FILE}: {exc}") from exc
        assets: list[str] = []
        prefix = f"{ASSETS_DIR}/"
        for name in archive.namelist():
            if name.startswith(prefix) and not name.endswith("/"):
                asset = name.removeprefix(prefix)
                _asset_entry(asset)  # raises for a nested or hidden name
                assets.append(asset)
        return Container(project_json, tuple(sorted(assets)))


def extract_asset(path: Path, name: str, target: IO[bytes]) -> None:
    """Copy the asset ``name`` from the container at ``path`` into ``target``."""
    entry = _asset_entry(name)
    with _open(path) as archive:
        try:
            with archive.open(entry) as src:
                for chunk in iter(lambda: src.read(_CHUNK), b""):
                    target.write(chunk)
        except KeyError as exc:
            raise ContainerError(f"{path} holds no asset {name!r}") from exc
        except (OSError, zipfile.BadZipFile) as exc:
            raise ContainerError(f"{path}: cannot read asset {name!r}: {exc}") from exc
