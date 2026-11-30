"""GUI test setup: no modal dialog may block a headless run.

``MainWindow.ask`` is replaced for every test by an answer that never saves or overwrites:
"Don't Save" when offered (so closing a window with edits at teardown just closes), else
the last choice (Cancel or OK). Tests that need another answer set ``window.ask``. Each
test also gets a fresh settings file, so the user's own settings are never read or written.
"""

from collections.abc import Sequence

import pytest


def decline(title: str, text: str, choices: Sequence[str]) -> str:
    return "Don't Save" if "Don't Save" in choices else choices[-1]


@pytest.fixture(autouse=True)
def _own_settings_file(tmp_path_factory: pytest.TempPathFactory) -> None:
    """Every test reads and writes its own settings file, never the user's."""
    try:
        from PySide6.QtCore import QSettings
    except ImportError:
        return
    folder = tmp_path_factory.mktemp("config")
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(folder))


@pytest.fixture(autouse=True)
def _no_modal_dialogs(monkeypatch: pytest.MonkeyPatch) -> None:
    try:
        from rigidforge.ui.main_window import MainWindow
    except ImportError:  # no gui extra: the tests skip
        return
    monkeypatch.setattr(
        MainWindow, "ask", lambda self, title, text, choices: decline(title, text, choices)
    )
    monkeypatch.setattr(MainWindow, "choose_directory", lambda self, title: None)
    monkeypatch.setattr(MainWindow, "choose_settings", lambda self, settings: None)
    monkeypatch.setattr(MainWindow, "choose_save_path", lambda self, title, folder=False: None)
    monkeypatch.setattr(MainWindow, "choose_project_file", lambda self, title: None)
    monkeypatch.setattr(MainWindow, "choose_reimport_file", lambda self, start: None)
    monkeypatch.setattr(MainWindow, "choose_reimport", lambda self, plan: None)
