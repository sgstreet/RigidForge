"""workspace.json load/save without Qt (M2 task 1)."""

import json
import uuid
from pathlib import Path

from rigidforge.app.workspace import (
    WORKSPACE_FILE,
    WORKSPACE_VERSION,
    Workspace,
    decode_blob,
    dumps_workspace,
    encode_blob,
    load_workspace,
    save_workspace,
)


def test_missing_file_gives_defaults_without_warning(tmp_path: Path) -> None:
    workspace, warnings = load_workspace(tmp_path)
    assert workspace == Workspace()
    assert warnings == []


def test_round_trip_with_blobs_camera_and_sliders(tmp_path: Path) -> None:
    joint = uuid.uuid4()
    original = Workspace(
        window_geometry=encode_blob(b"\x01\x02geometry"),
        window_state=encode_blob(bytes(range(256))),
        camera={"position": [1.0, 2.0, 3.0], "focal_point": [0.0, 0.0, 0.0]},
        joint_sliders={joint: 0.25},
    )
    save_workspace(tmp_path, original)
    loaded, warnings = load_workspace(tmp_path)
    assert warnings == []
    assert loaded == original
    assert decode_blob(loaded.window_state) == bytes(range(256))
    assert (tmp_path / WORKSPACE_FILE).read_bytes() == dumps_workspace(original)


def test_output_is_canonical(tmp_path: Path) -> None:
    save_workspace(tmp_path, Workspace(camera={"b": 1, "a": 2}))
    text = (tmp_path / WORKSPACE_FILE).read_text()
    assert text.endswith("\n")
    keys = list(json.loads(text))
    assert keys == sorted(keys)
    assert '"a": 2,\n    "b": 1' in text
    assert not list(tmp_path.glob(".*.tmp"))


def test_unknown_keys_round_trip(tmp_path: Path) -> None:
    data = {"schema_version": WORKSPACE_VERSION, "future_panel": {"open": True}}
    (tmp_path / WORKSPACE_FILE).write_text(json.dumps(data))
    loaded, warnings = load_workspace(tmp_path)
    assert warnings == []
    save_workspace(tmp_path, loaded)
    assert json.loads((tmp_path / WORKSPACE_FILE).read_text())["future_panel"] == {"open": True}


def test_corrupt_or_invalid_file_falls_back_with_warning(tmp_path: Path) -> None:
    for content in ("{not json", '{"joint_sliders": {"not-a-uuid": 1}}', "[1, 2]"):
        (tmp_path / WORKSPACE_FILE).write_text(content)
        workspace, warnings = load_workspace(tmp_path)
        assert workspace == Workspace()
        assert len(warnings) == 1
        assert "using defaults" in warnings[0]


def test_newer_version_loads_with_warning(tmp_path: Path) -> None:
    (tmp_path / WORKSPACE_FILE).write_text(json.dumps({"schema_version": WORKSPACE_VERSION + 1}))
    workspace, warnings = load_workspace(tmp_path)
    assert workspace.schema_version == WORKSPACE_VERSION + 1
    assert len(warnings) == 1


def test_decode_blob_rejects_bad_base64() -> None:
    assert decode_blob(None) is None
    assert decode_blob("") is None
    assert decode_blob("!!!not base64") is None
    assert decode_blob(encode_blob(b"ok")) == b"ok"
