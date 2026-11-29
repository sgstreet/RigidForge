"""Id lookups into a model that stay fast on a large assembly (M4 task 5).

The app looks items up by id all the time: the project tree asks for each part's material
and visibility, panels for the selected items. A search through ``model.parts`` per call
made one edit of a 5000-part model take 10 s in the GUI. ``ModelIndex`` keeps dicts by id
and rebuilds them when the model changes: a new model object (every edit and undo puts one
in place), a list replaced, or a list grown or shrunk in place.
"""

from typing import Any
from uuid import UUID

from rigidforge.core.model import Joint, Link, Part, RobotModel


class ModelIndex:
    def __init__(self) -> None:
        self._key: tuple[Any, ...] = ()
        self._model: RobotModel | None = None
        self._parts: dict[UUID, Part] = {}
        self._links: dict[UUID, Link] = {}
        self._joints: dict[UUID, Joint] = {}

    def _fresh(self, model: RobotModel) -> None:
        parts, links, joints = model.parts, model.links, model.joints
        key = (id(parts), len(parts), id(links), len(links), id(joints), len(joints))
        if model is self._model and key == self._key:
            return
        self._model = model
        self._key = key
        self._parts = {p.id: p for p in parts}
        self._links = {lk.id: lk for lk in links}
        self._joints = {j.id: j for j in joints}

    def part(self, model: RobotModel, part_id: UUID) -> Part | None:
        self._fresh(model)
        return self._parts.get(part_id)

    def link(self, model: RobotModel, link_id: UUID) -> Link | None:
        self._fresh(model)
        return self._links.get(link_id)

    def joint(self, model: RobotModel, joint_id: UUID) -> Joint | None:
        self._fresh(model)
        return self._joints.get(joint_id)
