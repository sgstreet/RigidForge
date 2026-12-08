"""``workspace.json``: user-local UI state beside ``project.json`` (design doc section 7).

It holds the window geometry and dock layout, and (from later tasks) the camera and joint
slider values. It is per user and gitignored, never authoritative, and disposable. A missing,
unreadable or invalid file falls back to defaults with a warning, and never blocks opening a
project. Unknown keys round-trip, so a newer version's additions survive an older save.

This module has no Qt import, so it can be tested without a display.
"""

import base64
import binascii
import json
from pathlib import Path
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from rigidforge.core.project import atomic_write_bytes

WORKSPACE_FILE = "workspace.json"
WORKSPACE_VERSION = 1


class Workspace(BaseModel):
    """UI state for one project. Byte blobs from Qt are stored as base64 text."""

    model_config = ConfigDict(extra="allow")

    schema_version: int = WORKSPACE_VERSION
    window_geometry: str | None = None
    """Base64 of ``QMainWindow.saveGeometry()``."""
    window_state: str | None = None
    """Base64 of ``QMainWindow.saveState(LAYOUT_VERSION)``: dock and toolbar layout."""
    camera: dict[str, Any] | None = None
    """Viewport camera (filled in by the viewport task)."""
    joint_sliders: dict[UUID, float] = Field(default_factory=dict[UUID, float])
    hidden: list[UUID] = Field(default_factory=list[UUID])
    show_link_origins: bool = False
    """View option: draw each link's origin triad."""
    show_joint_origins: bool = True
    """View option: draw joint origin spheres (task 10)."""
    show_mass_properties: bool = False
    """View option: draw links' CoM markers and inertia ellipsoids (task 11)."""
    show_collision_shapes: bool = False
    """View option: draw parts' computed collision hulls or pieces (M3 task 4)."""
    show_joint_lengths: bool = False
    """View option: draw a line between joint frames, labelled with its length (issue 17)."""
    export: dict[str, Any] | None = None
    """Last export settings (task 14): ``out``, ``formats``, ``meshes``,
    ``urdf_visual_format``."""
    """Links and parts hidden in the viewport (a view setting, not a model edit)."""
    """Joint preview values by joint UUID (filled in by the joint slider task)."""


def encode_blob(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def decode_blob(text: str | None) -> bytes | None:
    """Decode a base64 blob, or ``None`` when it is missing or not valid base64."""
    if not text:
        return None
    try:
        return base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        return None


def workspace_path(project: Path) -> Path:
    return project / WORKSPACE_FILE


def load_workspace(project: Path) -> tuple[Workspace, list[str]]:
    """Read ``workspace.json`` from a project directory.

    Returns the workspace and any warnings. A missing file gives defaults silently; an
    unreadable or invalid one gives defaults and a warning.
    """
    path = workspace_path(project)
    if not path.exists():
        return Workspace(), []
    try:
        data = json.loads(path.read_bytes())
        workspace = Workspace.model_validate(data)
    except (OSError, ValueError, ValidationError) as exc:
        reason = type(exc).__name__
        return Workspace(), [f"{WORKSPACE_FILE} could not be read ({reason}); using defaults"]
    warnings: list[str] = []
    if workspace.schema_version > WORKSPACE_VERSION:
        warnings.append(
            f"{WORKSPACE_FILE} is from a newer version ({workspace.schema_version}); "
            "unknown settings are kept but ignored"
        )
    return workspace, warnings


def dumps_workspace(workspace: Workspace) -> bytes:
    """Canonical JSON: sorted keys, two-space indent, trailing newline."""
    data = workspace.model_dump(mode="json")
    return (json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode()


def save_workspace(project: Path, workspace: Workspace) -> None:
    """Write ``workspace.json`` atomically. The project directory must exist."""
    atomic_write_bytes(workspace_path(project), dumps_workspace(workspace))
