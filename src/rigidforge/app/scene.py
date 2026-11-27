"""What a viewport draws, as plain data (no pyvista): parts with their meshes and placements,
and joint frames. The Qt viewport (``viewport/``) turns these into VTK actors; another front end can
send the same arrays to its own renderer."""

from dataclasses import dataclass
from uuid import UUID

import numpy as np
from numpy.typing import NDArray

from rigidforge.importers.tessellation import FaceMesh


@dataclass(frozen=True)
class PartDisplay:
    """What the viewport needs to draw one part."""

    part_id: UUID
    name: str
    mesh_key: str
    """Shared by every part with the same geometry (file sha256 plus product)."""
    mesh: FaceMesh
    colour: tuple[float, float, float] | None
    """Linear RGB from the file, or ``None``."""
    transform: NDArray[np.float64]
    """Part frame to world, 4x4."""
    edges: NDArray[np.int64] | None = None
    """``face_edge_lines`` of the mesh, when the worker computed it (M2 task 25)."""


@dataclass(frozen=True)
class JointDisplay:
    """What the viewport needs to draw one joint frame."""

    joint_id: UUID
    frame: NDArray[np.float64]
    """Joint frame to world, 4x4 (joints at zero)."""
    axis: tuple[float, float, float]
    """Motion axis in world coordinates (unit), or zero for fixed joints."""
