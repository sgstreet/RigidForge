"""Sample projects shipped with RigidForge (M4 task 6).

``hexapod-leg.rforge`` is the hexapod leg built by ``rigidforge.testing.hexapod_leg`` from
``tests/data/hexapod-leg`` (the user's CAD, shipped with their agreement): four links, three
XL330 servos and three joints. Rebuild it with ``scripts/make_sample.py`` when the builder or
the schema changes; ``tests/app/test_app_samples.py`` fails while it is out of date.

The package's own folder may be read-only (an installed ``.deb``, an AppImage, a Flatpak),
so the GUI copies a sample somewhere writable before opening it
(``rigidforge.app.files.ProjectFiles.open_sample``).
"""

from pathlib import Path

from rigidforge.app.places import documents_folder

SAMPLES = Path(__file__).parent
HEXAPOD_LEG = SAMPLES / "hexapod-leg.rforge"


def copy_folder() -> Path:
    """Where Help > Open Sample Project puts its copy: the documents folder (``~/Documents``)
    if there is one, else the home folder (PR #11 review)."""
    return documents_folder()
