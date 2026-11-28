"""The internal robot model (design doc sections 5 and 7).

A robot is a tree of links joined by joints, plus optional loop-closure constraints. Parts
are pieces of geometry placed in a link; a link's mass properties come from its parts unless
the link carries a manual override.

Rules that hold throughout:

* Everything is in SI: metres, kilograms, seconds, radians.
* Links, joints, parts and loop constraints are identified by stable UUIDs and refer to each
  other by ID. Names are user-editable labels, not keys.
* Joint frames are numeric and authoritative. A snap hint records where a frame came from
  and is never used to recompute it.
* Only inputs are stored. Computed mass properties, tessellations and B-Rep shapes are
  derived data and live in the cache.
* The model checks structure (types and shapes). Semantic checks such as a single root,
  positive mass or sane limits are done by ``rigidforge.core.validation``, so that a bad
  file can still be loaded and its problems reported.
"""

from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from rigidforge.core.extensions import Extensions
from rigidforge.core.geometry import IDENTITY_QUAT, InertiaTensor, Pose, Quat, Vec3

SCHEMA_VERSION = 8
"""Current project schema version. Bump it and add a migration when the layout changes."""


class _Model(BaseModel):
    """Base for core models: unknown fields are errors, assignments are validated."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)


def _new_id() -> UUID:
    return uuid4()


# --- Parts -------------------------------------------------------------------------------


class SourceKind(StrEnum):
    STEP = "step"
    MESH = "mesh"


class PartSource(_Model):
    """Where a part's geometry comes from: a file copied into the project's ``assets/``.

    ``scale_to_si`` is applied to the geometry at the import boundary (0.001 for a file in
    millimetres). ``assembly_path`` locates the part inside a STEP assembly by product name
    and instance index; it is empty for a single-solid file or a mesh.
    """

    kind: SourceKind
    asset: str
    """Path relative to the project's ``assets/`` directory."""
    sha256: str
    scale_to_si: float = 1.0
    assembly_path: list[str] = Field(default_factory=list[str])
    original_path: str | None = None
    """Absolute path of the file when it was imported. A hint for refresh only."""


class MirrorPlane(_Model):
    """A mirror about a plane in the part file's own coordinates, baked into the geometry."""

    point: Vec3 = (0.0, 0.0, 0.0)
    normal: Vec3


class Density(_Model):
    """Mass from geometry at a uniform density in kg/m³."""

    kind: Literal["density"] = "density"
    density: float
    material: UUID | None = None
    """The library material this density comes from (schema 6), or ``None`` for a typed
    value. ``density`` stays authoritative; it is refreshed whenever the material changes
    (``core.edits.set_material``)."""


class MeasuredMass(_Model):
    """Mass from a scale. Sets an effective density so the computed mass matches.

    Inertia scales with the measured mass at fixed shape; the CoM comes from geometry.
    """

    kind: Literal["measured_mass"] = "measured_mass"
    mass: float


class Massless(_Model):
    """No mass of its own: geometry for display or collision only.

    Used for the other parts of an assembly whose mass properties come from one override.
    """

    kind: Literal["massless"] = "massless"


type MassSource = Annotated[Density | MeasuredMass | Massless, Field(discriminator="kind")]


class InertialOverride(_Model):
    """Mass properties given directly (for example from a datasheet), replacing geometry.

    ``com`` is in the owner's frame (the part file frame for a part, the link frame for a
    link). The tensor is about the CoM, expressed in a frame at ``com`` rotated by
    ``orientation`` (scalar-first quaternion) relative to the owner's frame.
    """

    mass: float
    com: Vec3
    inertia: InertiaTensor
    orientation: Quat = IDENTITY_QUAT
    source: str | None = None
    """Free text recording where the numbers came from."""


class CollisionShape(StrEnum):
    """What a part's collision geometry is (schema version 8, M3 task 4)."""

    MESH = "mesh"
    """The part's mesh as it is (the only choice before version 8)."""
    HULL = "hull"
    """One convex hull of the mesh."""
    PIECES = "pieces"
    """Convex pieces from coacd's approximate convex decomposition."""


DEFAULT_COLLISION_THRESHOLD = 0.05
"""coacd's concavity threshold: lower follows concave shapes more closely, with more pieces."""
MIN_COLLISION_THRESHOLD = 0.01
MAX_COLLISION_THRESHOLD = 1.0


