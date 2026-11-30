"""Single-file and folder projects behind one interface (issue #9; ``core.store``).

``tests/conftest.py`` points ``XDG_CACHE_HOME`` and ``XDG_STATE_HOME`` at temporary folders.
"""

import os
from pathlib import Path

import pytest

from rigidforge.core.container import read_container
from rigidforge.core.model import RobotModel
from rigidforge.core.project import (
    PROJECT_FILE,
    ProjectError,
    asset_name,
    check_asset_files,
    sha256_file,
)
from rigidforge.core.store import (
    BACKUP_FILE,
    PATH_NOTE,
    FileStore,
    FolderStore,
    is_project,
    open_store,
    project_key,
    project_path,
    shared_assets_dir,
    stage_asset,
    with_suffix,
)
from rigidforge.testing.models import two_mount_leg


def _model_with_asset(tmp_path: Path) -> tuple[RobotModel, Path]:
    """The test leg, its parts pointing at one real file."""
    source = tmp_path / "leg.step"
    source.write_bytes(b"ISO-10303-21; the leg\n")
    digest = sha256_file(source)
    model = two_mount_leg()
    for part in model.parts:
        part.source = part.source.model_copy(
            update={"asset": asset_name(source, digest), "sha256": digest}
        )
    return model, source


def test_open_store_picks_by_what_is_on_disk(tmp_path: Path) -> None:
    folder = tmp_path / "a.rforge"
    folder.mkdir()
    assert isinstance(open_store(folder), FolderStore)
    assert isinstance(open_store(tmp_path / "b.rforge"), FileStore)  # nothing there: a file
    assert open_store(folder).name == "a" and FileStore(tmp_path / ".rforge").name == "robot"
    assert with_suffix(tmp_path / "x") == tmp_path / "x.rforge"
    assert with_suffix(tmp_path / "x.rforge") == tmp_path / "x.rforge"
    # the suffix marks a single file: never added to a new folder (PR #11 review)
    assert project_path(tmp_path / "x", folder=False) == tmp_path / "x.rforge"
    assert project_path(tmp_path / "x", folder=True) == tmp_path / "x"
    assert project_path(tmp_path / "x.rforge", folder=True) == tmp_path / "x"
    assert project_path(folder, folder=True) == tmp_path / "a"  # never on a folder
    assert FileStore(tmp_path / "b.rforge") == FileStore(tmp_path / "." / "b.rforge")
    assert FileStore(folder) != FolderStore(folder)


