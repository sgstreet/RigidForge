"""Shared pytest setup: skip environment-dependent tests cleanly instead of failing."""

import importlib.util
import os
import shutil

import pytest

# Qt widget tests run headless; a developer can override this to watch them.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["QT_API"] = "pyside6"


def missing_requirements() -> dict[str, str | None]:
    """Map each environment marker to a skip reason, or None when its requirement is present."""
    return {
        "gui": None if importlib.util.find_spec("PySide6") else "PySide6 is not installed",
        "gazebo": None if shutil.which("gz") else "the gz CLI is not on PATH",
        "isaac": None
        if os.environ.get("ISAAC_PATH") or importlib.util.find_spec("isaacsim")
        else "Isaac Sim is not available (set ISAAC_PATH)",
    }


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    reasons = missing_requirements()
    for item in items:
        for marker, reason in reasons.items():
            if reason is not None and marker in item.keywords:
                item.add_marker(pytest.mark.skip(reason=reason))


@pytest.fixture(autouse=True)
def _own_cache_key(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The geometry cache signs entries with a key in the user's cache directory, and
    single-file projects keep extracted assets, caches, locks and workspaces in XDG folders
    (issue #9), and the AppImage's file type lives in the user's data folder (PR #12):
    tests get their own, never the user's ``~/.cache``, ``~/.local/state`` or
    ``~/.local/share``."""
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path_factory.mktemp("xdg-cache")))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path_factory.mktemp("xdg-state")))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path_factory.mktemp("xdg-data")))