class Part(_Model):
    """A piece of geometry placed in a link.

    ``placement`` puts the part file's frame in its link's frame. A part with no link is an
    imported candidate not yet assigned. Several parts may share one source (instancing).

    ``visual`` and ``collision`` say whether the part's mesh goes into the exported visual
    and collision geometry. They do not affect mass (use the ``Massless`` mass source for
    that), so a screw can add mass without adding a mesh. Added in schema version 2.
    ``collision_shape`` says what the collision geometry is (version 8).
    """

    id: UUID = Field(default_factory=_new_id)
    name: str
    source: PartSource
    link: UUID | None = None
    placement: Pose = Field(default_factory=Pose)
    mirror: MirrorPlane | None = None
    mass: MassSource | None = None
    inertial_override: InertialOverride | None = None
    material: str | None = None
    visual: bool = True
    collision: bool = True
    collision_shape: CollisionShape = CollisionShape.HULL
    """Schema version 8: new parts collide as one convex hull; migrated parts keep their mesh."""
    collision_threshold: float = Field(
        default=DEFAULT_COLLISION_THRESHOLD,
        ge=MIN_COLLISION_THRESHOLD,
        le=MAX_COLLISION_THRESHOLD,
    )
    """coacd's concavity threshold, used by ``CollisionShape.PIECES``."""


# --- Links, joints and loop constraints ---------------------------------------------------


class Link(_Model):
    """A rigid body. Its mass properties come from its parts unless overridden.

    ``placement`` is where the link's frame sits in the world while the link has no parent
    joint (schema version 3). A jointed link is placed by its joint, and ``placement`` is
    kept unused, so deleting the joint puts the link back where it was.
    """

    id: UUID = Field(default_factory=_new_id)
    name: str
    placement: Pose = Field(default_factory=Pose)
    joint_origins: "list[JointOrigin]" = Field(default_factory=lambda: list[JointOrigin]())
    """Named frames on this link that joints can be built from (schema version 4)."""
    inertial_override: InertialOverride | None = None
    extensions: Extensions = Field(default_factory=Extensions)


class JointType(StrEnum):
    FIXED = "fixed"
    REVOLUTE = "revolute"
    CONTINUOUS = "continuous"
    PRISMATIC = "prismatic"


class JointLimits(_Model):
    """Position limits (rad or m), effort (N·m or N) and velocity (rad/s or m/s)."""

    lower: float
    upper: float
    effort: float | None = None
    velocity: float | None = None


class JointDynamics(_Model):
    damping: float = 0.0
    friction: float = 0.0


class SnapHint(_Model):
    """Where a joint frame was snapped from: a hint only, never authoritative.

    B-Rep face indices are not stable across CAD re-exports, so a hint may fail to
    re-resolve; the numeric frame is kept regardless.
    """

    part: UUID
    face_index: int
    feature: str
    """A short signature of the snapped feature, for example ``"cylinder r=0.0035"``."""


class JointOrigin(_Model):
    """A named frame on a link, from which joints can be built (after Fusion 360's Joint
    Origin; schema version 4).

    Inputs are stored, the frame is derived (``core.joint_origins.joint_origin_frame``):
    ``snapped`` is the frame where it was snapped (in the link frame), and ``adjust`` is the
    rotation and shift of the frame relative to it, in the snapped frame (the same way a
    link's geometry is oriented relative to its CAD import), so the frame is
    ``snapped @ adjust``. ``snap_hint`` records the face it was snapped from (a hint only).
    """

    id: UUID = Field(default_factory=_new_id)
    name: str
    snapped: Pose = Field(default_factory=Pose)
    adjust: Pose = Field(default_factory=Pose)
    snap_hint: SnapHint | None = None


class Joint(_Model):
    """Connects a parent link to a child link.

    ``origin`` is the joint frame in the parent link's frame, and ``child_anchor`` is the
    joint frame in the child link's frame (schema version 3; identity, the default, means
    the child link's frame is the joint frame). At position ``q`` the child link sits at
    ``T_parent @ origin @ motion(q) @ inv(child_anchor)``, so a mate is two poses and the
    child's own geometry is never rewritten. ``axis`` is a direction in the joint frame
    (ignored for fixed joints).
    """

    id: UUID = Field(default_factory=_new_id)
    name: str
    type: JointType
    parent: UUID
    child: UUID
    origin: Pose = Field(default_factory=Pose)
    child_anchor: Pose = Field(default_factory=Pose)
    axis: Vec3 = (0.0, 0.0, 1.0)
    limits: JointLimits | None = None
    dynamics: JointDynamics | None = None
    snap_hint: SnapHint | None = None
    """Where ``origin`` was snapped from on the parent (a hint only)."""
    child_snap_hint: SnapHint | None = None
    """Where ``child_anchor`` was snapped from on the child (a hint only; schema version 3)."""
    parent_origin: UUID | None = None
    """A joint origin on the parent link that ``origin`` follows (linked; schema version 4)."""
    child_origin: UUID | None = None
    """A joint origin on the child link that ``child_anchor`` follows (linked)."""
    child_origin_adjust: Pose = Field(default_factory=Pose)
    """How the child's joint origin sits relative to the joint frame when mated (flip,
    rotation and offset from the joint dialog): ``child_anchor = frame(child_origin) @
    inv(child_origin_adjust)``."""
    extensions: Extensions = Field(default_factory=Extensions)


