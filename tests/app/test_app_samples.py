"""The shipped sample project and Help > Open Sample Project (M4 task 6), headless."""

import json
from pathlib import Path

import pytest
from test_app_files_workers_settings import Host

from rigidforge.app.document import Document
from rigidforge.app.files import CANCEL, NEW_COPY, OPEN_COPY, ProjectFiles
from rigidforge.core.model import SCHEMA_VERSION
from rigidforge.core.project import load_project
from rigidforge.core.validation import validate
from rigidforge.pipeline import check_mjcf, check_usd, export_project
from rigidforge.samples import HEXAPOD_LEG, copy_folder
from rigidforge.testing.hexapod_leg import build_leg


def _summary(project: Path) -> dict[str, object]:
    model = load_project(project).model
    return {
        "links": sorted(lk.name for lk in model.links),
        "joints": sorted((j.name, j.type.value) for j in model.joints),
        "parts": sorted(p.name for p in model.parts),
        "assets": sorted(p.name for p in (project / "assets").iterdir()),
    }


def test_the_sample_is_current(tmp_path: Path) -> None:
    """The shipped sample matches a fresh build (``scripts/make_sample.py`` rebuilds it)."""
    data = json.loads((HEXAPOD_LEG / "project.json").read_text())
    assert data["schema_version"] == SCHEMA_VERSION, "rebuild: scripts/make_sample.py"
    fresh = build_leg(tmp_path / HEXAPOD_LEG.name).project
    assert _summary(HEXAPOD_LEG) == _summary(fresh), "rebuild: scripts/make_sample.py"
    assert not (HEXAPOD_LEG / "cache").exists() and not (HEXAPOD_LEG / "workspace.json").exists()
    # packages install it with these modes: every user must be able to read it (the .deb
    # shipped it owner-only before scripts/make_sample.py set them)
    for path in [HEXAPOD_LEG, *HEXAPOD_LEG.rglob("*")]:
        assert path.stat().st_mode & 0o444 == 0o444, path


def test_the_sample_validates_and_exports(tmp_path: Path) -> None:
    loaded = load_project(HEXAPOD_LEG)
    assert validate(loaded.model).ok
    out = tmp_path / "export"
    result = export_project(loaded.model, HEXAPOD_LEG, out, ("urdf", "mjcf", "sdf", "usd"))
    assert result.written
    assert check_mjcf(out / "hexapod-leg.xml") is None  # named after the project folder
    assert check_usd(out / "usd" / "hexapod-leg.usda") is None


def test_open_sample_copies_then_opens(tmp_path: Path) -> None:
    folder = tmp_path / "RigidForge"
    doc, host = Document(), Host()
    files = ProjectFiles(doc, host)
    opened = files.open_sample(HEXAPOD_LEG, folder)
    assert opened is not None and opened == folder / HEXAPOD_LEG.name
    assert doc.project_dir == opened
    assert len(doc.model.links) == 4 and host.asked == []
    files.close()
    # a copy is there: open it, make a new one, or cancel; never overwrite
    (opened / "note.txt").write_text("mine")
    host.answers = [OPEN_COPY]
    assert files.open_sample(HEXAPOD_LEG, folder) == opened
    assert (opened / "note.txt").read_text() == "mine"
    files.close()
    host.answers = [NEW_COPY]
    assert files.open_sample(HEXAPOD_LEG, folder) == folder / "hexapod-leg-2.rforge"
    files.close()
    host.answers = [CANCEL]
    assert files.open_sample(HEXAPOD_LEG, folder) is None
    assert host.asked == ["Sample Project"] * 3


def test_a_missing_sample_says_so(tmp_path: Path) -> None:
    host = Host()
    assert ProjectFiles(Document(), host).open_sample(tmp_path / "gone.rforge", tmp_path) is None
    assert host.asked == ["Sample Project"]


def test_copies_go_to_the_home_folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    assert copy_folder() == tmp_path / "RigidForge"
