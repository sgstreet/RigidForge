"""The desktop's view of the app: which ``.desktop`` entry is its own, and the ``.rforge``
file type for an AppImage (PR #12; part of issue #6).

On Wayland the compositor finds a window's icon through the desktop entry named by its app
ID, and the desktop portal refuses an ID with no installed entry. The ``.deb`` and the
Flatpak install ``io.github.sgstreet.rigidforge.desktop``. An AppImage installs nothing
itself; a tool such as Gear Lever writes an entry under its own name (``rigidforge.desktop``)
whose ``Exec=`` runs the AppImage, so that entry is the app's when the AppImage runs.

The ``.deb`` and the Flatpak also install the ``.rforge`` MIME type and its icons. An
AppImage carries them in its ``usr/share`` (``scripts/package.sh``), and
while a menu entry runs the AppImage, ``sync_file_type`` copies them into the user's data
folder (rebuilding a GTK icon cache that predates them), and removes them again at a later
start of any RigidForge once that AppImage or its entry is gone.
Nothing here imports Qt.
"""

import json
import os
import shlex
import shutil
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import cast

APP_ID = "io.github.sgstreet.rigidforge"
"""The bundle ID: the name of the desktop entry the packages install."""
MIME_FILE = f"{APP_ID}.xml"
MIME_ICON = f"{APP_ID}-project.png"

Runner = Callable[[Sequence[str]], bool]
"""Runs a command and says whether it succeeded."""


