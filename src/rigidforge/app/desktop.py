"""The desktop's view of the app: which ``.desktop`` entry is its own, and the ``.rforge``
file type for an AppImage (PR #12; part of issue #6).

On Wayland the compositor finds a window's icon through the desktop entry named by its app
ID, and the desktop portal refuses an ID with no installed entry. The ``.deb`` and the
Flatpak install ``io.github.sgstreet.rigidforge.desktop``. An AppImage installs nothing
itself; a tool such as Gear Lever writes an entry under its own name (``rigidforge.desktop``)
whose ``Exec=`` runs the AppImage, so that entry is the app's when the AppImage runs.

The ``.deb`` and the Flatpak also install the ``.rforge`` MIME type and its icons. An
AppImage carries them in its ``usr/share`` (``scripts/package.sh``), and
``register_file_type`` copies them into the user's data folder when they differ, so files
get their type and icon, and rebuilds the user's GTK icon cache when it predates them.
Nothing here imports Qt.
"""

import os
import shlex
import shutil
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

APP_ID = "io.github.sgstreet.rigidforge"
"""The bundle ID: the name of the desktop entry the packages install."""
MIME_FILE = f"{APP_ID}.xml"
MIME_ICON = f"{APP_ID}-project.png"

Runner = Callable[[Sequence[str]], object]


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
    """The ID (file name without ``.desktop``) of a user's desktop entry that runs
    ``appimage``, such as the one Gear Lever writes, or ``None``."""
    folder = data_home(env) / "applications"
    target = os.path.realpath(appimage)
    for entry in sorted(folder.glob("*.desktop")):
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
    """The desktop entry the app's windows belong to (their Wayland app ID): the packages'
    entry when installed, else, in an AppImage, an entry that runs it. ``None`` when there
    is neither, since the portal refuses an ID without an entry."""
    if installed_entry(env) is not None:
        return APP_ID
    appimage = env.get("APPIMAGE")
    return appimage_entry(Path(appimage), env) if appimage else None


def _copy_if_changed(source: Path, target: Path) -> bool:
    if target.is_file() and target.read_bytes() == source.read_bytes():
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    return True


def _run_quietly(command: Sequence[str]) -> object:
    return subprocess.run(command, check=False, capture_output=True, timeout=60)


def register_file_type(env: Mapping[str, str], run: Runner = _run_quietly) -> bool:
    """In an AppImage (``$APPIMAGE`` and ``$APPDIR`` set), copy its ``.rforge`` MIME type
    and icons into the user's data folder when they differ, and refresh the MIME and
    application databases. Returns whether anything changed. Outside an AppImage, or for
    an AppImage without them, nothing happens."""
    if not env.get("APPIMAGE") or not env.get("APPDIR"):
        return False
    share = Path(env["APPDIR"]) / "usr" / "share"
    mime = share / "mime" / "packages" / MIME_FILE
    if not mime.is_file():
        return False
    home = data_home(env)
    changed = _copy_if_changed(mime, home / "mime" / "packages" / MIME_FILE)
    icons = share / "icons" / "hicolor"
    for icon in sorted(icons.glob(f"*/mimetypes/{MIME_ICON}")):
        target = home / "icons" / "hicolor" / icon.relative_to(icons)
        changed = _copy_if_changed(icon, target) or changed
    if changed:
        if shutil.which("update-mime-database"):
            run(["update-mime-database", str(home / "mime")])
        applications = home / "applications"
        if applications.is_dir() and shutil.which("update-desktop-database"):
            run(["update-desktop-database", str(applications)])
    theme = home / "icons" / "hicolor"
    if _icon_cache_stale(theme):
        _refresh_icon_cache(theme, run)
        changed = True
    return changed


def _icon_cache_stale(theme: Path) -> bool:
    """Whether the theme folder has a GTK icon cache older than one of our icons. GTK trusts
    a cache that is not older than the theme folder itself, and adding a file to a size
    folder does not change that, so the cache hides the icon (user report on PR #12)."""
    cache = theme / "icon-theme.cache"
    if not cache.is_file():
        return False
    built = cache.stat().st_mtime
    return any(icon.stat().st_mtime > built for icon in theme.glob(f"*/mimetypes/{MIME_ICON}"))


def _refresh_icon_cache(theme: Path, run: Runner) -> None:
    """Rebuild the theme's icon cache, or, without the tool, mark the folder changed so GTK
    ignores the old cache."""
    tool = shutil.which("gtk-update-icon-cache") or shutil.which("gtk4-update-icon-cache")
    if tool is not None:
        run([tool, "--force", "--ignore-theme-index", "--quiet", str(theme)])
    if _icon_cache_stale(theme):
        os.utime(theme)
