"""``rforge-gui`` entry point."""

import argparse
import contextlib
import os
import signal
import socket
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from PySide6.QtCore import QObject, QSocketNotifier, QTimer
from PySide6.QtWidgets import QApplication

from rigidforge import __version__
from rigidforge.app.action_log import start_session_log
from rigidforge.app.desktop import sync_file_type
from rigidforge.ui.branding import (
    finish_splash,
    set_desktop_file_name,
    set_identity,
    show_splash,
    splash_message,
)
from rigidforge.ui.main_window import APP_NAME, MainWindow
from rigidforge.ui.settings import load_settings
from rigidforge.ui.style import apply_style, install_logging_rules


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rforge-gui", description="RigidForge GUI.")
    parser.add_argument(
        "project",
        nargs="?",
        type=Path,
        help="a *.rforge project file or folder (an empty folder starts a new project in it)",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


PLATFORM_THEME = "xdgdesktopportal"
"""Qt platform theme for file dialogs and desktop settings: the XDG desktop portal, so
dialogs are the desktop's own chooser in its own process. Without it Qt picks its GTK3
theme on GNOME, whose in-process GTK3 file chooser misbehaves under Wayland (its path bar
arrows and breadcrumbs did not work; user report 2026-11-25). ``QT_QPA_PLATFORMTHEME`` in
the environment still wins."""


class SignalBridge(QObject):
    """Ctrl+C (SIGINT) and SIGTERM close the window quietly (M2 task 24).

    Qt's event loop runs in C++, so Python only runs a signal handler when Python code
    next runs. ``signal.set_wakeup_fd`` makes the interpreter write a byte to a socket
    when a signal arrives, and a ``QSocketNotifier`` on the other end wakes the event loop,
    which lets the handler run at once. The first signal asks ``on_signal`` to close
    (``MainWindow.quit_quietly``); a second one, if closing hangs, calls ``force_exit``.
    """

    def __init__(
        self,
        on_signal: Callable[[str], object],
        force_exit: Callable[[int], object] = os._exit,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.on_signal = on_signal
        self.force_exit = force_exit
        self.received = 0
        self._reader, self._writer = socket.socketpair()
        self._reader.setblocking(False)
        self._writer.setblocking(False)
        self._previous_fd = signal.set_wakeup_fd(self._writer.fileno())
        self._notifier = QSocketNotifier(self._reader.fileno(), QSocketNotifier.Type.Read, self)
        self._notifier.activated.connect(self._drain)
        self._previous = {
            sig: signal.signal(sig, self._handle) for sig in (signal.SIGINT, signal.SIGTERM)
        }

    def _drain(self) -> None:
        with contextlib.suppress(OSError):
            while self._reader.recv(64):
                pass

    def _handle(self, signum: int, _frame: object) -> None:
        self.received += 1
        if self.received > 1:
            self.force_exit(128 + signum)
            return
        name = "Ctrl+C" if signum == signal.SIGINT else signal.Signals(signum).name
        QTimer.singleShot(0, lambda: self.on_signal(name))

    def restore(self) -> None:
        """Put back the previous handlers and wakeup fd (tests)."""
        for sig, handler in self._previous.items():
            signal.signal(sig, handler)
        signal.set_wakeup_fd(self._previous_fd)
        self._notifier.setEnabled(False)
        self._reader.close()
        self._writer.close()


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(sys.argv[1:] if argv is None else argv)
    project: Path | None = args.project
    if project is not None and not project.exists():
        _parser().error(f"not a project file or folder: {project}")
    os.environ.setdefault("QT_QPA_PLATFORMTHEME", PLATFORM_THEME)  # before QApplication
    install_logging_rules()
    with contextlib.suppress(OSError, ValueError, subprocess.SubprocessError):
        sync_file_type(os.environ)  # an AppImage's .rforge type: registered, or removed once gone
    set_desktop_file_name()  # before QApplication: the portal registers the app ID then
    existing = QApplication.instance()
    app = existing if isinstance(existing, QApplication) else QApplication([sys.argv[0]])
    apply_style(app)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    set_identity(app)
    settings = load_settings()
    if settings.splash:
        show_splash(app)
        splash_message("Building the window")
    log_path = start_session_log()
    window = MainWindow(project.resolve() if project is not None else None)
    window.log(f"Action log: {log_path}")
    finish_splash(window, settings.splash_seconds)
    bridge = SignalBridge(window.quit_quietly, parent=window)
    try:
        return app.exec()
    finally:
        bridge.received = 1  # a late signal while tearing down exits at once


if __name__ == "__main__":
    sys.exit(main())
