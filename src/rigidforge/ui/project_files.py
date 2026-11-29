"""File menu behaviour for the Qt GUI: ``app.files.ProjectFiles`` with an autosave timer.

All the rules (open, save, save as, recovery, closing) are in ``rigidforge.app.files``; this
adds the ``QTimer`` that writes the recovery file every ``AUTOSAVE_MS`` (Edit > Settings
changes the interval) and the per-user folder for untitled projects' recovery files.
"""

from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QTimer

from rigidforge.app.files import (
    AUTOSAVE_MS,
    CANCEL,
    DISCARD,
    DONT_SAVE,
    OK,
    OPEN_ANYWAY,
    OVERWRITE,
    READ_ONLY,
    RECOVER,
    SAVE,
)
from rigidforge.app.files import ProjectFiles as FilesBase
from rigidforge.ui.settings import settings_store

if TYPE_CHECKING:
    from rigidforge.ui.main_window import MainWindow

__all__ = [
    "CANCEL",
    "DISCARD",
    "DONT_SAVE",
    "OK",
    "OPEN_ANYWAY",
    "OVERWRITE",
    "READ_ONLY",
    "RECOVER",
    "SAVE",
    "ProjectFiles",
]


def untitled_recovery_folder() -> Path:
    """``recovery/`` beside the settings file (``~/.config/RigidForge/recovery``): where an
    untitled project's unsaved edits are autosaved (M4 task 5). Tests redirect the settings
    folder, so they never touch the user's."""
    return Path(settings_store().fileName()).parent / "recovery"


class ProjectFiles(FilesBase):
    def __init__(self, window: "MainWindow") -> None:
        super().__init__(window.document, window, untitled_recovery_folder())
        self.timer = QTimer(window)
        self.timer.setInterval(AUTOSAVE_MS)
        self.timer.timeout.connect(self.autosave)
        self.timer.start()

    def set_autosave_interval(self, seconds: int) -> None:
        """Autosave the recovery file every ``seconds`` (0: never; Edit > Settings)."""
        if seconds <= 0:
            self.timer.stop()
        else:
            self.timer.setInterval(seconds * 1000)
            self.timer.start()
