"""The app's desktop entry and an AppImage's .rforge file type (PR #12; issue #6), without
Qt."""

import json
import os
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from rigidforge.app.desktop import (
    APP_ID,
    MIME_FILE,
    MIME_ICON,
    appimage_entry,
    desktop_entry_id,
    file_type_registered,
    marker_path,
    register_file_type,
    remove_file_type,
    sync_file_type,
)


class Runs:
    """A runner that records each command and succeeds (``ok``) or fails."""

    def __init__(self, ok: bool = True) -> None:
        self.ok = ok
        self.commands: list[list[str]] = []

    def __call__(self, command: Sequence[str]) -> bool:
        self.commands.append(list(command))
        return self.ok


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
    _entry(tmp_path / "system" / "applications", APP_ID, "[Desktop Entry]\nExec=/usr/bin/x\n")
    # the .deb's entry runs another install: an AppImage never takes it (review of PR #12)
    assert desktop_entry_id({**env, "APPIMAGE": str(appimage)}) == "rigidforge"
    assert desktop_entry_id(env) == APP_ID  # the .deb itself, or the source tree beside it
    (apps / "rigidforge.desktop").unlink()
    assert desktop_entry_id({**env, "APPIMAGE": str(appimage)}) is None
    # an entry in a system data folder (AppImageLauncher, system-wide) is found too
    _entry(
        tmp_path / "system" / "applications",
        "appimagekit-rf",
        f"[Desktop Entry]\nExec={appimage}\n",
    )
    assert desktop_entry_id({**env, "APPIMAGE": str(appimage)}) == "appimagekit-rf"


def _appdir(tmp_path: Path, mime: str = "<mime-info/>") -> Path:
    share = tmp_path / "AppDir" / "usr" / "share"
    (share / "mime" / "packages").mkdir(parents=True, exist_ok=True)
    (share / "mime" / "packages" / MIME_FILE).write_text(mime)
    for size in ("16x16", "512x512"):
        icon = share / "icons" / "hicolor" / size / "mimetypes" / MIME_ICON
        icon.parent.mkdir(parents=True, exist_ok=True)
        icon.write_bytes(size.encode())
    return tmp_path / "AppDir"


def _integrated(tmp_path: Path) -> tuple[dict[str, str], Path]:
    """An AppImage Gear Lever has put in the applications menu."""
    appimage = tmp_path / "AppImages" / "rigidforge.appimage"
    appimage.parent.mkdir(parents=True, exist_ok=True)
    appimage.write_bytes(b"ELF")
    _entry(
        tmp_path / "home" / "applications",
        "rigidforge",
        f"[Desktop Entry]\nExec=env DESKTOPINTEGRATION=1 {appimage} %F\n",
    )
    env = _env(tmp_path, APPIMAGE=str(appimage), APPDIR=str(_appdir(tmp_path)))
    return env, appimage


def test_an_appimage_in_the_menu_registers_its_file_type(tmp_path: Path) -> None:
    ran = Runs()
    assert not register_file_type(_env(tmp_path), ran)  # not an AppImage
    only_run = _env(tmp_path, APPIMAGE=str(tmp_path / "x.appimage"), APPDIR=str(_appdir(tmp_path)))
    assert not register_file_type(only_run, ran)  # not in the menu: leaves nothing
    assert not file_type_registered(only_run)
    env, appimage = _integrated(tmp_path)
    assert sync_file_type(env, ran) == "registered"
    home = tmp_path / "home"
    assert (home / "mime" / "packages" / MIME_FILE).read_text() == "<mime-info/>"
    icon = home / "icons" / "hicolor" / "512x512" / "mimetypes" / MIME_ICON
    assert icon.read_bytes() == b"512x512"
    assert str(appimage.resolve()) in marker_path(env).read_text()
    if shutil.which("update-mime-database"):  # refreshed only where the tool exists
        assert ["update-mime-database", str(home / "mime")] in ran.commands
    ran.commands.clear()
    assert sync_file_type(env, ran) is None and not ran.commands  # unchanged: nothing to do
    _appdir(tmp_path, "<mime-info>new</mime-info>")
    assert register_file_type(env, ran)  # a newer AppImage: updated


