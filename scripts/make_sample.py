"""Rebuild the shipped sample project (M4 task 6; a single file since issue #9).

    uv run python scripts/make_sample.py

Builds the hexapod leg (``rigidforge.testing.hexapod_leg``) from ``tests/data/hexapod-leg``
into a temporary project folder and packs it into ``src/rigidforge/samples/hexapod-leg.rforge``,
replacing it. Run it when the builder or the project schema changes;
``tests/app/test_app_samples.py`` fails until you do.
"""

import shutil
import tempfile
from pathlib import Path

from rigidforge.core.container import write_container
from rigidforge.core.project import dumps_model
from rigidforge.core.store import FolderStore
from rigidforge.samples import HEXAPOD_LEG
from rigidforge.testing.hexapod_leg import build_leg


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        built = build_leg(Path(tmp) / HEXAPOD_LEG.name).project
        opened = FolderStore(built).open()
        if HEXAPOD_LEG.is_dir():  # the folder sample before issue #9
            shutil.rmtree(HEXAPOD_LEG)
        # written directly, not through FileStore.save, which would also make a state
        # folder (backup, path note) for the sample in this user's ~/.local/state
        write_container(HEXAPOD_LEG, dumps_model(opened.loaded.model), opened.asset_files)
    HEXAPOD_LEG.chmod(0o644)  # readable by everyone: packages install it as it is here
    print(f"wrote {HEXAPOD_LEG}")


if __name__ == "__main__":
    main()
