"""GUI test setup: no modal dialog may block a headless run.

``MainWindow.ask`` is replaced for every test by an answer that never saves or overwrites:
"Don't Save" when offered (so closing a window with edits at teardown just closes), else
the last choice (Cancel or OK). Tests that need another answer set ``window.ask``.
"""

from collections.abc import Sequence

import pytest


def decline(title: str, text: str, choices: Sequence[str]) -> str:
    return "Don't Save" if "Don't Save" in choices else choices[-1]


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
    monkeypatch.setattr(MainWindow, "choose_save_path", lambda self, title: None)
