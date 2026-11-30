"""Where RigidForge puts new projects by default (PR #11 review).

New single-file projects and the sample's copy go to the user's documents folder when there
is one: the XDG ``XDG_DOCUMENTS_DIR`` (``~/.config/user-dirs.dirs``, which a localised
desktop may set to another name), else ``~/Documents``, else the home folder.
"""

import os
import re
from pathlib import Path

_DOCUMENTS = re.compile(r'^\s*XDG_DOCUMENTS_DIR\s*=\s*"(.*)"\s*$')


def _xdg_documents() -> Path | None:
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    try:
        lines = (config / "user-dirs.dirs").read_text().splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    for line in lines:
        match = _DOCUMENTS.match(line)
        if match:
            value = match.group(1).replace("$HOME", str(Path.home()))
            path = Path(value)
            # xdg-user-dirs sets an unused folder to $HOME itself
            return path if path.is_absolute() and path != Path.home() else None
    return None


def documents_folder() -> Path:
    """The documents folder if it exists, else the home folder."""
    for candidate in (_xdg_documents(), Path.home() / "Documents"):
        if candidate is not None and candidate.is_dir():
            return candidate
    return Path.home()
