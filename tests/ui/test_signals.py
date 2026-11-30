"""Ctrl+C and SIGTERM close the GUI quietly (M2 task 24)."""

import os
import signal
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from pytestqt.qtbot import QtBot

from rigidforge.core import edits
from rigidforge.core.recovery import LOCK_FILE, RECOVERY_FILE
from rigidforge.ui.app import SignalBridge
from rigidforge.ui.main_window import MainWindow

pytestmark = pytest.mark.gui


def test_first_signal_asks_to_close_and_a_second_exits(qtbot: QtBot) -> None:
    asked: list[str] = []
    exits: list[int] = []
    bridge = SignalBridge(asked.append, exits.append)
    try:
        os.kill(os.getpid(), signal.SIGINT)
        qtbot.waitUntil(lambda: asked == ["Ctrl+C"], timeout=2000)
        os.kill(os.getpid(), signal.SIGTERM)
        qtbot.waitUntil(lambda: exits == [128 + signal.SIGTERM], timeout=2000)
        assert asked == ["Ctrl+C"]
    finally:
        bridge.restore()
    assert signal.getsignal(signal.SIGINT) is not bridge._handle


def test_quit_quietly_keeps_edits_for_recovery_without_asking(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    project = tmp_path / "walker.rforge"
    window.document.execute("add", lambda m: edits.add_link(m, "base"))
    assert window.files.save_as(project, folder=True)  # the lock is checked inside it
    window.document.execute("add", lambda m: edits.add_link(m, "arm"))  # unsaved
    asked: list[str] = []
    monkeypatch.setattr(MainWindow, "ask", lambda self, title, text, choices: asked.append(title))
    assert (project / LOCK_FILE).is_file()
    window.quit_quietly("Ctrl+C")
    assert asked == []  # no dialog
    assert (project / RECOVERY_FILE).is_file() and not (project / LOCK_FILE).exists()
    assert not window.isVisible()


def test_ctrl_c_in_the_terminal_closes_a_running_gui(tmp_path: Path) -> None:
    """A real process gets SIGINT on its whole process group, as a terminal sends it, with
    a worker process busy on a job; the GUI closes cleanly and stops it."""
    project = tmp_path / "walker.rforge"
    script = tmp_path / "run_gui.py"
    script.write_text(
        textwrap.dedent(
            f"""
            import sys
            from pathlib import Path

            from PySide6.QtCore import QTimer
            from PySide6.QtWidgets import QApplication

            from rigidforge.core import edits
            from rigidforge.ui.app import SignalBridge
            from rigidforge.ui.main_window import MainWindow

            if __name__ == "__main__":  # spawned workers re-import this file
                app = QApplication([])
                window = MainWindow()
                window.document.execute("add", lambda m: edits.add_link(m, "base"))
                window.files.save_as(Path({str(project)!r}), folder=True)
                window.document.execute("add", lambda m: edits.add_link(m, "arm"))
                window.show()
                bridge = SignalBridge(window.quit_quietly, parent=window)
                from rigidforge.testing.jobs import sleep_job

                started = []
                window.worker.progress.connect(lambda *a: started.append(a))
                window.worker.submit(sleep_job, 60.0, 600)  # a busy worker process
                def ready():
                    if started:
                        print("READY", flush=True)
                    else:
                        QTimer.singleShot(50, ready)
                QTimer.singleShot(0, ready)
                sys.exit(app.exec())
            """
        )
    )
    env = {
        **os.environ,
        "QT_QPA_PLATFORM": "offscreen",
        "XDG_CONFIG_HOME": str(tmp_path / "config"),  # never the user's settings
        "XDG_STATE_HOME": str(tmp_path / "state"),
    }
    process = subprocess.Popen(
        [sys.executable, str(script)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
        start_new_session=True,  # its own process group, like a terminal job
    )
    try:
        assert process.stdout is not None
        line = process.stdout.readline()
        assert line.strip() == "READY", process.stderr.read() if process.stderr else ""
        os.killpg(process.pid, signal.SIGINT)
        _out, err = process.communicate(timeout=30)
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
    assert process.returncode == 0, err
    assert "Ctrl+C, closing; unsaved edits kept for recovery" in err
    assert "KeyboardInterrupt" not in err
    assert (project / RECOVERY_FILE).is_file() and not (project / LOCK_FILE).exists()


def test_worker_processes_ignore_ctrl_c() -> None:
    """They share the terminal's process group; the GUI stops them itself."""
    from rigidforge.jobs import init_worker

    previous = signal.getsignal(signal.SIGINT)
    try:
        init_worker(None)
        assert signal.getsignal(signal.SIGINT) is signal.SIG_IGN
    finally:
        signal.signal(signal.SIGINT, previous)
