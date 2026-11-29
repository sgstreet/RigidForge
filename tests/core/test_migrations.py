"""Schema migrations, every version and every step (M4 task 5).

``test_project.py`` checks that each golden fixture loads to the same model and resaves as
the current golden. These tests add what a future schema bump could miss: a golden fixture
and a migration for every version, each step on its own, recovery files of every version,
and unknown extension keys kept through the whole chain.
"""

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from rigidforge.core.model import SCHEMA_VERSION, RobotModel
from rigidforge.core.project import MIGRATIONS, load_project, migrate, save_project
from rigidforge.core.recovery import RECOVERY_FILE, RECOVERY_FORMAT, read_recovery

GOLDEN = Path(__file__).parent.parent / "data" / "golden"
VERSIONS = range(1, SCHEMA_VERSION + 1)


def _golden(version: int) -> dict[str, Any]:
    return json.loads((GOLDEN / f"project-v{version}" / "project.json").read_text())


def test_every_version_has_a_golden_fixture_and_a_migration() -> None:
    """A schema bump must come with its migration and its golden fixture (CLAUDE.md)."""
    fixtures = {int(p.name.removeprefix("project-v")) for p in GOLDEN.glob("project-v*")}
    assert fixtures == set(VERSIONS)
    assert set(MIGRATIONS) == set(range(1, SCHEMA_VERSION))
    for version in VERSIONS:
        assert _golden(version)["schema_version"] == version


@pytest.mark.parametrize("version", range(1, SCHEMA_VERSION))
def test_each_step_gives_the_next_golden(version: int) -> None:
    """One step from version N gives version N+1's golden model (a step may leave a new
    field to its default)."""
    stepped = MIGRATIONS[version](copy.deepcopy(_golden(version)))
    stepped["schema_version"] = version + 1
    if version + 1 == SCHEMA_VERSION:
        expected = RobotModel.model_validate(_golden(version + 1))
        assert RobotModel.model_validate(stepped) == expected
    else:  # an older version: finish the chain from there, then compare
        finished, _ = migrate(stepped)
        expected_data, _ = migrate(_golden(version + 1))
        assert RobotModel.model_validate(finished) == RobotModel.model_validate(expected_data)


@pytest.mark.parametrize("version", VERSIONS)
def test_unknown_extension_keys_survive_the_chain(version: int, tmp_path: Path) -> None:
    data = _golden(version)
    extensions = data.setdefault("extensions", {})
    extensions["future_simulator"] = {"solver": {"iterations": 7}, "tags": ["a", "b"]}
    project = tmp_path / "p.rforge"
    project.mkdir()
    (project / "project.json").write_text(json.dumps(data))
    loaded = load_project(project)
    assert loaded.migrated_from == (version if version < SCHEMA_VERSION else None)
    save_project(loaded.model, project)
    saved = json.loads((project / "project.json").read_text())
    assert saved["schema_version"] == SCHEMA_VERSION
    assert saved["extensions"]["future_simulator"] == {
        "solver": {"iterations": 7},
        "tags": ["a", "b"],
    }


@pytest.mark.parametrize("version", VERSIONS)
def test_recovery_files_of_every_version_migrate(version: int, tmp_path: Path) -> None:
    recovery = {
        "format": RECOVERY_FORMAT,
        "version": 1,
        "written": "2026-11-28T12:00:00+00:00",
        "base_hash": None,
        "model": _golden(version),
    }
    (tmp_path / RECOVERY_FILE).write_text(json.dumps(recovery))
    found = read_recovery(tmp_path)
    assert found is not None
    assert found.model == RobotModel.model_validate(migrate(_golden(version))[0])
