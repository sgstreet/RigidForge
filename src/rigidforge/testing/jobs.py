"""Small job functions for testing the worker service (importable by spawned workers)."""

import os
import time

from rigidforge.jobs import report_progress


def sleep_job(seconds: float, steps: int = 4) -> str:
    """Sleep in ``steps`` slices, reporting progress after each."""
    for i in range(steps):
        time.sleep(seconds / steps)
        report_progress("sleep", (i + 1) / steps)
    return f"slept {seconds}"


def echo_job(value: object) -> object:
    return value


def pid_job() -> int:
    return os.getpid()


def fail_job(message: str) -> None:
    raise ValueError(message)


def crash_job() -> None:
    """Kill the worker process abruptly, like a crash inside OCCT."""
    os._exit(3)
