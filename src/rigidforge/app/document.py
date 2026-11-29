"""The open project: the model, its loaded geometry, undo, and change notification.

``Document`` owns the ``RobotModel`` and emits ``on_changed`` after every change. Edits go
through ``execute(text, edit)``, which runs the edit on a copy and pushes an undoable
``Step`` (``rigidforge.app.undo``) onto ``undo_stack``. Never mutate ``model`` directly
from a front end: it would bypass undo. The Qt GUI's ``ui.document.ProjectDocument`` adds
Qt signals.

Geometry: imported files are tessellated in worker processes (``rigidforge.jobs``). The
resulting ``LoadedStep`` is kept by file sha256, which is also the key of the file's copy in
``assets/``, so a part finds its mesh through ``PartSource.sha256`` and ``assembly_path``.
Without a project directory (or while it is open read-only), copies wait in
``pending_assets`` until the first save.

Saving and opening (task 13): ``save_to(directory)`` writes ``project.json`` and the asset
copies and marks the undo stack clean; ``reset(...)`` replaces everything with an opened
project, whose geometry the window then loads from ``assets/`` in worker processes and
hands back through ``add_geometry``.
"""

from collections.abc import Callable, Iterable
from enum import StrEnum
from pathlib import Path
from uuid import UUID

import numpy as np
from numpy.typing import NDArray

from rigidforge.app.action_log import action
from rigidforge.app.events import Event
from rigidforge.app.model_index import ModelIndex
from rigidforge.app.scene import JointDisplay, PartDisplay
from rigidforge.app.undo import Step, UndoStack, snapshot
from rigidforge.core.joint_origins import find_joint_origin, joint_origin_frame
from rigidforge.core.kinematics import link_world_transforms, part_world_transform
from rigidforge.core.materials import preset_materials
from rigidforge.core.model import (
    Joint,
    JointOrigin,
    JointType,
    Link,
    LinkGroup,
    LoopConstraint,
    Part,
    RobotModel,
)
from rigidforge.core.model_diff import describe_changes
from rigidforge.core.project import (
    ProjectError,
    add_asset,
    asset_name,
    asset_path,
    copy_asset,
    remove_unused_assets,
    save_project,
)
from rigidforge.core.transforms import matrix_from_pose
from rigidforge.importers.faces import FaceInfo
from rigidforge.importers.step import CadMaterial, candidate_parts
from rigidforge.importers.tessellation import FaceMesh
from rigidforge.jobs import LoadedStep
from rigidforge.physics.live import ModelMass, model_mass_properties, unit_key
from rigidforge.physics.mass import UnitMassProperties


class ItemKind(StrEnum):
    LINK = "link"
    JOINT = "joint"
    PART = "part"
    JOINT_ORIGIN = "joint_origin"
    LINK_GROUP = "link_group"
    LOOP_CONSTRAINT = "loop_constraint"


