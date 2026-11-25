"""The open project in the GUI: the model, its loaded geometry, undo, and change notification.

``ProjectDocument`` owns the ``RobotModel`` and emits ``changed`` after every change. Edits go
through ``execute(text, edit)``, which runs the edit on a copy and pushes an undoable
``ModelCommand`` (``rigidforge.ui.commands``) onto ``undo_stack``. Never mutate ``model``
directly from the UI: it would bypass undo.

Geometry: imported files are tessellated in worker processes (``rigidforge.jobs``). The
resulting ``LoadedStep`` is kept by file sha256, which is also the key of the file's copy in
``assets/``, so a part finds its mesh through ``PartSource.sha256`` and ``assembly_path``.
Without a project directory, copies wait in ``pending_assets`` until the first save (task 13).
"""

from collections.abc import Callable
from enum import StrEnum
from pathlib import Path
from uuid import UUID

import numpy as np
from numpy.typing import NDArray
from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QUndoStack

from rigidforge.core.joint_origins import find_joint_origin, joint_origin_frame
from rigidforge.core.kinematics import link_world_transforms, part_world_transform
from rigidforge.core.model import Joint, JointOrigin, JointType, Link, Part, RobotModel
from rigidforge.core.model_diff import describe_changes
from rigidforge.core.project import add_asset, asset_name
from rigidforge.core.transforms import matrix_from_pose
from rigidforge.importers.faces import FaceInfo
from rigidforge.importers.step import candidate_parts
from rigidforge.importers.tessellation import FaceMesh
from rigidforge.jobs import LoadedStep
from rigidforge.physics.live import ModelMass, model_mass_properties, unit_key
from rigidforge.physics.mass import UnitMassProperties
from rigidforge.ui.action_log import action
from rigidforge.ui.commands import ModelCommand
from rigidforge.viewport.scene import JointDisplay, PartDisplay


class ItemKind(StrEnum):
    LINK = "link"
    JOINT = "joint"
    PART = "part"
    JOINT_ORIGIN = "joint_origin"