def test_a_single_file_writes_nothing_beside_itself(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    model, source = _model_with_asset(tmp_path / "src")
    work = tmp_path / "work"
    work.mkdir()
    store = FileStore(work / "leg.rforge")
    name, digest, staged = store.import_asset(source)
    assert staged.parent == shared_assets_dir() and sha256_file(staged) == digest
    disk_hash, problems = store.save(model, {name: staged})
    assert problems == [] and disk_hash == sha256_file(store.path) == store.disk_hash()
    assert sorted(p.name for p in work.iterdir()) == ["leg.rforge"]
    assert read_container(store.path).assets == (name,)
    # side files and caches live in per-project XDG folders, keyed by the path
    key = project_key(store.path)
    assert store.side_dir == Path(os.environ["XDG_STATE_HOME"]) / "rigidforge" / "projects" / key
    assert store.cache_dir == Path(os.environ["XDG_CACHE_HOME"]) / "rigidforge" / "projects" / key
    assert (store.side_dir / PATH_NOTE).read_text().strip() == str(store.path)
    assert store.export_dir == work / "leg-export"
    # a second save keeps the first as the one backup
    store.save(model.model_copy(update={"name": "renamed"}), {name: staged})
    assert (
        read_container(store.side_dir / BACKUP_FILE).project_json
        != read_container(store.path).project_json
    )


def test_opening_a_single_file_extracts_and_checks_its_assets(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    model, source = _model_with_asset(tmp_path / "src")
    store = FileStore(tmp_path / "leg.rforge")
    name, _digest, staged = store.import_asset(source)
    store.save(model, {name: staged})
    staged.unlink()  # the shared copy may be cleared: opening extracts it again
    opened = store.open()
    assert opened.loaded.model == model and opened.loaded.disk_hash == store.disk_hash()
    assert opened.asset_files[name].read_bytes() == source.read_bytes()
    assert check_asset_files(model, opened.asset_files) == []
    # a damaged shared copy is replaced from the file, never trusted
    opened.asset_files[name].write_bytes(b"tampered")
    again = store.open()
    assert check_asset_files(model, again.asset_files) == []


def test_an_asset_that_does_not_match_its_part_is_kept_apart(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    model, _source = _model_with_asset(tmp_path / "src")
    name = model.parts[0].source.asset
    wrong = tmp_path / "wrong.step"
    wrong.write_bytes(b"other bytes")
    store = FileStore(tmp_path / "leg.rforge")
    store.save(model, {name: wrong})
    opened = store.open()
    assert opened.asset_files[name].parent == store.cache_dir / "mismatched"
    assert not (shared_assets_dir() / name).exists()  # not offered to other projects
    assert {p.problem for p in check_asset_files(model, opened.asset_files)} == {"hash_mismatch"}


def test_missing_assets_are_reported_not_fatal(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    model, _source = _model_with_asset(tmp_path / "src")
    store = FileStore(tmp_path / "leg.rforge")
    _hash, problems = store.save(model, {})
    assert problems == [f"{model.parts[0].source.asset}: no file to copy it from"]
    opened = store.open()
    assert opened.asset_files == {}
    assert {p.problem for p in check_asset_files(model, opened.asset_files)} == {"missing"}


def test_a_folder_keeps_everything_inside_it(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    model, source = _model_with_asset(tmp_path / "src")
    store = FolderStore(tmp_path / "leg.rforge")
    store.path.mkdir()
    name, _digest, local = store.import_asset(source)
    assert local == store.path / "assets" / name
    store.save(model, {name: local})
    assert store.side_dir == store.path and store.cache_dir == store.path / "cache"
    assert store.export_dir == store.path / "export"
    assert (store.path / PROJECT_FILE).is_file() and is_project(store.path)
    opened = store.open()
    assert opened.asset_files == {name: local}


def test_converting_between_the_two(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    model, source = _model_with_asset(tmp_path / "src")
    folder = FolderStore(tmp_path / "leg.rforge")
    folder.path.mkdir()
    name, _d, local = folder.import_asset(source)
    folder.save(model, {name: local})
    file = FileStore(tmp_path / "packed.rforge")
    opened = folder.open()
    file.save(opened.loaded.model, opened.asset_files)
    back = FolderStore(tmp_path / "unpacked.rforge")
    reopened = file.open()
    back.save(reopened.loaded.model, reopened.asset_files)
    assert (back.path / PROJECT_FILE).read_bytes() == (folder.path / PROJECT_FILE).read_bytes()
    assert (back.path / "assets" / name).read_bytes() == source.read_bytes()


def test_a_file_that_is_not_a_project(tmp_path: Path) -> None:
    other = tmp_path / "notes.rforge"
    other.write_text("not a zip")
    store = open_store(other)
    assert store.exists()  # a file is there...
    with pytest.raises(ProjectError, match="not a RigidForge project"):
        store.open()  # ...but it is not a project


def test_stage_asset_reuses_a_good_copy(tmp_path: Path) -> None:
    source = tmp_path / "x.step"
    source.write_bytes(b"x")
    name, digest, first = stage_asset(source)
    mtime = first.stat().st_mtime_ns
    assert stage_asset(source) == (name, digest, first) and first.stat().st_mtime_ns == mtime


def test_another_project_s_export_folder_is_recognised(tmp_path: Path) -> None:
    """PR #11 review: a remembered export folder that is another project's default."""
    from rigidforge.core.store import another_project_export

    folder, single = FolderStore(tmp_path / "arm"), FileStore(tmp_path / "leg.rforge")
    for store in (folder, single):
        store.prepare()
        store.save(two_mount_leg(), {})
    assert another_project_export(tmp_path / "arm" / "export", single)
    assert another_project_export(tmp_path / "leg-export", folder)
    assert not another_project_export(tmp_path / "leg-export", single)  # its own
    assert not another_project_export(tmp_path / "mine", single)  # the user's choice
    assert not another_project_export(tmp_path / "gone-export", single)  # no such project
