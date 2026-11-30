"""The single-file project container (issue #9; ``core.container``)."""

import io
import json
import zipfile
from pathlib import Path

import pytest

from rigidforge.core.container import (
    CONTAINER_VERSION,
    MANIFEST_ENTRY,
    MIME_TYPE,
    MIMETYPE_ENTRY,
    ContainerError,
    extract_asset,
    is_container,
    manifest_bytes,
    read_container,
    write_container,
)
from rigidforge.core.project import PROJECT_FILE

GOLDEN = Path(__file__).parent.parent / "data" / "golden"
GOLDEN_V1 = GOLDEN / "container-v1" / "project.rforge"
GOLDEN_ASSET = "frame-0123456789ab.step"


def _asset(tmp_path: Path, name: str = "part-0123456789ab.step", data: bytes = b"STEP") -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


def test_layout_mimetype_first_and_uncompressed(tmp_path: Path) -> None:
    target = tmp_path / "robot.rforge"
    write_container(target, b'{"a": 1}\n', {"part-0123456789ab.step": _asset(tmp_path)})
    raw = target.read_bytes()
    # the desktop's magic rule: the entry name at byte 30, its value at byte 38
    assert raw[30:38] == b"mimetype" and raw[38 : 38 + len(MIME_TYPE)] == MIME_TYPE.encode()
    assert is_container(target)
    with zipfile.ZipFile(target) as archive:
        infos = archive.infolist()
        assert [i.filename for i in infos] == [
            MIMETYPE_ENTRY,
            MANIFEST_ENTRY,
            PROJECT_FILE,
            "assets/part-0123456789ab.step",
        ]
        assert infos[0].compress_type == zipfile.ZIP_STORED
        assert all(i.compress_type == zipfile.ZIP_DEFLATED for i in infos[1:])
        assert all(i.date_time == (1980, 1, 1, 0, 0, 0) for i in infos)
        assert json.loads(archive.read(MANIFEST_ENTRY)) == {
            "container_version": CONTAINER_VERSION,
            "format": "rigidforge-project",
        }


def test_round_trip_and_byte_stable(tmp_path: Path) -> None:
    assets = {
        "b-0123456789ab.step": _asset(tmp_path, "b.step", b"bee" * 1000),
        "a-0123456789ab.stl": _asset(tmp_path, "a.stl", b"ay"),
    }
    first, second = tmp_path / "1.rforge", tmp_path / "2.rforge"
    write_container(first, b"{}\n", assets)
    write_container(second, b"{}\n", dict(reversed(assets.items())))
    assert first.read_bytes() == second.read_bytes()  # same inputs, same bytes
    container = read_container(first)
    assert container.project_json == b"{}\n"
    assert container.assets == ("a-0123456789ab.stl", "b-0123456789ab.step")
    out = io.BytesIO()
    extract_asset(first, "b-0123456789ab.step", out)
    assert out.getvalue() == b"bee" * 1000


def test_saving_replaces_atomically_with_a_backup_and_keeps_the_mode(tmp_path: Path) -> None:
    target = tmp_path / "robot.rforge"
    write_container(target, b"1\n", {})
    target.chmod(0o640)
    backup = tmp_path / "state" / "project.rforge.bak"
    write_container(target, b"2\n", {}, backup=backup)
    assert read_container(target).project_json == b"2\n"
    assert read_container(backup).project_json == b"1\n"
    assert target.stat().st_mode & 0o777 == 0o640
    assert sorted(p.name for p in tmp_path.iterdir()) == ["robot.rforge", "state"]  # no temp


@pytest.mark.parametrize("name", ["../evil", "sub/dir.step", ".hidden", ""])
def test_unsafe_asset_names_are_refused(tmp_path: Path, name: str) -> None:
    with pytest.raises(ContainerError, match="unsafe"):
        write_container(tmp_path / "x.rforge", b"{}", {name: _asset(tmp_path)})
    if not name:
        return  # "assets/" alone is a folder entry, skipped when reading
    # and on reading, from a container someone else made
    bad = tmp_path / "bad.rforge"
    with zipfile.ZipFile(bad, "w") as archive:
        archive.writestr(MIMETYPE_ENTRY, MIME_TYPE)
        archive.writestr(MANIFEST_ENTRY, manifest_bytes())
        archive.writestr(PROJECT_FILE, b"{}")
        archive.writestr(f"assets/{name}", b"x")
    with pytest.raises(ContainerError, match="unsafe"):
        read_container(bad)


def _zip(path: Path, entries: list[tuple[str, bytes]]) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in entries:
            archive.writestr(name, data)
    return path


def test_other_files_are_not_projects(tmp_path: Path) -> None:
    text = tmp_path / "notes.rforge"
    text.write_text("hello")
    plain = _zip(tmp_path / "plain.rforge", [("readme.txt", b"hi")])
    for path in (text, plain, tmp_path / "missing.rforge"):
        assert not is_container(path)
        with pytest.raises(ContainerError, match="not a RigidForge project"):
            read_container(path)
    no_project = _zip(
        tmp_path / "empty.rforge",
        [(MIMETYPE_ENTRY, MIME_TYPE.encode()), (MANIFEST_ENTRY, manifest_bytes())],
    )
    with pytest.raises(ContainerError, match=r"holds no project\.json"):
        read_container(no_project)


def test_a_newer_container_is_refused_and_unknown_entries_ignored(tmp_path: Path) -> None:
    newer = json.dumps({"container_version": CONTAINER_VERSION + 1, "format": "rigidforge-project"})
    future = _zip(
        tmp_path / "future.rforge",
        [
            (MIMETYPE_ENTRY, MIME_TYPE.encode()),
            (MANIFEST_ENTRY, newer.encode()),
            (PROJECT_FILE, b"{}"),
        ],
    )
    with pytest.raises(ContainerError, match="update RigidForge"):
        read_container(future)
    extra = _zip(
        tmp_path / "extra.rforge",
        [
            (MIMETYPE_ENTRY, MIME_TYPE.encode()),
            (MANIFEST_ENTRY, manifest_bytes()),
            (PROJECT_FILE, b"{}"),
            ("thumbnails/view.png", b"png"),
        ],
    )
    assert read_container(extra).assets == ()


def test_the_version_1_golden_container_still_reads(tmp_path: Path) -> None:
    """A version 1 file, kept as written: every later RigidForge must read it."""
    container = read_container(GOLDEN_V1)
    assert container.assets == (GOLDEN_ASSET,)
    golden_json = (GOLDEN / "project-v8" / "project.json").read_bytes()
    assert container.project_json == golden_json
    out = io.BytesIO()
    extract_asset(GOLDEN_V1, GOLDEN_ASSET, out)
    assert out.getvalue().startswith(b"ISO-10303-21;")
    # writing the same content today gives the same entries in the same layout
    asset = _asset(tmp_path, GOLDEN_ASSET, out.getvalue())
    again = tmp_path / "again.rforge"
    write_container(again, golden_json, {GOLDEN_ASSET: asset})
    with zipfile.ZipFile(GOLDEN_V1) as old, zipfile.ZipFile(again) as new:
        assert [(i.filename, i.compress_type, i.date_time) for i in old.infolist()] == [
            (i.filename, i.compress_type, i.date_time) for i in new.infolist()
        ]
        assert all(old.read(n) == new.read(n) for n in old.namelist())
