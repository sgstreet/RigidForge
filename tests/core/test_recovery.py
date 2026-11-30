"""Lock file, recovery file, outside-edit hash and stale sources (M2 task 13), headless."""

import json
import os
import socket
from pathlib import Path

import pytest

from rigidforge.core.model import Part, PartSource, RobotModel, SourceKind
from rigidforge.core.project import (
    ProjectError,
    copy_asset,
    remove_unused_assets,
    save_project,
    sha256_file,
)
from rigidforge.core.recovery import (
    LOCK_FILE,
    RECOVERY_FILE,
    LockInfo,
    acquire_lock,
    held_by_other,
    lock_is_stale,
    project_file_hash,
    read_lock,
    read_recovery,
    release_lock,
    remove_recovery,
    stale_sources,
    write_recovery,
)


def _write_lock(project: Path, pid: int, host: str) -> None:
    data = {"pid": pid, "host": host, "user": "someone", "started": "2026-11-25T00:00:00+00:00"}
    (project / LOCK_FILE).write_text(json.dumps(data))


def _dead_pid() -> int:
    pid = 2**22 - 1  # above the default pid_max range on Linux
    while True:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return pid
        except PermissionError:
            pass
        pid -= 1


def test_acquire_and_release_lock(tmp_path: Path) -> None:
    assert acquire_lock(tmp_path) is None
    lock = read_lock(tmp_path)
    assert lock is not None and lock.pid == os.getpid() and lock.host == socket.gethostname()
    assert held_by_other(tmp_path) is None  # our own lock
    assert acquire_lock(tmp_path) is None  # taking it again is fine
    release_lock(tmp_path)
    assert not (tmp_path / LOCK_FILE).exists()


def test_a_live_lock_is_reported_and_kept(tmp_path: Path) -> None:
    _write_lock(tmp_path, os.getppid(), socket.gethostname())
    other = acquire_lock(tmp_path)
    assert other is not None and other.pid == os.getppid()
    assert held_by_other(tmp_path) == other
    release_lock(tmp_path)  # never removes someone else's lock
    assert (tmp_path / LOCK_FILE).exists()
    assert acquire_lock(tmp_path, force=True) is None
    assert read_lock(tmp_path).pid == os.getpid()  # type: ignore[union-attr]


def test_a_dead_process_lock_is_stale_and_taken_over(tmp_path: Path) -> None:
    _write_lock(tmp_path, _dead_pid(), socket.gethostname())
    assert lock_is_stale(read_lock(tmp_path))  # type: ignore[arg-type]
    assert held_by_other(tmp_path) is None
    assert acquire_lock(tmp_path) is None


def test_another_hosts_lock_cannot_be_checked_so_it_counts(tmp_path: Path) -> None:
    _write_lock(tmp_path, 1, "some-other-host")
    assert held_by_other(tmp_path) is not None
    (tmp_path / LOCK_FILE).write_text("not json")
    unknown = held_by_other(tmp_path)
    assert unknown == LockInfo(0, "unknown", "unknown", "unknown")


def test_recovery_round_trip_and_base_hash(tmp_path: Path) -> None:
    saved = RobotModel(name="saved")
    base = save_project(saved, tmp_path)
    edited = RobotModel(name="edited")
    write_recovery(tmp_path, edited, base)
    recovery = read_recovery(tmp_path)
    assert recovery is not None and recovery.model == edited
    assert recovery.base_hash == base and not recovery.base_changed(project_file_hash(tmp_path))
    save_project(RobotModel(name="saved again"), tmp_path)
    assert recovery.base_changed(project_file_hash(tmp_path))
    remove_recovery(tmp_path)
    assert read_recovery(tmp_path) is None


def test_bad_recovery_files_raise(tmp_path: Path) -> None:
    (tmp_path / RECOVERY_FILE).write_text("{")
    with pytest.raises(ProjectError):
        read_recovery(tmp_path)
    (tmp_path / RECOVERY_FILE).write_text(json.dumps({"format": "other"}))
    with pytest.raises(ProjectError):
        read_recovery(tmp_path)
    data = {"format": "rigidforge-recovery", "version": 1, "model": {"schema_version": 5}}
    (tmp_path / RECOVERY_FILE).write_text(json.dumps(data))
    with pytest.raises(ProjectError):
        read_recovery(tmp_path)


def test_recovery_migrates_an_old_model(tmp_path: Path) -> None:
    golden = Path(__file__).parent.parent / "data" / "golden" / "project-v1" / "project.json"
    data = {
        "format": "rigidforge-recovery",
        "version": 1,
        "written": "then",
        "base_hash": None,
        "model": json.loads(golden.read_text()),
    }
    (tmp_path / RECOVERY_FILE).write_text(json.dumps(data))
    recovery = read_recovery(tmp_path)
    assert recovery is not None and recovery.model.parts


def test_project_file_hash(tmp_path: Path) -> None:
    assert project_file_hash(tmp_path) is None
    digest = save_project(RobotModel(name="x"), tmp_path)
    assert project_file_hash(tmp_path) == digest


def _part(asset: str, digest: str, original: str | None) -> Part:
    source = PartSource(kind=SourceKind.STEP, asset=asset, sha256=digest, original_path=original)
    return Part(name="p", source=source)


def test_stale_sources(tmp_path: Path) -> None:
    same = tmp_path / "same.step"
    same.write_text("a")
    changed = tmp_path / "changed.step"
    changed.write_text("b")
    old_digest = sha256_file(changed)
    changed.write_text("b, edited in CAD")
    model = RobotModel(
        name="m",
        parts=[
            _part("same.step", sha256_file(same), str(same)),
            _part("changed.step", old_digest, str(changed)),
            _part("changed.step", old_digest, str(changed)),
            _part("gone.step", "0" * 64, str(tmp_path / "gone.step")),
            _part("nohint.step", "1" * 64, None),
        ],
    )
    found = {(s.asset, s.status, s.parts) for s in stale_sources(model)}
    assert found == {("changed.step", "changed", 2), ("gone.step", "missing", 1)}


def test_copy_asset_and_keep_on_cleanup(tmp_path: Path) -> None:
    source = tmp_path / "src.step"
    source.write_text("geometry")
    project = tmp_path / "p.rforge"
    digest = copy_asset(project, "src-abc.step", source)
    assert digest == sha256_file(source)
    assert (project / "assets" / "src-abc.step").read_text() == "geometry"
    copy_asset(project, "old-def.step", source)
    model = RobotModel(name="m", parts=[_part("src-abc.step", digest, None)])
    assert remove_unused_assets(model, project, keep={"old-def.step"}) == []
    assert remove_unused_assets(model, project) == ["old-def.step"]
    with pytest.raises(ProjectError):
        copy_asset(project, "../escape.step", source)