class LoopConstraintType(StrEnum):
    CONNECT = "connect"
    """Ball-joint style: the two frames' origins coincide."""
    WELD = "weld"
    """The two frames coincide fully."""


class LoopConstraint(_Model):
    """Closes a kinematic loop between two links. URDF cannot express this; MJCF and SDF can.

    Each frame is given in its own link's frame.
    """

    id: UUID = Field(default_factory=_new_id)
    name: str
    type: LoopConstraintType
    link_a: UUID
    link_b: UUID
    frame_a: Pose = Field(default_factory=Pose)
    frame_b: Pose = Field(default_factory=Pose)
    extensions: Extensions = Field(default_factory=Extensions)


# --- Measured groups ---------------------------------------------------------------------


class MassShare(StrEnum):
    """How a measured group's mass is shared among its parts."""

    SAME_DENSITY = "same_density"
    """One density for every part: the mass divided by their total volume (the default)."""
    SCALE_DENSITIES = "scale_densities"
    """Each part's own density (its density, or a measured mass's effective density), all
    scaled by one factor so the parts add up to the measured mass."""


class Material(_Model):
    """A named density in the project's material library (schema 6, M2 task 20)."""

    id: UUID = Field(default_factory=_new_id)
    name: str
    density: float
    """kg/m³."""
    note: str = ""


class MeasuredGroup(_Model):
    """Parts weighed together on a scale, for example a servo's 16 sub-parts (schema 5).

    The group's ``mass`` (kg) replaces its members' own mass sources when mass properties
    are computed; ``share`` says how it is divided. A part belongs to at most one group.
    """

    id: UUID = Field(default_factory=_new_id)
    name: str
    parts: list[UUID] = Field(default_factory=list[UUID])
    mass: float
    share: MassShare = MassShare.SAME_DENSITY
    extensions: Extensions = Field(default_factory=Extensions)


class LinkGroup(_Model):
    """A named folder of links in the project tree, for example "leg 1" holding a coxa,
    femur and tibia link (schema 7, M2 task 26). Organisational only: exporters ignore it.
    A link is in at most one group; a group need not follow the joint tree."""

    id: UUID = Field(default_factory=_new_id)
    name: str
    links: list[UUID] = Field(default_factory=list[UUID])
    extensions: Extensions = Field(default_factory=Extensions)


# --- Robot -------------------------------------------------------------------------------


class RobotModel(_Model):
    """The whole robot. Lists keep their order, so saved files diff cleanly."""

    schema_version: int = SCHEMA_VERSION
    name: str
    links: list[Link] = Field(default_factory=list[Link])
    joints: list[Joint] = Field(default_factory=list[Joint])
    parts: list[Part] = Field(default_factory=list[Part])
    loop_constraints: list[LoopConstraint] = Field(default_factory=list[LoopConstraint])
    mass_groups: list[MeasuredGroup] = Field(default_factory=list[MeasuredGroup])
    materials: list[Material] = Field(default_factory=list[Material])
    """The project's material library (schema 6); new GUI projects and migrated files
    start with ``core.materials.preset_materials``."""
    link_groups: list[LinkGroup] = Field(default_factory=list[LinkGroup])
    """Named groups of links shown as folders in the tree (schema 7); organisational only."""
    extensions: Extensions = Field(default_factory=Extensions)

    def mass_group_of(self, part_id: UUID) -> "MeasuredGroup | None":
        """The measured group this part belongs to, if any."""
        return next((g for g in self.mass_groups if part_id in g.parts), None)

    def link_group_of(self, link_id: UUID) -> "LinkGroup | None":
        """The link group this link belongs to, if any."""
        return next((g for g in self.link_groups if link_id in g.links), None)

    def link_group(self, group_id: UUID) -> LinkGroup:
        """Return the link group with this ID. Raises ``KeyError`` if there is none."""
        for group in self.link_groups:
            if group.id == group_id:
                return group
        raise KeyError(group_id)

    def link(self, link_id: UUID) -> Link:
        """Return the link with this ID. Raises ``KeyError`` if there is none."""
        for link in self.links:
            if link.id == link_id:
                return link
        raise KeyError(link_id)

    def joint(self, joint_id: UUID) -> Joint:
        """Return the joint with this ID. Raises ``KeyError`` if there is none."""
        for joint in self.joints:
            if joint.id == joint_id:
                return joint
        raise KeyError(joint_id)

    def part(self, part_id: UUID) -> Part:
        """Return the part with this ID. Raises ``KeyError`` if there is none."""
        for part in self.parts:
            if part.id == part_id:
                return part
        raise KeyError(part_id)

    def parts_of(self, link_id: UUID) -> list[Part]:
        """Parts assigned to a link, in model order."""
        return [p for p in self.parts if p.link == link_id]

    def child_joints(self, link_id: UUID) -> list[Joint]:
        """Joints whose parent is this link, in model order."""
        return [j for j in self.joints if j.parent == link_id]


Link.model_rebuild()
