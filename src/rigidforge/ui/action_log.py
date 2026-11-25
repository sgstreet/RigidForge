"""The action log: what the user did, in order, for diagnosing reports.

Everything goes to the ``rigidforge.actions`` logger: each undoable edit with a summary of
what it changed (``core.model_diff``), undo and redo, selections, joint and joint origin
picks with their frames, and the joint dialog's choices. ``rforge-gui`` attaches a file
handler (``start_session_log``), so a session is kept in
``$XDG_STATE_HOME/rigidforge/actions.log`` (default ``~/.local/state/rigidforge``), rotated
at 1 MB with three old files. Tests and scripts that never call it log nowhere.

The file holds model names and numbers, never file contents. It stays on this machine.
"""

import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

from rigidforge import __version__

LOGGER_NAME = "rigidforge.actions"
log = logging.getLogger(LOGGER_NAME)


def default_log_path() -> Path:
    state = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(state) / "rigidforge" / "actions.log"


def start_session_log(path: Path | None = None) -> Path:
    """Append this session's actions to ``path`` (default ``default_log_path()``)."""
    path = path or default_log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.propagate = False
    log.info("=== session start, RigidForge %s ===", __version__)
    return path


def action(message: str, *details: str) -> None:
    """One action, with optional indented detail lines."""
    log.info("%s", "\n".join([message, *(f"    {d}" for d in details)]))
