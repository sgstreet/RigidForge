"""The open project in the GUI: the model, its loaded geometry, undo, and change notification.

``ProjectDocument`` owns the ``RobotModel`` and emits ``changed`` after every change. Edits go
through ``execute(text, edit)``, which runs the edit on a copy and pushes an undoable
``ModelCommand`` (``rigidforge.ui.commands``) onto ``undo_stack``. Never mutate ``model``
directly from the UI: it would bypass undo.

Geometry: imported files are tessellated in worker processes (``rigidforge.jobs``). The
resulting ``LoadedStep`` is kept by file sha256, which is also the key of the file's copy in
``assets/``, so a part finds its mesh through ``PartSource.sha256`` and ``assembly_path``.
Without a project directory, copies wait in ``pending_assets`` until the first save (task 11).
"""

from collections.abc import Callable
from enum import StrEnum
from pathlib import Path
from uuid import UUID

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QUndoStack

from rigidforge.core.kinematics import link_world_transforms, part_world_transform
from rigidforge.core.model import Joint, Link, Part, RobotModel
from rigidforge.core.project import add_asset, asset_name
from rigidforge.importers.faces import FaceInfo
from rigidforge.importers.step import candidate_parts
from rigidforge.jobs import LoadedStep
from rigidforge.ui.commands import ModelCommand
from rigidforge.viewport.scene import PartDisplay


class ItemKind(StrEnum):
    LINK = "link"
    JOINT = "joint"
    PART = "part"


class ProjectDocument(QObject):
    """The model being edited, plus the geometry loaded for it."""

    changed = Signal()

    def __init__(self, project_dir: Path | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.project_dir = project_dir
        name = project_dir.stem if project_dir is not None else "robot"
        self.model = RobotModel(name=name or "robot")
        self.geometry: dict[str, LoadedStep] = {}
        self.pending_assets: dict[str, Path] = {}
        """Asset name to source file, for files imported before the project had a directory."""
        self.undo_stack = QUndoStack(self)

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
        result = edit(after)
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
        return None

    def part(self, part_id: UUID) -> Part | None:
        return next((p for p in self.model.parts if p.id == part_id), None)

    def link(self, link_id: UUID) -> Link | None:
        return next((lk for lk in self.model.links if lk.id == link_id), None)

    def joint(self, joint_id: UUID) -> Joint | None:
        return next((j for j in self.model.joints if j.id == joint_id), None)

    def all_ids(self) -> set[UUID]:
        m = self.model
        return {x.id for x in m.links} | {x.id for x in m.joints} | {x.id for x in m.parts}

    def parts_of_link(self, link_id: UUID) -> list[Part]:
        return [p for p in self.model.parts if p.link == link_id]

    def unassigned_parts(self) -> list[Part]:
        links = {link.id for link in self.model.links}
        return [p for p in self.model.parts if p.link is None or p.link not in links]

    def display_name(self, item_id: UUID) -> str:
        item = self.part(item_id) or self.link(item_id) or self.joint(item_id)
        return item.name if item is not None else str(item_id)

    # -- geometry ------------------------------------------------------------------------

    def part_displays(self) -> list[PartDisplay]:
        """Every part whose geometry is loaded, placed with the joints at zero."""
        world = link_world_transforms(self.model)
        displays: list[PartDisplay] = []
        for part in self.model.parts:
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
        part = self.part(part_id)
        if part is None:
            return None
        loaded = self.geometry.get(part.source.sha256)
        leaf = loaded.leaf_at(part.source.assembly_path) if loaded is not None else None
        if loaded is None or leaf is None:
            return None
        faces = loaded.product_of(leaf).faces
        if not 0 <= face_id < len(faces):
            return None
        world = part_world_transform(part, link_world_transforms(self.model))
        return faces[face_id].transformed(world)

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