class ProjectDocument(QObject):
    """The model being edited, plus the geometry loaded for it."""

    changed = Signal()
    pose_changed = Signal()
    """The joint preview positions changed (not a model edit; task 12)."""

    def __init__(self, project_dir: Path | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.project_dir = project_dir
        name = project_dir.stem if project_dir is not None else "robot"
        self.model = RobotModel(name=name or "robot")
        self.geometry: dict[str, LoadedStep] = {}
        self.pending_assets: dict[str, Path] = {}
        """Asset name to source file, for files imported before the project had a directory."""
        self.undo_stack = QUndoStack(self)
        self.units: dict[str, UnitMassProperties] = {}
        """Unit-density geometry results by ``physics.live.unit_key`` (task 11), computed
        once per product in the import worker. In memory; the on-disk cache comes with
        saving (task 13)."""
        self.unit_errors: dict[str, str] = {}
        self.joint_positions: dict[UUID, float] = {}
        """Joint preview values (rad or m) by joint id (task 12). View state, not the model:
        every world transform the GUI uses comes from ``world()`` with these, so the view,
        picking and snapping all agree with the pose shown."""

    # -- the pose shown ------------------------------------------------------------------

    def world(self, model: RobotModel | None = None) -> dict[UUID, NDArray[np.float64]]:
        """Every link's world transform at the preview joint positions."""
        return link_world_transforms(model or self.model, self.joint_positions)

    def set_joint_positions(self, positions: dict[UUID, float]) -> None:
        """Replace the preview positions (rad or m by joint id) and say so."""
        if positions != self.joint_positions:
            self.joint_positions = dict(positions)
            self.pose_changed.emit()

    def set_joint_position(self, joint_id: UUID, value: float) -> None:
        self.set_joint_positions({**self.joint_positions, joint_id: value})

    # -- changing the model --------------------------------------------------------------

    def set_model(self, model: RobotModel) -> None:
        """Replace the model (used by undo/redo and when opening a project)."""
        self.model = model
        self.changed.emit()

    def execute[T](
        self, text: str, edit: Callable[[RobotModel], T], merge_key: str | None = None
    ) -> T:
        """Run ``edit`` on a copy of the model and push it as one undoable step.

        If the edit raises (for example ``EditError``), nothing changes and the error
        propagates. Returns what the edit returned.
        """
        before = self.model.model_copy(deep=True)
        after = self.model.model_copy(deep=True)
        try:
            result = edit(after)
        except Exception as exc:
            action(f"edit refused: {text}: {str(exc).splitlines()[0] if str(exc) else exc!r}")
            raise
        action(f"edit: {text}", *describe_changes(before, after))
        self.undo_stack.push(ModelCommand(self, text, before, after, merge_key))
        return result

    # -- lookup --------------------------------------------------------------------------

    def kind_of(self, item_id: UUID) -> ItemKind | None:
        if any(link.id == item_id for link in self.model.links):
            return ItemKind.LINK
        if any(joint.id == item_id for joint in self.model.joints):
            return ItemKind.JOINT
        if any(part.id == item_id for part in self.model.parts):
            return ItemKind.PART
        if find_joint_origin(self.model, item_id) is not None:
            return ItemKind.JOINT_ORIGIN
        return None

    def joint_origin(self, origin_id: UUID) -> tuple[Link, JointOrigin] | None:
        """A joint origin and the link that owns it."""
        return find_joint_origin(self.model, origin_id)

    def joint_origin_world(self, origin_id: UUID) -> NDArray[np.float64] | None:
        """A joint origin's frame in the world (joints at zero)."""
        found = find_joint_origin(self.model, origin_id)
        if found is None:
            return None
        return self.world()[found[0].id] @ joint_origin_frame(found[1])

    def joint_origin_frames(self) -> dict[UUID, NDArray[np.float64]]:
        """Every joint origin's world frame (joints at zero), for the viewport."""
        world = self.world()
        return {
            o.id: world[link.id] @ joint_origin_frame(o)
            for link in self.model.links
            for o in link.joint_origins
        }

    def part(self, part_id: UUID) -> Part | None:
        return next((p for p in self.model.parts if p.id == part_id), None)

    def link(self, link_id: UUID) -> Link | None:
        return next((lk for lk in self.model.links if lk.id == link_id), None)

    def joint(self, joint_id: UUID) -> Joint | None:
        return next((j for j in self.model.joints if j.id == joint_id), None)

    def all_ids(self) -> set[UUID]:
        m = self.model
        origins = {o.id for link in m.links for o in link.joint_origins}
        return (
            {x.id for x in m.links} | {x.id for x in m.joints} | {x.id for x in m.parts} | origins
        )

    def parts_of_link(self, link_id: UUID) -> list[Part]:
        return [p for p in self.model.parts if p.link == link_id]

    def unassigned_parts(self) -> list[Part]:
        links = {link.id for link in self.model.links}
        return [p for p in self.model.parts if p.link is None or p.link not in links]

    def display_name(self, item_id: UUID) -> str:
        item = self.part(item_id) or self.link(item_id) or self.joint(item_id)
        if item is None and (found := find_joint_origin(self.model, item_id)) is not None:
            return found[1].name
        return item.name if item is not None else str(item_id)

    # -- geometry ------------------------------------------------------------------------

    def part_displays(self, model: RobotModel | None = None) -> list[PartDisplay]:
        """Every part whose geometry is loaded, placed with the joints at zero.

        ``model`` shows another version of the model (a preview) with this geometry.
        """
        model = model or self.model
        world = self.world(model)
        displays: list[PartDisplay] = []
        for part in model.parts:
            loaded = self.geometry.get(part.source.sha256)
            leaf = loaded.leaf_at(part.source.assembly_path) if loaded is not None else None
            if loaded is None or leaf is None:
                continue
            product = loaded.product_of(leaf)
            displays.append(
                PartDisplay(
                    part_id=part.id,
                    name=part.name,
                    mesh_key=f"{loaded.sha256}:{leaf.product}",
                    mesh=product.mesh,
                    colour=product.colour,
                    transform=part_world_transform(part, world),
                )
            )
        return displays

    def face_info(self, part_id: UUID, face_id: int) -> FaceInfo | None:
        """Description of one face of a part, in world coordinates (joints at zero)."""
        faces = self.faces_world(part_id)
        return faces[face_id] if 0 <= face_id < len(faces) else None

    def link_geometry_bounds(
        self, link_id: UUID
    ) -> tuple[NDArray[np.float64], NDArray[np.float64]] | None:
        """(min, max) corners of a link's loaded geometry in the link frame, or ``None``."""
        lows: list[NDArray[np.float64]] = []
        highs: list[NDArray[np.float64]] = []
        for part in self.parts_of_link(link_id):
            loaded = self.geometry.get(part.source.sha256)
            leaf = loaded.leaf_at(part.source.assembly_path) if loaded is not None else None
            if loaded is None or leaf is None:
                continue
            points = loaded.product_of(leaf).mesh.points
            if points.size == 0:
                continue
            m = matrix_from_pose(part.placement)
            placed = points @ m[:3, :3].T + m[:3, 3]
            lows.append(placed.min(axis=0))
            highs.append(placed.max(axis=0))
        if not lows:
            return None
        return np.min(lows, axis=0), np.max(highs, axis=0)

    def cad_placements(self, link_id: UUID) -> dict[UUID, NDArray[np.float64]]:
        """Where each of a link's parts was imported (its leaf placement in its STEP file),
        for parts whose geometry is loaded."""
        result: dict[UUID, NDArray[np.float64]] = {}
        for part in self.parts_of_link(link_id):
            loaded = self.geometry.get(part.source.sha256)
            leaf = loaded.leaf_at(part.source.assembly_path) if loaded is not None else None
            if leaf is not None:
                result[part.id] = np.asarray(leaf.transform, dtype=np.float64)
        return result

    def link_geometry_offset(self, link_id: UUID) -> NDArray[np.float64] | None:
        """How a link's geometry is turned and shifted inside the link, relative to how it
        was imported: one rigid 4x4 shared by all its parts.

        Identity right after import. ``None`` when the parts do not share one offset (some
        were moved on their own) or none has loaded geometry.
        """
        cad = self.cad_placements(link_id)
        offset: NDArray[np.float64] | None = None
        for part in self.parts_of_link(link_id):
            if part.id not in cad:
                continue
            this = matrix_from_pose(part.placement) @ np.linalg.inv(cad[part.id])
            if offset is None:
                offset = this
            elif not np.allclose(this, offset, atol=1e-9):
                return None
        return offset

    def part_from_single_part_file(self, part_id: UUID) -> bool:
        """True if the part's file holds just this one placed shape (its placement may then be
        edited); False for a part of a multi-part assembly or one whose geometry is not
        loaded (positions from CAD stay read-only; move the link instead)."""
        part = self.part(part_id)
        loaded = self.geometry.get(part.source.sha256) if part is not None else None
        return loaded is not None and len(loaded.leaves) == 1

    def part_mesh(self, part_id: UUID) -> tuple[str, FaceMesh, NDArray[np.float64]] | None:
        """A part's display mesh key, mesh (in its own frame) and world transform (joints at
        zero), or ``None`` if its geometry is not loaded."""
        part = self.part(part_id)
        if part is None:
            return None
        loaded = self.geometry.get(part.source.sha256)
        leaf = loaded.leaf_at(part.source.assembly_path) if loaded is not None else None
        if loaded is None or leaf is None:
            return None
        world = part_world_transform(part, self.world())
        return f"{loaded.sha256}:{leaf.product}", loaded.product_of(leaf).mesh, world

    def _cache_unit(self, part: Part) -> None:
        """Fill the unit cache for a part from its loaded geometry (unmirrored parts only: a
        mirrored part's unit result differs)."""
        key = unit_key(part)
        if key in self.units or key in self.unit_errors or part.mirror is not None:
            return
        loaded = self.geometry.get(part.source.sha256)
        leaf = loaded.leaf_at(part.source.assembly_path) if loaded is not None else None
        if loaded is None or leaf is None:
            return
        product = loaded.product_of(leaf)
        if product.unit is not None:
            self.units[key] = product.unit
        elif product.unit_error is not None:
            self.unit_errors[key] = product.unit_error

    def part_volume(self, part_id: UUID) -> float | None:
        """A part's volume (m³) from its geometry, or ``None`` if not known."""
        part = self.part(part_id)
        if part is None:
            return None
        self._cache_unit(part)
        unit = self.units.get(unit_key(part))
        return unit.volume if unit is not None else None

    def mass_properties(self) -> ModelMass:
        """Mass properties of every part in a link and every link (task 11), from the cached
        unit results; parts whose key is not cached yet are looked up in the loaded geometry."""
        for part in self.model.parts:
            self._cache_unit(part)
        return model_mass_properties(self.model, self.units, self.unit_errors)

    def faces_world(self, part_id: UUID) -> list[FaceInfo]:
        """Every face of a part, in world coordinates (joints at zero); empty if unknown."""
        part = self.part(part_id)
        if part is None:
            return []
        loaded = self.geometry.get(part.source.sha256)
        leaf = loaded.leaf_at(part.source.assembly_path) if loaded is not None else None
        if loaded is None or leaf is None:
            return []
        world = part_world_transform(part, self.world())
        return [face.transformed(world) for face in loaded.product_of(leaf).faces]

    def joint_displays(self) -> list[JointDisplay]:
        """World frame and axis of every joint whose parent is a link (joints at zero)."""
        world = self.world()
        displays: list[JointDisplay] = []
        for joint in self.model.joints:
            parent = world.get(joint.parent)
            if parent is None:
                continue
            frame = parent @ matrix_from_pose(joint.origin)
            axis = (0.0, 0.0, 0.0)
            if joint.type != JointType.FIXED:
                a = frame[:3, :3] @ np.asarray(joint.axis, dtype=np.float64)
                norm = float(np.linalg.norm(a))
                if norm > 0.0:
                    axis = (float(a[0] / norm), float(a[1] / norm), float(a[2] / norm))
            displays.append(JointDisplay(joint.id, frame, axis))
        return displays

    # -- edits ---------------------------------------------------------------------------

    def add_step(self, loaded: LoadedStep, original: Path) -> list[UUID]:
        """Add one unassigned part per placed leaf of a loaded STEP file.

        The file is copied into ``assets/`` now if the project has a directory, otherwise
        when it is first saved. Undoing the import removes the parts; the geometry and the
        asset copy stay (unused assets are cleaned up on save).
        """
        if self.project_dir is not None:
            asset, digest = add_asset(self.project_dir, original)
        else:
            digest = loaded.sha256
            asset = asset_name(original, digest)
            self.pending_assets[asset] = original
        self.geometry[digest] = loaded
        parts = candidate_parts(loaded, asset, digest, str(original.resolve()))
        self.execute(f"Import {original.name}", lambda model: model.parts.extend(parts))
        return [part.id for part in parts]
