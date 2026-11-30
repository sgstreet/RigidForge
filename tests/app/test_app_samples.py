"""The shipped sample project and Help > Open Sample Project (M4 task 6), headless."""

import json
from pathlib import Path

import pytest
from test_app_files_workers_settings import Host

from rigidforge.app.document import Document
from rigidforge.app.files import CANCEL, NEW_COPY, OPEN_COPY, ProjectFiles
from rigidforge.core.container import is_container, read_container
from rigidforge.core.model import SCHEMA_VERSION
from rigidforge.core.store import FileStore, FolderStore, ProjectStore
from rigidforge.core.validation import validate
from rigidforge.pipeline import ProjectAssets, check_mjcf, check_usd, export_project
from rigidforge.samples import HEXAPOD_LEG, copy_folder
from rigidforge.testing.hexapod_leg import build_leg


def _summary(store: ProjectStore) -> dict[str, object]:
    opened = store.open()
    model = opened.loaded.model
    return {
        "links": sorted(lk.name for lk in model.links),
        "joints": sorted((j.name, j.type.value) for j in model.joints),
        "parts": sorted(p.name for p in model.parts),
        "assets": sorted(opened.asset_files),
        "model": model.model_dump(mode="json", exclude={"parts", "links", "joints"}),
    }


def test_the_sample_is_current(tmp_path: Path) -> None:
    """The shipped sample matches a fresh build (``scripts/make_sample.py`` rebuilds it)."""
    assert is_container(HEXAPOD_LEG), "rebuild: scripts/make_sample.py (a single file now)"
    data = json.loads(read_container(HEXAPOD_LEG).project_json)
    assert data["schema_version"] == SCHEMA_VERSION, "rebuild: scripts/make_sample.py"
    fresh = FolderStore(build_leg(tmp_path / HEXAPOD_LEG.name).project)
    assert _summary(FileStore(HEXAPOD_LEG)) == _summary(fresh), "rebuild: scripts/make_sample.py"
    assert read_container(HEXAPOD_LEG).assets == tuple(sorted(_summary(fresh)["assets"]))  # type: ignore[arg-type]
    # packages install it with this mode: every user must be able to read it (the .deb
    # shipped it owner-only before scripts/make_sample.py set it)
    assert HEXAPOD_LEG.stat().st_mode & 0o444 == 0o444


def test_the_sample_validates_and_exports(tmp_path: Path) -> None:
    store = FileStore(HEXAPOD_LEG)
    opened = store.open()
    assert validate(opened.loaded.model).ok
    out = tmp_path / "export"
    assets = ProjectAssets(opened.asset_files)
    formats = ("urdf", "mjcf", "sdf", "usd")
    result = export_project(opened.loaded.model, assets, out, formats, name=store.name)
    assert result.written
    assert check_mjcf(out / "hexapod-leg.xml") is None  # named after the project
    assert check_usd(out / "usd" / "hexapod-leg.usda") is None


def test_open_sample_copies_then_opens(tmp_path: Path) -> None:
    folder = tmp_path / "RigidForge"
    doc, host = Document(), Host()
    files = ProjectFiles(doc, host)
    opened = files.open_sample(HEXAPOD_LEG, folder)
    assert opened is not None and opened == folder / HEXAPOD_LEG.name
    assert doc.store == FileStore(opened) and opened.is_file()
    assert len(doc.model.links) == 4 and host.asked == []
    files.close()
    # a copy is there: open it, make a new one, or cancel; never overwrite
    copy = FileStore(opened)
    mine = copy.open()
    renamed = mine.loaded.model.model_copy(update={"name": "mine"})
    copy.save(renamed, mine.asset_files)
    host.answers = [OPEN_COPY]
    assert files.open_sample(HEXAPOD_LEG, folder) == opened
    assert doc.model.name == "mine"
    files.close()
    host.answers = [NEW_COPY]
    assert files.open_sample(HEXAPOD_LEG, folder) == folder / "hexapod-leg-2.rforge"
    assert doc.model.name == "hexapod_leg"
    files.close()
    host.answers = [CANCEL]
    assert files.open_sample(HEXAPOD_LEG, folder) is None
    assert host.asked == ["Sample Project"] * 3


def test_a_missing_sample_says_so(tmp_path: Path) -> None:
    host = Host()
    assert ProjectFiles(Document(), host).open_sample(tmp_path / "gone.rforge", tmp_path) is None
    assert host.asked == ["Sample Project"]


def test_copies_go_to_the_documents_folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """PR #11 review: the documents folder if there is one, else the home folder."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    assert copy_folder() == tmp_path
    (tmp_path / "Documents").mkdir()
    assert copy_folder() == tmp_path / "Documents"
    # a localised desktop names it in user-dirs.dirs
    (tmp_path / "Dokumente").mkdir()
    (tmp_path / ".config").mkdir()
    (tmp_path / ".config" / "user-dirs.dirs").write_text(
        '# written by xdg-user-dirs-update\nXDG_DOCUMENTS_DIR="$HOME/Dokumente"\n'
    )
    assert copy_folder() == tmp_path / "Dokumente"
    (tmp_path / ".config" / "user-dirs.dirs").write_text('XDG_DOCUMENTS_DIR="$HOME/"\n')
    assert copy_folder() == tmp_path / "Documents"  # unset in user-dirs: ~/Documents
