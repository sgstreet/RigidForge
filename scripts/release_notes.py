"""Print one version's release notes from CHANGELOG.md (M4 task 6).

    python scripts/release_notes.py 0.5.0 > notes.md

The release workflow (.github/workflows/release.yml) uses it for the GitHub release text:
the section under ``## <version>`` (the heading itself left out), up to the next ``## ``.
Fails if the changelog has no such section, so a release cannot go out without notes.
"""

import re
import sys
from pathlib import Path

CHANGELOG = Path(__file__).resolve().parent.parent / "CHANGELOG.md"


def notes(version: str, text: str) -> str:
    """The body of the ``## <version>`` section of ``text`` (a heading may add a date)."""
    heading = re.compile(rf"^## {re.escape(version)}(\s|$)")
    lines = text.splitlines()
    for start, line in enumerate(lines):
        if heading.match(line):
            end = next(
                (i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")),
                len(lines),
            )
            body = "\n".join(lines[start + 1 : end]).strip()
            if body:
                return body + "\n"
    raise SystemExit(f"CHANGELOG.md has no notes for version {version}")


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: release_notes.py VERSION")
    sys.stdout.write(notes(sys.argv[1], CHANGELOG.read_text(encoding="utf-8")))


if __name__ == "__main__":
    main()
