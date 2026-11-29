"""The Briefcase packaging settings (M4 task 2): they must follow ``[project]``.

Building the packages needs Briefcase and Docker (``scripts/package.sh``); these checks
catch the settings drifting from the project's own metadata without building anything.
"""

import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

import rigidforge

ROOT = Path(__file__).parent.parent
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text())


def test_briefcase_requires_follow_the_project_dependencies() -> None:
    project = PYPROJECT["project"]
    app = PYPROJECT["tool"]["briefcase"]["app"]["rigidforge"]
    assert app["requires"] == project["dependencies"] + project["optional-dependencies"]["gui"]
    assert PYPROJECT["tool"]["briefcase"]["version"] == project["version"]
    assert rigidforge.__version__ == project["version"]


def test_packaging_files_exist() -> None:
    assert (ROOT / "CHANGELOG.md").is_file()  # briefcase package refuses to run without it
    assert os.access(ROOT / "scripts" / "package.sh", os.X_OK)
    main = (ROOT / "src" / "rigidforge" / "__main__.py").read_text()
    assert 'if __name__ == "__main__":' in main  # spawned workers re-import __main__


def _plugin_path(env: dict[str, str]) -> str:
    code = "import os, rigidforge; print(os.environ.get('PXR_PLUGINPATH_NAME', ''))"
    done = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


def test_usd_plugin_path_is_set_only_inside_an_appimage(tmp_path: Path) -> None:
    pytest.importorskip("pxr")
    base = {k: v for k, v in os.environ.items() if k not in ("APPDIR", "PXR_PLUGINPATH_NAME")}
    assert _plugin_path(base) == ""
    found = Path(_plugin_path({**base, "APPDIR": str(tmp_path)}))
    assert found.name == "pluginfo" and found.is_dir()
    mine = {**base, "APPDIR": str(tmp_path), "PXR_PLUGINPATH_NAME": "/custom"}
    assert _plugin_path(mine) == "/custom"  # the user's own setting is kept


def test_appimage_leaves_glib_to_the_desktop() -> None:
    appimage = PYPROJECT["tool"]["briefcase"]["app"]["rigidforge"]["linux"]["appimage"]
    extra = appimage["dockerfile_extra_content"]
    assert "LINUXDEPLOY_EXCLUDED_LIBRARIES" in extra
    for lib in ("glib", "gobject", "gio", "gmodule", "gthread"):
        assert f"lib{lib}-2.0.so*" in extra


def test_briefcase_finds_an_icon_for_every_linux_size() -> None:
    icon = PYPROJECT["tool"]["briefcase"]["app"]["rigidforge"]["icon"]
    for size in (16, 32, 64, 128, 256, 512):  # Briefcase's Linux sizes (hicolor)
        assert (ROOT / f"{icon}-{size}.png").is_file()


def test_flatpak_settings_follow_the_user_s_choices() -> None:
    """M4 task 8 (2026-11-29): freedesktop runtime, Wayland with an X11 fallback, the GPU,
    the home folder, and nothing else from Briefcase's defaults (no network, no sound)."""
    flatpak = PYPROJECT["tool"]["briefcase"]["app"]["rigidforge"]["linux"]["flatpak"]
    assert flatpak["flatpak_runtime"] == "org.freedesktop.Platform"
    assert flatpak["flatpak_sdk"] == "org.freedesktop.Sdk"
    granted = {k for k, v in flatpak["finish_arg"].items() if v}
    assert granted == {"socket=wayland", "socket=fallback-x11", "filesystem=home"}
    assert flatpak["finish_arg"]["nosocket=wayland"] is False
    assert flatpak["finish_arg"]["share=network"] is False