def test_the_file_type_goes_once_its_appimage_is_removed(tmp_path: Path) -> None:
    """User request on PR #12: Gear Lever removes the AppImage and its menu entry and runs
    nothing of ours, so the next start of any RigidForge removes the file type."""
    env, appimage = _integrated(tmp_path)
    assert sync_file_type(env) == "registered"
    other = _env(tmp_path)  # a later start of the .deb or the source tree
    assert sync_file_type(other) is None  # the AppImage is still in the menu: kept
    (tmp_path / "home" / "applications" / "rigidforge.desktop").unlink()  # Gear Lever: removed
    ran = Runs()
    assert sync_file_type(other, ran) == "removed"
    assert not file_type_registered(other) and not marker_path(other).exists()
    assert sync_file_type(other) is None  # nothing left

    env, appimage = _integrated(tmp_path)
    assert sync_file_type(env) == "registered"
    appimage.unlink()  # the file gone, the entry left behind
    assert sync_file_type(other) == "removed"
    # files from before the marker existed, with no AppImage running: removed too
    stray = tmp_path / "home" / "mime" / "packages" / MIME_FILE
    stray.write_text("<mime-info/>")
    assert sync_file_type(other) == "removed" and not stray.exists()


def test_remove_now(tmp_path: Path) -> None:
    """Help > Remove .rforge File Type."""
    env, _appimage = _integrated(tmp_path)
    assert not remove_file_type(env)  # nothing yet
    assert sync_file_type(env) == "registered"
    assert remove_file_type(env) and not file_type_registered(env)
    assert sync_file_type(env) == "registered"  # back at the next start from the menu


def test_a_stale_gtk_icon_cache_is_refreshed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """User report on PR #12: a GTK icon cache in the user's hicolor folder, made before
    the icons were copied, hid them (files showed a generic icon). At start-up it is
    rebuilt, or, when the tool is missing, fails or raises, the folder is marked changed so
    GTK ignores it; then nothing more happens at later starts."""
    monkeypatch.setattr(
        shutil, "which", lambda name: f"/usr/bin/{name}" if "icon-cache" in name else None
    )
    env, _appimage = _integrated(tmp_path)
    assert register_file_type(env, Runs())  # the first start copies the icons
    theme = tmp_path / "home" / "icons" / "hicolor"
    cache = theme / "icon-theme.cache"

    def stale() -> None:
        cache.write_bytes(b"old")
        os.utime(cache, (2, 2))  # made long before the icons, and trusted by GTK
        os.utime(theme, (1, 1))

    stale()
    rebuilds = Runs()
    rebuilds.ok = True

    def rebuild(command: Sequence[str]) -> bool:
        os.utime(cache)  # what the tool does
        return rebuilds(command)

    assert register_file_type(env, rebuild)  # icons unchanged, but the cache is stale
    assert any("--force" in c and str(theme) in c for c in rebuilds.commands)
    assert theme.stat().st_mtime == 1  # rebuilt: the folder is left alone
    assert not register_file_type(env, rebuild)  # nothing to do

    for failing in (Runs(ok=False), _raises):
        stale()
        assert register_file_type(env, failing)
        assert theme.stat().st_mtime > 2  # marked: GTK now ignores the old cache
        assert not register_file_type(env, failing)  # settled: nothing more to do


def _raises(command: Sequence[str]) -> bool:
    raise subprocess.TimeoutExpired(command, 60)


def test_a_failed_database_refresh_is_retried(tmp_path: Path) -> None:
    """Review of PR #12: if refreshing the MIME database fails, a later start tries again
    though the files are unchanged."""
    env, _appimage = _integrated(tmp_path)
    failing = Runs(ok=False)
    assert register_file_type(env, failing)
    if not failing.commands:
        return  # no update-mime-database here: nothing to refresh
    retry = Runs()
    assert register_file_type(env, retry) and retry.commands  # tried again
    again = Runs()
    assert not register_file_type(env, again) and not again.commands  # done


def test_an_unreadable_record_keeps_the_file_type(tmp_path: Path) -> None:
    """Review of PR #12: a record that is there but cannot be read (half written, not UTF-8)
    is not taken as "no AppImage", so the file type stays; the AppImage rewrites it."""
    env, _appimage = _integrated(tmp_path)
    assert sync_file_type(env, Runs()) == "registered"
    other = _env(tmp_path)
    for junk in (b'{"appimage": "/x', b"\xff\xfe not utf-8"):
        marker_path(env).write_bytes(junk)
        assert sync_file_type(other, Runs()) is None and file_type_registered(other)
        assert register_file_type(env, Runs())  # its AppImage writes a whole record again
        assert json.loads(marker_path(env).read_text())["refreshed"] is True