class Document:
    """The model being edited, plus the geometry loaded for it."""

    def __init__(self, project_dir: Path | None = None) -> None:
        self.on_changed = Event[()]()
        """The model or its loaded geometry changed."""
        self.on_pose_changed = Event[()]()
        """The joint preview positions changed (not a model edit; task 12)."""
        self.project_dir = project_dir
        name = project_dir.stem if project_dir is not None else "robot"
        self.model = RobotModel(name=name or "robot", materials=preset_materials())
        self.geometry: dict[str, LoadedStep] = {}
        self.pending_assets: dict[str, Path] = {}
        self._index = ModelIndex()
        """Id lookups into ``model`` (M4 task 5)."""
        """Asset name to source file, for files imported before the project had a directory."""
        self.undo_stack = UndoStack(self.set_model)
        self.units: dict[str, UnitMassProperties] = {}
        """Unit-density geometry results by ``physics.live.unit_key`` (task 11), computed
        once per product in the import worker. In memory; the on-disk cache comes with
        saving (task 13)."""
        self.unit_errors: dict[str, str] = {}
        self.read_only = False
        """Opened read-only (a newer schema, or another process holds the lock): Save must
        go to a new directory."""
        self.disk_hash: str | None = None
        """sha256 of ``project.json`` as last read or written, to notice outside edits."""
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
            self.on_pose_changed.emit()

    def set_joint_position(self, joint_id: UUID, value: float) -> None:
        self.set_joint_positions({**self.joint_positions, joint_id: value})

    # -- opening and saving (task 13) -----------------------------------------------------

    def reset(
        self,
        project_dir: Path | None,
        model: RobotModel | None = None,
        disk_hash: str | None = None,
        read_only: bool = False,
    ) -> None:
        """Start over with an opened (or new, empty) project: no geometry, no undo history,
        joints at zero."""
        self.project_dir = project_dir
        name = project_dir.stem if project_dir is not None else "robot"
        self.model = (
            model
            if model is not None
            else RobotModel(name=name or "robot", materials=preset_materials())
        )
        self.disk_hash = disk_hash
        self.read_only = read_only
        self.geometry.clear()
        self.pending_assets.clear()
        self.units.clear()
        self.unit_errors.clear()
        self.undo_stack.clear()
        self.joint_positions = {}
        self.on_changed.emit()
        self.on_pose_changed.emit()

    def replace_model(self, text: str, model: RobotModel) -> None:
        """Replace the whole model as one undoable step (recovered edits)."""
        before = snapshot(self.model)
        action(f"edit: {text}", *describe_changes(before, model))
        self.undo_stack.push(Step(text, before, snapshot(model)))

    def geometry_sources(self) -> dict[str, tuple[str, float]]:
        """Asset name and scale by sha256, for every source file whose geometry is not
        loaded yet."""
        needed: dict[str, tuple[str, float]] = {}
        for part in self.model.parts:
            src = part.source
            if src.sha256 not in self.geometry:
                needed.setdefault(src.sha256, (src.asset, src.scale_to_si))
        return needed

    def add_geometry(self, loaded: LoadedStep, sha256: str | None = None) -> None:
        """Geometry loaded for an opened project (no model change, no undo step), kept
        under ``sha256`` (the parts' key; default the file's own hash)."""
        self.geometry[sha256 or loaded.sha256] = loaded
        self.on_changed.emit()

    def history_assets(self) -> set[str]:
        """Assets used by the model or any model in the undo history."""
        used = {p.source.asset for p in self.model.parts}
        for step in self.undo_stack.steps():
            for model in (step.before, step.after):
                used.update(p.source.asset for p in model.parts)
        return used

    def save_to(self, directory: Path) -> list[str]:
        """Save the project into ``directory`` (created if needed) and mark it clean.

        Copies every asset the model or its undo history uses: from the files imported
        before the project had a directory, or from the previous project directory on a
        save to a new one. Then removes asset files nothing uses any more. Returns the
        problems met (assets that could not be copied); the save goes ahead regardless.
        """
        directory.mkdir(parents=True, exist_ok=True)
        problems: list[str] = []
        needed = self.history_assets()
        old = self.project_dir
        for name in sorted(needed):
            source = self.pending_assets.get(name)
            try:
                if source is None and old is not None and old.resolve() != directory.resolve():
                    candidate = asset_path(old, name)
                    source = candidate if candidate.is_file() else None
                if source is None:
                    continue
                copy_asset(directory, name, source)
            except (OSError, ProjectError) as exc:
                problems.append(f"{name}: {exc}")
                continue
            self.pending_assets.pop(name, None)
        self.disk_hash = save_project(self.model, directory)
        remove_unused_assets(self.model, directory, keep=needed)
        self.project_dir = directory
        self.read_only = False
        self.undo_stack.set_clean()
        return problems

    # -- changing the model --------------------------------------------------------------

    def set_model(self, model: RobotModel) -> None:
        """Replace the model (used by undo/redo and when opening a project)."""
        self.model = model
        self.on_changed.emit()

    def execute[T](
        self, text: str, edit: Callable[[RobotModel], T], merge_key: str | None = None
    ) -> T:
        """Run ``edit`` on a copy of the model and push it as one undoable step.

        If the edit raises (for example ``EditError``), nothing changes and the error
        propagates. Returns what the edit returned.
        """
        before = snapshot(self.model)
        after = snapshot(self.model)
        try:
            result = edit(after)
        except Exception as exc:
            action(f"edit refused: {text}: {str(exc).splitlines()[0] if str(exc) else exc!r}")
            raise
        action(f"edit: {text}", *describe_changes(before, after))
        self.undo_stack.push(Step(text, before, after, merge_key))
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
        if any(group.id == item_id for group in self.model.link_groups):
            return ItemKind.LINK_GROUP
        if any(c.id == item_id for c in self.model.loop_constraints):
            return ItemKind.LOOP_CONSTRAINT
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
        return self._index.part(self.model, part_id)

    def link(self, link_id: UUID) -> Link | None:
        return self._index.link(self.model, link_id)

    def joint(self, joint_id: UUID) -> Joint | None:
        return self._index.joint(self.model, joint_id)

    def link_group(self, group_id: UUID) -> LinkGroup | None:
        return next((g for g in self.model.link_groups if g.id == group_id), None)

    def loop_constraint(self, constraint_id: UUID) -> LoopConstraint | None:
        return next((c for c in self.model.loop_constraints if c.id == constraint_id), None)

    def loop_frames_world(
        self, constraint: LoopConstraint
    ) -> tuple[NDArray[np.float64], NDArray[np.float64]] | None:
        """A loop constraint's two frames in the world at the pose shown (M3 task 8)."""
        world = self.world()
        if constraint.link_a not in world or constraint.link_b not in world:
            return None
        return (
            world[constraint.link_a] @ matrix_from_pose(constraint.frame_a),
            world[constraint.link_b] @ matrix_from_pose(constraint.frame_b),
        )

    def expand_groups(self, ids: Iterable[UUID]) -> set[UUID]:
        """``ids`` with each link group replaced by its links (M2 task 26): selecting a
        group means its links to Duplicate, Hide, Isolate, highlighting and mass."""
        out: set[UUID] = set()
        for item_id in ids:
            group = self.link_group(item_id)
            out.update(group.links if group is not None else (item_id,))
        return out

    def all_ids(self) -> set[UUID]:
        m = self.model
        origins = {o.id for link in m.links for o in link.joint_origins}
        return (
            {x.id for x in m.links}
            | {x.id for x in m.joints}
            | {x.id for x in m.parts}
            | {x.id for x in m.link_groups}
            | {x.id for x in m.loop_constraints}
            | origins
        )

    def parts_of_link(self, link_id: UUID) -> list[Part]:
        return [p for p in self.model.parts if p.link == link_id]

    def unassigned_parts(self) -> list[Part]:
        links = {link.id for link in self.model.links}
        return [p for p in self.model.parts if p.link is None or p.link not in links]

    def display_name(self, item_id: UUID) -> str:
        item = (
            self.part(item_id)
            or self.link(item_id)
            or self.joint(item_id)
            or self.link_group(item_id)
            or self.loop_constraint(item_id)
        )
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
                    edges=product.edges,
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

    def cad_material(self, part_id: UUID) -> CadMaterial | None:
        """The material the part's STEP file gives it (M2 task 21), or ``None`` when the file
        gives none or its geometry is not loaded."""
        part = self.part(part_id)
        loaded = self.geometry.get(part.source.sha256) if part is not None else None
        leaf = loaded.leaf_at(part.source.assembly_path) if loaded and part else None
        return loaded.product_of(leaf).material if loaded and leaf else None

    def geometry_loaded(self, part_id: UUID) -> bool:
        part = self.part(part_id)
        return part is not None and part.source.sha256 in self.geometry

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
        if self.project_dir is not None and not self.read_only:
            asset, digest = add_asset(self.project_dir, original)
        else:
            digest = loaded.sha256
            asset = asset_name(original, digest)
            self.pending_assets[asset] = original
        self.geometry[digest] = loaded
        parts = candidate_parts(loaded, asset, digest, str(original.resolve()))
        self.execute(f"Import {original.name}", lambda model: model.parts.extend(parts))
        return [part.id for part in parts]
