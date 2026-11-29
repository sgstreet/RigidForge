"""Rebuild the shipped sample project (M4 task 6).

    uv run python scripts/make_sample.py

Builds the hexapod leg (``rigidforge.testing.hexapod_leg``) from ``tests/data/hexapod-leg``
into ``src/rigidforge/samples/hexapod-leg.rforge``, replacing it. Run it when the builder or
the project schema changes; ``tests/app/test_app_samples.py`` fails until you do.
"""

import shutil
import tempfile
from pathlib import Path

from rigidforge.samples import HEXAPOD_LEG
from rigidforge.testing.hexapod_leg import build_leg


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        built = build_leg(Path(tmp) / HEXAPOD_LEG.name).project
        shutil.rmtree(HEXAPOD_LEG, ignore_errors=True)
        shutil.copytree(built, HEXAPOD_LEG, ignore=shutil.ignore_patterns("cache", "*.bak"))
    # readable by everyone, whatever the umask: packages install it as it is here
    for path in [HEXAPOD_LEG, *HEXAPOD_LEG.rglob("*")]:
        path.chmod(0o755 if path.is_dir() else 0o644)
    print(f"wrote {HEXAPOD_LEG}")


if __name__ == "__main__":
    main()