def data_home(env: Mapping[str, str]) -> Path:
    return Path(env.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")


def data_folders(env: Mapping[str, str]) -> list[Path]:
    """The XDG data folders, the user's first."""
    dirs = env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    return [data_home(env), *(Path(d) for d in dirs.split(":") if d)]


def installed_entry(env: Mapping[str, str]) -> Path | None:
    """The installed ``.desktop`` file named by the app ID, if any."""
    for folder in data_folders(env):
        entry = folder / "applications" / f"{APP_ID}.desktop"
        if entry.is_file():
            return entry
    return None


def _exec_line(entry: Path) -> str | None:
    """The ``Exec=`` of the entry's ``[Desktop Entry]`` group."""
    group = None
    try:
        lines = entry.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("["):
            group = stripped
        elif group == "[Desktop Entry]" and stripped.startswith("Exec="):
            return stripped.removeprefix("Exec=")
    return None


def appimage_entry(appimage: Path, env: Mapping[str, str]) -> str | None:
    """The ID (file name without ``.desktop``) of a desktop entry that runs ``appimage``,
    such as the one Gear Lever writes, or ``None``. The user's entries come first, then the
    system's (``$XDG_DATA_DIRS``: AppImageLauncher can integrate system-wide)."""
    target = os.path.realpath(appimage)
    entries = (
        entry
        for folder in data_folders(env)
        for entry in sorted((folder / "applications").glob("*.desktop"))
    )
    for entry in entries:
        line = _exec_line(entry)
        if line is None:
            continue
        try:
            words = shlex.split(line)
        except ValueError:
            continue
        if any(os.path.realpath(w) == target for w in words if w.startswith("/")):
            return entry.stem
    return None


def desktop_entry_id(env: Mapping[str, str]) -> str | None:
    """The desktop entry the app's windows belong to (their Wayland app ID). In an AppImage,
    an entry that runs that AppImage, never the ``.deb``'s or the Flatpak's entry, which
    would merge their dock icons and launch the other install (review of PR #12);
    otherwise the packages' entry when installed. ``None`` when there is none, since the
    portal refuses an ID without an entry."""
    appimage = env.get("APPIMAGE")
    if appimage:
        return appimage_entry(Path(appimage), env)
    return APP_ID if installed_entry(env) is not None else None


def _copy_if_changed(source: Path, target: Path) -> bool:
    if target.is_file() and target.read_bytes() == source.read_bytes():
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    return True


def _run_quietly(command: Sequence[str]) -> bool:
    try:
        done = subprocess.run(command, check=False, capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def _run(run: Runner, command: Sequence[str]) -> bool:
    """Run ``command``; a runner that raises counts as a failure, so a fallback still runs."""
    try:
        return bool(run(command))
    except (OSError, subprocess.SubprocessError):
        return False


def _registered_files(home: Path) -> list[Path]:
    """The file type's files in the user's data folder. Their names carry the app ID and the
    packages install theirs elsewhere (``/usr/share``, the Flatpak's own folders), so files
    under these names in the user's folder come from an AppImage."""
    return [
        home / "mime" / "packages" / MIME_FILE,
        *sorted((home / "icons" / "hicolor").glob(f"*/mimetypes/{MIME_ICON}")),
    ]


def marker_path(env: Mapping[str, str]) -> Path:
    """Which AppImage registered the file type, and whether the MIME and application
    databases were refreshed since (JSON: ``{"appimage": path, "refreshed": bool}``)."""
    return data_home(env) / "rigidforge" / "file-type.json"


def file_type_registered(env: Mapping[str, str]) -> bool:
    return any(f.is_file() for f in _registered_files(data_home(env)))


def _integrated_appimage(env: Mapping[str, str]) -> tuple[Path, Path] | None:
    """This AppImage and its MIME file, when it runs from a menu entry the user has (such
    as Gear Lever's) and carries the file type."""
    appimage, appdir = env.get("APPIMAGE"), env.get("APPDIR")
    if not appimage or not appdir:
        return None
    mime = Path(appdir) / "usr" / "share" / "mime" / "packages" / MIME_FILE
    if not mime.is_file() or appimage_entry(Path(appimage), env) is None:
        return None
    return Path(appimage), mime


def _refresh_databases(home: Path, run: Runner) -> bool:
    """Refresh the MIME database, and the applications' one if that folder exists, with
    whichever tools are installed. Returns whether no run failed."""
    ok = True
    if shutil.which("update-mime-database"):
        ok = _run(run, ["update-mime-database", str(home / "mime")]) and ok
    applications = home / "applications"
    if applications.is_dir() and shutil.which("update-desktop-database"):
        ok = _run(run, ["update-desktop-database", str(applications)]) and ok
    return ok


def register_file_type(env: Mapping[str, str], run: Runner = _run_quietly) -> bool:
    """In an AppImage that the user has added to the applications menu (an entry runs
    ``$APPIMAGE``, such as Gear Lever's): copy its ``.rforge`` MIME type and icons into the
    user's data folder when they differ, record which AppImage did (``marker_path``), and
    refresh the MIME and application databases after a copy, or again at a later start if
    the last refresh failed. Also, at each start, rebuild a GTK icon cache that predates the
    icons, or mark the theme folder changed so GTK ignores it (``_refresh_icon_cache``).
    Returns whether any of this was done. Otherwise nothing happens: an AppImage that is
    only run leaves nothing behind."""
    found = _integrated_appimage(env)
    if found is None:
        return False
    appimage, mime = found
    share = mime.parents[2]
    home = data_home(env)
    changed = _copy_if_changed(mime, home / "mime" / "packages" / MIME_FILE)
    icons = share / "icons" / "hicolor"
    for icon in sorted(icons.glob(f"*/mimetypes/{MIME_ICON}")):
        target = home / "icons" / "hicolor" / icon.relative_to(icons)
        changed = _copy_if_changed(icon, target) or changed
    path = os.path.realpath(appimage)
    before = _read_marker(env) or {}  # unreadable: rewritten below
    refreshed = bool(before.get("refreshed")) and before.get("appimage") == path
    if changed or not refreshed:
        refreshed = _refresh_databases(home, run)
        changed = True
    record = {"appimage": path, "refreshed": refreshed}
    if before != record:
        marker = marker_path(env)
        marker.parent.mkdir(parents=True, exist_ok=True)
        tmp = marker.with_name(marker.name + ".tmp")
        tmp.write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
        tmp.replace(marker)  # whole or not at all, so a reader never sees half a record
    theme = home / "icons" / "hicolor"
    if _icon_cache_stale(theme):
        _refresh_icon_cache(theme, run)
        changed = True
    return changed


def remove_file_type(env: Mapping[str, str], run: Runner = _run_quietly) -> bool:
    """Remove the file type's MIME file, icons and marker from the user's data folder, and
    refresh the databases. Returns whether there was anything to remove."""
    home = data_home(env)
    removed = False
    for path in _registered_files(home):
        if path.is_file():
            path.unlink()
            removed = True
    marker_path(env).unlink(missing_ok=True)
    if removed:
        _refresh_databases(home, run)
        theme = home / "icons" / "hicolor"
        if (theme / "icon-theme.cache").is_file():
            _refresh_icon_cache(theme, run, force=True)
    return removed


def _read_marker(env: Mapping[str, str]) -> dict[str, object] | None:
    """The marker's record: ``{}`` when there is none, ``None`` when one is there but cannot
    be read (half written, say)."""
    path = marker_path(env)
    if not path.exists():
        return {}
    try:
        data: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return cast(dict[str, object], data) if isinstance(data, dict) else None


def sync_file_type(env: Mapping[str, str], run: Runner = _run_quietly) -> str | None:
    """At start-up, from any RigidForge: register the file type from this AppImage if the
    user has it in the applications menu, else remove one an AppImage registered that is
    no longer there (its file or its menu entry gone: Gear Lever removed it), since
    nothing of RigidForge's runs when an AppImage is removed (user request on PR #12).
    Returns "registered", "removed" or ``None``."""
    if _integrated_appimage(env) is not None:
        return "registered" if register_file_type(env, run) else None
    if not file_type_registered(env):
        return None
    record = _read_marker(env)
    if record is None:
        return None  # unreadable: keep it; its AppImage rewrites the record when it starts
    appimage = record.get("appimage")
    if (
        isinstance(appimage, str)
        and Path(appimage).is_file()
        and appimage_entry(Path(appimage), env)
    ):
        return None
    return "removed" if remove_file_type(env, run) else None


def _icon_cache_stale(theme: Path) -> bool:
    """Whether the theme folder has a GTK icon cache that GTK still trusts (it is not older
    than the folder itself) but that is older than one of our icons. Adding a file to a size
    folder leaves the theme folder's time alone, so such a cache hides the icon (user report
    on PR #12). A cache GTK already ignores is not stale: refreshing it would change
    nothing."""
    cache = theme / "icon-theme.cache"
    if not cache.is_file():
        return False
    built = cache.stat().st_mtime
    if built < theme.stat().st_mtime:
        return False
    return any(icon.stat().st_mtime > built for icon in theme.glob(f"*/mimetypes/{MIME_ICON}"))


def _refresh_icon_cache(theme: Path, run: Runner, force: bool = False) -> None:
    """Rebuild the theme's icon cache with ``gtk-update-icon-cache``, or
    ``gtk4-update-icon-cache`` where only that exists. When neither is installed, or the run
    fails, mark the folder changed instead, so GTK ignores the old cache. ``force`` does so
    after a removal too, which leaves no newer icon to compare with."""
    tool = shutil.which("gtk-update-icon-cache") or shutil.which("gtk4-update-icon-cache")
    rebuilt = tool is not None and _run(
        run, [tool, "--force", "--ignore-theme-index", "--quiet", str(theme)]
    )
    if not rebuilt and (force or _icon_cache_stale(theme)):
        os.utime(theme)
