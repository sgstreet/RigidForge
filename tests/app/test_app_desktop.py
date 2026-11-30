"""The app's desktop entry and an AppImage's .rforge file type (PR #12; issue #6), without
Qt."""

import shutil
from collections.abc import Sequence
from pathlib import Path

from rigidforge.app.desktop import (
    APP_ID,
    MIME_FILE,
    MIME_ICON,
    appimage_entry,
    desktop_entry_id,
    register_file_type,
)


def _env(tmp_path: Path, **extra: str) -> dict[str, str]:
    return {
        "XDG_DATA_HOME": str(tmp_path / "home"),
        "XDG_DATA_DIRS": str(tmp_path / "system"),
        **extra,
    }


def _entry(folder: Path, name: str, text: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.desktop"
    path.write_text(text)
    return path


def test_the_entry_is_the_packages_or_one_that_runs_the_appimage(tmp_path: Path) -> None:
    appimage = tmp_path / "AppImages" / "rigidforge.appimage"
    env = _env(tmp_path)
    assert desktop_entry_id(env) is None  # the source tree: no entry
    assert desktop_entry_id({**env, "APPIMAGE": str(appimage)}) is None  # not integrated
    apps = tmp_path / "home" / "applications"
    _entry(apps, "mayo", "[Desktop Entry]\nExec=env DESKTOPINTEGRATION=1 /x/mayo.appimage %U\n")
    _entry(apps, "broken", '[Desktop Entry]\nExec="unterminated\n')
    _entry(apps, "other", f"[Desktop Action x]\nExec={appimage}\n[Desktop Entry]\nExec=true\n")
    assert appimage_entry(appimage, env) is None  # only [Desktop Entry]'s Exec counts
    _entry(apps, "rigidforge", f"[Desktop Entry]\nExec=env DESKTOPINTEGRATION=1 {appimage} %F\n")
    assert desktop_entry_id({**env, "APPIMAGE": str(appimage)}) == "rigidforge"  # Gear Lever's
    _entry(tmp_path / "system" / "applications", APP_ID, "[Desktop Entry]\n")
    assert desktop_entry_id({**env, "APPIMAGE": str(appimage)}) == APP_ID  # installed: wins


def test_an_appimage_registers_its_file_type_for_the_user(tmp_path: Path) -> None:
    appdir = tmp_path / "AppDir"
    share = appdir / "usr" / "share"
    (share / "mime" / "packages").mkdir(parents=True)
    (share / "mime" / "packages" / MIME_FILE).write_text("<mime-info/>")
    for size in ("16x16", "512x512"):
        icon = share / "icons" / "hicolor" / size / "mimetypes" / MIME_ICON
        icon.parent.mkdir(parents=True)
        icon.write_bytes(size.encode())
    ran: list[Sequence[str]] = []
    env = _env(tmp_path)
    assert not register_file_type(env, ran.append)  # not an AppImage
    env = _env(tmp_path, APPIMAGE=str(tmp_path / "r.appimage"), APPDIR=str(appdir))
    assert register_file_type(env, ran.append)
    home = tmp_path / "home"
    assert (home / "mime" / "packages" / MIME_FILE).read_text() == "<mime-info/>"
    icon = home / "icons" / "hicolor" / "512x512" / "mimetypes" / MIME_ICON
    assert icon.read_bytes() == b"512x512"
    if shutil.which("update-mime-database"):  # refreshed only where the tool exists
        assert ["update-mime-database", str(home / "mime")] in [list(c) for c in ran]
    ran.clear()
    assert not register_file_type(env, ran.append) and not ran  # unchanged: nothing to do
    (share / "mime" / "packages" / MIME_FILE).write_text("<mime-info>new</mime-info>")
    assert register_file_type(env, ran.append)  # a newer AppImage: updated
    assert not register_file_type(_env(tmp_path, APPIMAGE="x", APPDIR=str(tmp_path / "none")))


def test_a_stale_gtk_icon_cache_is_refreshed(tmp_path: Path) -> None:
    """User report on PR #12: a GTK icon cache in the user's hicolor folder, made before
    the icons were copied, hid them (files showed a generic icon). It is rebuilt, or the
    folder is marked changed, at start-up even when the icons themselves are unchanged."""
    import os

    appdir = tmp_path / "AppDir"
    share = appdir / "usr" / "share"
    (share / "mime" / "packages").mkdir(parents=True)
    (share / "mime" / "packages" / MIME_FILE).write_text("<mime-info/>")
    icon = share / "icons" / "hicolor" / "16x16" / "mimetypes" / MIME_ICON
    icon.parent.mkdir(parents=True)
    icon.write_bytes(b"png")
    env = _env(tmp_path, APPIMAGE=str(tmp_path / "r.appimage"), APPDIR=str(appdir))
    ran: list[Sequence[str]] = []
    assert register_file_type(env, ran.append)  # the first start copies the icons
    theme = tmp_path / "home" / "icons" / "hicolor"
    cache = theme / "icon-theme.cache"
    cache.write_bytes(b"old")
    os.utime(cache, (1, 1))  # made long before the icons
    os.utime(theme, (1, 1))
    ran.clear()
    assert register_file_type(env, ran.append)  # icons unchanged, but the cache is stale
    if shutil.which("gtk-update-icon-cache") or shutil.which("gtk4-update-icon-cache"):
        assert any("--force" in c and str(theme) in c for c in ran)
    assert theme.stat().st_mtime > 1  # the runner here builds nothing: the folder is marked
    os.utime(cache)  # a cache built after the icons
    assert not register_file_type(env, ran.append)  # nothing to do
