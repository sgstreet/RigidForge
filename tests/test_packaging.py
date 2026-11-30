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


def test_appimage_carries_update_information_for_the_release_s_zsync() -> None:
    """Issue #7: linuxdeploy's AppImage plugin embeds the update information and writes the
    .zsync file; package.sh copies it to dist/, and the release uploads it beside the
    AppImage, under a name the update information's pattern matches."""
    import fnmatch

    appimage = PYPROJECT["tool"]["briefcase"]["app"]["rigidforge"]["linux"]["appimage"]
    extra = appimage["dockerfile_extra_content"]
    line = next(x for x in extra.splitlines() if x.startswith("ENV LDAI_UPDATE_INFORMATION="))
    info = line.split("=", 1)[1].strip('"')
    kind, owner, repo, tag, pattern = info.split("|")
    assert (kind, owner, repo, tag) == ("gh-releases-zsync", "sgstreet", "RigidForge", "latest")
    version = PYPROJECT["project"]["version"]
    zsync = f"RigidForge-{version}-x86_64.AppImage.zsync"  # Briefcase's binary name + .zsync
    assert fnmatch.fnmatch(zsync, pattern)
    script = (ROOT / "scripts" / "package.sh").read_text()
    copied = "RigidForge-$VERSION-*.AppImage.zsync"  # any architecture (review of PR #12)
    assert copied in script and fnmatch.fnmatch(zsync, copied.replace("$VERSION", version))
    release = (ROOT / ".github" / "workflows" / "release.yml").read_text()
    assert "dist/*.AppImage.zsync" in release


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
    assert granted == {
        "socket=wayland",
        "socket=fallback-x11",
        "filesystem=home",
        "filesystem=/media",
        "filesystem=/run/media",
        "filesystem=/mnt",
    }
    assert flatpak["finish_arg"]["nosocket=wayland"] is False
    assert flatpak["finish_arg"]["share=network"] is False


def _release_notes():  # type: ignore[no-untyped-def]
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "release_notes", ROOT / "scripts" / "release_notes.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_release_notes_come_from_the_changelog() -> None:
    """M4 task 6: the release workflow takes the GitHub release text from CHANGELOG.md, and
    fails without a section for the version being released."""
    release_notes = _release_notes()
    text = (
        "# Changelog\n\n## Unreleased\n\n- next\n\n"
        "## 1.2.0 (2026-12-01)\n\nBody.\n\n## 1.1.0\n\nOld.\n"
    )
    assert release_notes.notes("1.2.0", text) == "Body.\n"
    assert release_notes.notes("1.1.0", text) == "Old.\n"
    with pytest.raises(SystemExit):
        release_notes.notes("1.2", text)  # 1.2 is not 1.2.0
    version = PYPROJECT["project"]["version"]
    changelog = (ROOT / "CHANGELOG.md").read_text()
    assert "Install" in release_notes.notes(version, changelog)  # this version has notes


def test_the_workflows_run_the_checks_and_build_every_package() -> None:
    """CI runs the four checks; a v* tag runs them again, builds the three packages and
    drafts the release (the user publishes it)."""
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    checks = (ROOT / "scripts" / "ci-checks.sh").read_text()
    release = (ROOT / ".github" / "workflows" / "release.yml").read_text()
    assert "bash scripts/ci-checks.sh" in ci and "container: ubuntu:26.04" in ci
    for command in ("ruff check", "ruff format --check", "pyright", "pytest"):
        assert f"uv run {command}" in checks
    assert "workflow_call:" in ci
    assert 'tags: ["v*"]' in release
    assert "uses: ./.github/workflows/ci.yml" in release
    assert "format: [deb, appimage, flatpak]" in release
    assert "scripts/package.sh ${{ matrix.format }}" in release
    assert "--draft" in release and "scripts/release_notes.py" in release
    assert "apt-get install -y flatpak flatpak-builder" in release


def test_user_docs_name_the_deb_as_github_serves_it() -> None:
    """GitHub turns the ~ in an uploaded file name into a dot (found with v0.5.0), so the
    install commands users copy must use the dotted name."""
    for doc in ("README.md", "CHANGELOG.md", "doc/user-guide.md"):
        text = (ROOT / doc).read_text()
        assert "~ubuntu-resolute" not in text, doc
    version = PYPROJECT["project"]["version"]
    assert f"rigidforge_{version}-1.ubuntu-resolute_amd64.deb" in (ROOT / "README.md").read_text()


def test_the_project_file_type_matches_the_container() -> None:
    """The shared-mime-info file (issue #9) names the container's MIME type, matches its
    magic (the "mimetype" entry at byte 30), and package.sh installs it with the icon and
    the desktop entry's MimeType= for the .deb and the Flatpak."""
    from xml.etree import ElementTree

    from rigidforge.core.container import MIME_TYPE, MIMETYPE_ENTRY

    DESKTOP_FILE = "io.github.sgstreet.rigidforge"  # as ui.branding, which needs Qt

    path = ROOT / "packaging" / f"{DESKTOP_FILE}.xml"
    ns = {"m": "http://www.freedesktop.org/standards/shared-mime-info"}
    kind = ElementTree.parse(path).getroot().find("m:mime-type", ns)
    assert kind is not None and kind.get("type") == MIME_TYPE
    match = kind.find("m:magic/m:match", ns)
    assert match is not None
    assert (match.get("offset"), match.get("value")) == ("30", MIMETYPE_ENTRY + MIME_TYPE)
    glob = kind.find("m:glob", ns)
    assert glob is not None and glob.get("pattern") == "*.rforge"
    icon = kind.find("m:icon", ns)
    assert icon is not None and (icon.get("name") or "").startswith(DESKTOP_FILE)
    script = (ROOT / "scripts" / "package.sh").read_text()
    assert f'MIME_TYPE="{MIME_TYPE}"' in script and f'APP_ID="{DESKTOP_FILE}"' in script
    assert script.count("document_type ") >= 2  # the .deb and the Flatpak
    assert "flatpak_document_type" in script
