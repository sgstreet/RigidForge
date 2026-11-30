"""Import, save and export wiring shared by the CLI and scripts (M1 task 12).

Headless: nothing here imports Qt, pyvista or VTK. The steps are

1. :func:`build_project` reads a STEP or mesh file, builds a tree model from a
   :class:`BuildSpec` (or a default star of fixed joints), and saves a ``*.rforge`` project
   (a single file or a folder, ``core.store``) with the source file copied in;
2. :func:`compute_link_masses` recomputes every link's mass properties from the project's own
   assets (derived data is never stored);
3. :func:`export_project` writes URDF, MJCF, SDF and USD from the model and those masses.

Every step that reads geometry takes a :class:`ProjectAssets`: asset names mapped to local
files, plus the folder collision results are cached in. It does not care whether the files
came from a folder's ``assets/``, a single file's extracted copies or imports not saved yet
(issue #9: before it, these functions took a project folder).

Exports depend only on the saved model and the copied assets, so a project exported after a
reload gives the same bytes as the one exported straight after the build.

Frames: a spec places joints in the import root frame ("world"). The root link's frame is the
import frame; every other link's frame is its joint frame at zero position.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict, Field

from rigidforge import collision_cache
from rigidforge.core.colour import linear_to_srgb
from rigidforge.core.extensions import Extensions, MjcfExtension, MjcfPositionActuator
from rigidforge.core.geometry import Pose, Quat, Vec3
from rigidforge.core.model import (
    CollisionShape,
    Density,
    Joint,
    JointDynamics,
    JointLimits,
    JointType,
    Link,
    Massless,
    Part,
    RobotModel,
    SourceKind,
)
from rigidforge.core.project import ASSETS_DIR, atomic_write_bytes
from rigidforge.core.store import FileStore, FolderStore, Opened, ProjectStore
from rigidforge.core.transforms import matrix_from_pose, pose_from_matrix
from rigidforge.core.validation import Severity, validate
from rigidforge.exporters.common import MeshRef
from rigidforge.exporters.mesh_files import (
    MESH_SUFFIX,
    DaeGeometry,
    DaeNode,
    MeshFormat,
    dae_bytes,
    dae_scene_bytes,
    stl_bytes,
)
from rigidforge.exporters.mjcf import export_mjcf
from rigidforge.exporters.sdf import export_sdf
from rigidforge.exporters.urdf import export_urdf
from rigidforge.importers import mesh as mesh_importer
from rigidforge.importers import step as step_importer
from rigidforge.importers.tessellation import (
    DEFAULT_ANGULAR_DEFLECTION,
    DEFAULT_LINEAR_DEFLECTION,
    tessellate,
)
from rigidforge.physics.brep import brep_unit_mass_properties
from rigidforge.physics.collision import (
    CollisionError,
    ConvexPiece,
    collision_geometry,
)
from rigidforge.physics.inertia import MassProperties
from rigidforge.physics.live import model_mass_properties, unit_key
from rigidforge.physics.mass import (
    MassPropertiesError,
    UnitMassProperties,
)
from rigidforge.physics.mesh import mesh_unit_mass_properties
from rigidforge.physics.mirror import MirrorError, mirror_mesh, mirror_shape

__all__ = [
    "DEFAULT_DENSITY",
    "BuildError",
    "BuildSpec",
    "ExportResult",
    "LinkMeshes",
    "ProjectAssets",
    "build_model",
    "build_project",
    "check_mjcf",
    "compute_link_masses",
    "export_project",
    "link_meshes",
    "load_spec",
]

DEFAULT_DENSITY = 1000.0
"""kg/m³ used when a spec gives none. A placeholder; real designs set density or mass."""

STEP_SUFFIXES = frozenset({".step", ".stp"})


class BuildError(Exception):
    """The input, the spec or the model cannot be turned into a project or an export."""


# --- Spec --------------------------------------------------------------------------------


class _Spec(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LinkSpec(_Spec):
    name: str
    parts: list[str]
    """Leaf names: the instance path joined by ``/`` for STEP, the object name for a mesh."""


class PoseSpec(_Spec):
    xyz: Vec3 = (0.0, 0.0, 0.0)
    quat: Quat = (1.0, 0.0, 0.0, 0.0)


class JointSpec(_Spec):
    name: str
    type: JointType
    parent: str
    child: str
    origin: PoseSpec = Field(default_factory=PoseSpec)
    """Joint frame in the import root frame (metres)."""
    axis: Vec3 = (0.0, 0.0, 1.0)
    """Axis in the joint frame."""
    limits: JointLimits | None = None
    dynamics: JointDynamics | None = None
    position_actuator: MjcfPositionActuator | None = None


class BuildSpec(_Spec):
    """How to turn an imported file into a robot.

    The first link is the root. Every leaf must be assigned to exactly one link. Without
    links and joints, :func:`build_model` makes one link per leaf joined by fixed joints.
    """

    name: str | None = None
    scale_to_si: float | None = None
    density: float = DEFAULT_DENSITY
    densities: dict[str, float] = Field(default_factory=dict[str, float])
    """Per-leaf density overrides (kg/m³), keyed by leaf name."""
    links: list[LinkSpec] = Field(default_factory=list[LinkSpec])
    joints: list[JointSpec] = Field(default_factory=list[JointSpec])


def load_spec(path: Path) -> BuildSpec:
    """Read a JSON build spec. Raises :class:`BuildError` for an unreadable or invalid file."""
    try:
        return BuildSpec.model_validate_json(path.read_bytes())
    except (OSError, ValueError) as exc:
        raise BuildError(f"cannot read spec {path}: {exc}") from exc


# --- Build -------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Leaf:
    name: str
    part: Part
    """The unassigned candidate part, placed in the import frame."""


def _read_leaves(source: Path, scale_to_si: float | None, asset: str, sha: str) -> list[_Leaf]:
    suffix = source.suffix.lower()
    try:
        if suffix in STEP_SUFFIXES:
            imported = step_importer.read_step(source, scale_to_si=scale_to_si)
            parts = step_importer.candidate_parts(imported, asset, sha, str(source.resolve()))
            names = ["/".join(leaf.path) or imported.root_name for leaf in imported.leaves]
        elif suffix in mesh_importer.MESH_SUFFIXES:
            mesh = mesh_importer.read_mesh(source, scale_to_si=scale_to_si)
            parts = mesh_importer.candidate_parts(mesh, asset, sha, str(source.resolve()))
            names = [obj.name for obj in mesh.objects]
        else:
            raise BuildError(f"unsupported input format {suffix!r}")
    except (step_importer.StepImportError, mesh_importer.MeshImportError, MirrorError) as exc:
        raise BuildError(str(exc)) from exc
    leaves = [_Leaf(n, p) for n, p in zip(names, parts, strict=True)]
    if len({n for n in names}) != len(names):
        raise BuildError(f"{source}: leaf names are not unique: {names}")
    return leaves


def _default_structure(leaves: Sequence[_Leaf]) -> tuple[list[LinkSpec], list[JointSpec]]:
    links = [LinkSpec(name=leaf.name.replace("/", "_"), parts=[leaf.name]) for leaf in leaves]
    if len({link.name for link in links}) != len(links):
        raise BuildError("leaf names collide once '/' is replaced; pass a spec")
    joints: list[JointSpec] = []
    for leaf, link in zip(leaves[1:], links[1:], strict=True):
        joints.append(
            JointSpec(
                name=f"{links[0].name}_to_{link.name}",
                type=JointType.FIXED,
                parent=links[0].name,
                child=link.name,
                origin=PoseSpec(xyz=leaf.part.placement.xyz, quat=leaf.part.placement.quat),
            )
        )
    return links, joints


def _world_frames(
    links: Sequence[LinkSpec], joints: Sequence[JointSpec]
) -> dict[str, NDArray[np.float64]]:
    """World (import frame) matrix of each link: identity for the root, joint frame otherwise."""
    if not links:
        raise BuildError("spec has no links")
    names = [link.name for link in links]
    if len(set(names)) != len(names):
        raise BuildError(f"duplicate link names in spec: {names}")
    world: dict[str, NDArray[np.float64]] = {links[0].name: np.eye(4)}
    pending = list(joints)
    while pending:
        progressed = False
        for js in list(pending):
            if js.parent in world and js.child not in world:
                world[js.child] = matrix_from_pose(Pose(xyz=js.origin.xyz, quat=js.origin.quat))
                pending.remove(js)
                progressed = True
        if not progressed:
            bad = ", ".join(j.name for j in pending)
            raise BuildError(
                f"joints not reachable from root link {links[0].name!r} (or child twice): {bad}"
            )
    missing = [n for n in names if n not in world]
    if missing:
        raise BuildError(f"links not connected to the root by a joint: {missing}")
    return world


def build_model(leaves: Sequence[_Leaf], spec: BuildSpec, fallback_name: str) -> RobotModel:
    """Turn imported leaves and a spec into a model. Raises :class:`BuildError` on bad specs."""
    if spec.joints and not spec.links:
        raise BuildError("a spec with joints needs links")
    if spec.links:
        links_spec, joints_spec = list(spec.links), list(spec.joints)
    else:
        links_spec, joints_spec = _default_structure(leaves)
    world = _world_frames(links_spec, joints_spec)

    by_name = {leaf.name: leaf for leaf in leaves}
    owner: dict[str, str] = {}
    for ls in links_spec:
        for leaf_name in ls.parts:
            if leaf_name not in by_name:
                raise BuildError(f"link {ls.name!r}: no such part {leaf_name!r} in the file")
            if leaf_name in owner:
                raise BuildError(
                    f"part {leaf_name!r} is in both {owner[leaf_name]!r} and {ls.name!r}"
                )
            owner[leaf_name] = ls.name
    unassigned = [n for n in by_name if n not in owner]
    if unassigned:
        raise BuildError(f"parts not assigned to any link: {unassigned}")
    unknown = [n for n in spec.densities if n not in by_name]
    if unknown:
        raise BuildError(f"densities given for unknown parts: {unknown}")

    links = {ls.name: Link(name=ls.name) for ls in links_spec}
    parts: list[Part] = []
    for leaf in leaves:
        link_name = owner[leaf.name]
        in_world = matrix_from_pose(leaf.part.placement)
        part = leaf.part.model_copy(deep=True)
        part.name = leaf.name
        part.link = links[link_name].id
        part.placement = pose_from_matrix(np.linalg.inv(world[link_name]) @ in_world)
        part.mass = Density(density=spec.densities.get(leaf.name, spec.density))
        parts.append(part)

    joints: list[Joint] = []
    for js in joints_spec:
        if js.parent not in links or js.child not in links:
            raise BuildError(f"joint {js.name!r}: unknown parent or child link")
        in_parent = np.linalg.inv(world[js.parent]) @ world[js.child]
        extensions = Extensions()
        if js.position_actuator is not None:
            extensions = Extensions(mjcf=MjcfExtension(position_actuator=js.position_actuator))
        joints.append(
            Joint(
                name=js.name,
                type=js.type,
                parent=links[js.parent].id,
                child=links[js.child].id,
                origin=pose_from_matrix(in_parent),
                axis=js.axis,
                limits=js.limits,
                dynamics=js.dynamics,
                extensions=extensions,
            )
        )
    return RobotModel(
        name=spec.name or fallback_name,
        links=[links[ls.name] for ls in links_spec],
        joints=joints,
        parts=parts,
    )


def build_project(
    source: Path, project: Path | ProjectStore, spec: BuildSpec | None = None
) -> RobotModel:
    """Import ``source``, build the model, and save it with the source copied in.

    ``project`` is a store, or a path: a single file (``FileStore``) unless it is an existing
    folder. Raises :class:`BuildError` for input or spec problems, and for a model that
    fails validation (nothing is saved then). Mass problems surface at export time.
    """
    spec = spec or BuildSpec()
    if not source.is_file():
        raise BuildError(f"no such file: {source}")
    store = project if isinstance(project, ProjectStore) else _store_for(project)
    if store.folder:
        store.path.mkdir(parents=True, exist_ok=True)
    asset, sha, file = store.import_asset(source)
    leaves = _read_leaves(source, spec.scale_to_si, asset, sha)
    model = build_model(leaves, spec, fallback_name=_safe_name(source.stem))
    report = validate(model)
    if not report.ok:
        raise BuildError(
            "model is not valid: " + "; ".join(f"{i.code}: {i.message}" for i in report.errors)
        )
    store.save(model, {asset: file})
    return model


def _store_for(path: Path) -> ProjectStore:
    return FolderStore(path) if path.is_dir() else FileStore(path)


def _safe_name(stem: str) -> str:
    cleaned = "".join(c if c.isalnum() or c in "_-" else "_" for c in stem).strip("_")
    return cleaned or "robot"


# --- Reading the project's assets ---------------------------------------------------------


@dataclass(frozen=True)
class ProjectAssets:
    """What the geometry steps read: asset names mapped to local files, and the folder that
    collision results are cached in (``None``: computed but not cached)."""

    files: Mapping[str, Path] = field(default_factory=dict[str, Path])
    cache: Path | None = None
    """A project's ``ProjectStore.cache_dir``."""

    @classmethod
    def of(cls, opened: Opened, store: ProjectStore, cache: bool = True) -> ProjectAssets:
        """An opened project's assets, caching in its store's cache folder."""
        return cls(dict(opened.asset_files), store.cache_dir if cache else None)

    @classmethod
    def folder(cls, path: Path) -> ProjectAssets:
        """A project folder's assets: every file in its ``assets/``, caching in its
        ``cache/`` (for scripts and tests that build a folder directly)."""
        store = FolderStore(path)
        folder = store.path / ASSETS_DIR
        files = (
            {f.name: f for f in sorted(folder.iterdir()) if f.is_file()} if folder.is_dir() else {}
        )
        return cls(files, store.cache_dir)


class _Assets:
    """Reads parts' geometry from the project's assets, each file once."""

    def __init__(self, assets: ProjectAssets) -> None:
        self.files = dict(assets.files)
        self.cache = assets.cache
        self._steps: dict[tuple[str, float], Any] = {}
        self._meshes: dict[tuple[str, float], Any] = {}

    def file(self, part: Part) -> Path:
        src = part.source
        path = self.files.get(src.asset)
        if path is None:
            raise BuildError(f"part {part.name!r}: asset {src.asset!r} is not in the project")
        if not path.is_file():
            raise BuildError(f"part {part.name!r}: asset {src.asset!r} is missing ({path})")
        return path

    def _read[T](self, part: Part, read: Callable[[Path], T]) -> T:
        try:
            return read(self.file(part))
        except (step_importer.StepImportError, mesh_importer.MeshImportError, MirrorError) as exc:
            raise BuildError(f"part {part.name!r}: {exc}") from exc
        except (KeyError, IndexError) as exc:
            raise BuildError(
                f"part {part.name!r}: {part.source.assembly_path} not found in "
                f"{part.source.asset!r}"
            ) from exc

    def step_product(self, part: Part) -> Any:
        """The part's STEP product (shape in metres, mirror baked in) and its colour."""
        src = part.source
        key = (src.asset, src.scale_to_si)

        def read(file: Path) -> tuple[Any, tuple[float, float, float] | None]:
            if key not in self._steps:
                self._steps[key] = step_importer.read_step(file, scale_to_si=src.scale_to_si)
            imported = self._steps[key]
            product = imported.product_of(imported.leaf_at(src.assembly_path))
            shape = product.shape
            if part.mirror is not None:
                shape = mirror_shape(shape, part.mirror)
            return shape, product.colour

        return self._read(part, read)

    def geometry_key(self, part: Part) -> str:
        """A hex sha256 naming a part's exported mesh: the same for every part whose mesh
        file is the same. For STEP that is the product (so separate placed copies of one
        product, such as the same screw used four times, share a file), its file, scale and
        mirror; for a mesh file, the object (``physics.live.unit_key``)."""
        src = part.source
        if src.kind is not SourceKind.STEP:
            return unit_key(part)
        key = (src.asset, src.scale_to_si)

        def read(file: Path) -> str:
            if key not in self._steps:
                self._steps[key] = step_importer.read_step(file, scale_to_si=src.scale_to_si)
            return self._steps[key].leaf_at(src.assembly_path).product

        payload = {
            "sha256": src.sha256,
            "scale_to_si": src.scale_to_si,
            "product": self._read(part, read),
            "mirror": None if part.mirror is None else part.mirror.model_dump(mode="json"),
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()

    def mesh_triangles(self, part: Part) -> tuple[NDArray[np.float64], NDArray[np.int64]]:
        """The part's mesh object (metres, mirror baked in) as vertices and faces."""
        src = part.source
        key = (src.asset, src.scale_to_si)

        def read(file: Path) -> tuple[NDArray[np.float64], NDArray[np.int64]]:
            if key not in self._meshes:
                self._meshes[key] = mesh_importer.read_mesh(file, scale_to_si=src.scale_to_si)
            obj = self._meshes[key].object_named(src.assembly_path[0])
            vertices, faces = obj.vertices, obj.faces
            if part.mirror is not None:
                vertices, faces = mirror_mesh(vertices, faces, part.mirror)
            return np.asarray(vertices, np.float64), np.asarray(faces, np.int64)

        return self._read(part, read)

    def unit_properties(self, part: Part) -> UnitMassProperties:
        if part.source.kind is SourceKind.STEP:
            shape, _ = self.step_product(part)
            return brep_unit_mass_properties(shape, part.name)
        vertices, faces = self.mesh_triangles(part)
        return mesh_unit_mass_properties(vertices, faces, part.name)


# --- Masses ------------------------------------------------------------------------------


def compute_link_masses(model: RobotModel, assets: ProjectAssets) -> dict[UUID, MassProperties]:
    """Mass properties of every link in its own frame, from the project's assets.

    Uses ``physics.live.model_mass_properties``, so measured groups are shared exactly as
    the GUI shows them. Raises :class:`BuildError` for a missing asset, a part that cannot
    be found in its file, invalid mass properties, or a link with nothing to give it mass.
    """
    return _link_masses(model, _Assets(assets))


def _link_masses(model: RobotModel, assets: _Assets) -> dict[UUID, MassProperties]:
    units: dict[str, UnitMassProperties] = {}
    grouped = {pid for group in model.mass_groups for pid in group.parts}
    try:
        for part in model.parts:
            if part.inertial_override is not None:
                continue
            in_link = part.link is not None and not isinstance(part.mass, Massless)
            if not (in_link or part.id in grouped):
                continue
            key = unit_key(part)
            if key not in units:
                units[key] = assets.unit_properties(part)
        result = model_mass_properties(model, units)
    except MassPropertiesError as exc:
        raise BuildError(str(exc)) from exc
    errors = [i for i in result.issues if i.severity is Severity.ERROR]
    if errors:
        raise BuildError(errors[0].message)
    for link in model.links:
        if link.id not in result.links:
            raise BuildError(f"link {link.name!r} ({link.id}): no parts and no inertial override")
    return {link_id: link.props for link_id, link in result.links.items()}


# --- Mesh files --------------------------------------------------------------------------

MESH_DIR = "meshes"
type Rgba = tuple[float, float, float, float]


@dataclass(frozen=True)
class LinkMeshes:
    """Mesh files for an export, and the references the exporters write."""

    files: dict[str, bytes]
    """Relative path (``meshes/<name>.stl`` or ``.dae``) to file content."""
    visuals: dict[UUID, list[MeshRef]]
    """STL visuals (MJCF, and URDF when it uses STL)."""
    collisions: dict[UUID, list[MeshRef]]
    """STL collision meshes (both formats)."""
    urdf_visuals: dict[UUID, list[MeshRef]]
    """URDF visuals: the same as ``visuals``, or COLLADA files with the part colour."""
    arrays: dict[str, tuple[Any, Any]] = field(default_factory=dict[str, tuple[Any, Any]])
    """Each STL file's vertices and triangles (metres), for formats that hold their geometry
    themselves (USD, M3 task 3)."""


def link_meshes(
    model: RobotModel,
    assets: ProjectAssets,
    formats: Sequence[Format] = ("urdf", "mjcf"),
    urdf_visual_format: UrdfVisualFormat = "dae_link",
    detail: MeshDetail = "medium",
) -> LinkMeshes:
    """Mesh files for each distinct part geometry, and each link's mesh references.

    A STEP part is tessellated from its B-Rep, a mesh part is written from its own triangles
    (both in metres, in the part's own frame, mirror baked in). Parts with the same geometry
    (``_Assets.geometry_key``: for STEP, the same product of the same file, wherever it is
    placed) share one file, named after the first such part in model order plus a short
    hash of that key. A part's ``visual`` and ``collision`` flags choose where its
    reference goes; the collision mesh is the visual mesh (convex decomposition comes in
    M3). STL is written for collision meshes and MJCF visuals (MuJoCo reads no COLLADA).
    URDF visuals are STL, COLLADA files carrying the part's STEP colour
    (``urdf_visual_format="dae"``), or one COLLADA file per link holding all its visual
    parts, each placed and coloured, copies sharing one geometry (``"dae_link"``). Only
    files some reference uses are written. Parts without a link are not exported.
    ``detail`` picks the STEP tessellation tolerances (``MESH_DETAILS``); mesh-file parts
    keep their own triangles.
    """
    linear, angular = MESH_DETAILS[detail]
    return _link_meshes(model, _Assets(assets), formats, urdf_visual_format, linear, angular)


def _collision_input(part: Part, assets: _Assets) -> tuple[Any, Any]:
    """The mesh a part's hull or pieces are made from: for STEP, the B-Rep at the viewport's
    (fine) tessellation, whatever the export's mesh detail; for a mesh file, its triangles."""
    if part.source.kind is SourceKind.STEP:
        shape, _colour = assets.step_product(part)
        mesh = tessellate(shape, DEFAULT_LINEAR_DEFLECTION, DEFAULT_ANGULAR_DEFLECTION)
        if mesh.triangles.size == 0:
            raise BuildError(f"part {part.name!r}: tessellation gave no triangles")
        return mesh.points, mesh.triangles
    return assets.mesh_triangles(part)


def collision_share_key(part: Part, assets: _Assets) -> str:
    """Names a hull or pieces result shared by copies of one geometry (four placed copies of
    one screw get one hull): the part's mesh key plus its collision shape and threshold."""
    payload = {
        "geometry": assets.geometry_key(part),
        "shape": str(part.collision_shape),
        "threshold": part.collision_threshold
        if part.collision_shape is CollisionShape.PIECES
        else None,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def collision_pieces(
    part: Part, assets: _Assets, computed: dict[str, list[ConvexPiece]] | None = None
) -> list[ConvexPiece]:
    """A part's hull or coacd pieces (M3 task 4): from ``computed`` (this run, shared by
    copies of one geometry), the project's collision cache, or computed now (and then cached
    when there is a project)."""
    sig = collision_cache.signature(part)
    project = assets.cache
    share = collision_share_key(part, assets) if computed is not None else sig
    if computed is not None and share in computed:
        pieces = computed[share]
        if project is not None and collision_cache.load(project, sig) is None:
            collision_cache.store(project, [part.id], sig, pieces)
        return pieces
    pieces = collision_cache.load(project, sig) if project is not None else None
    if pieces is None:
        vertices, triangles = _collision_input(part, assets)
        try:
            pieces = collision_geometry(
                vertices, triangles, part.collision_shape, part.collision_threshold
            )
        except CollisionError as exc:
            raise BuildError(f"part {part.name!r}: {exc}") from exc
        if project is not None:
            collision_cache.store(project, [part.id], sig, pieces)
    if computed is not None:
        computed[share] = pieces
    return pieces


def compute_collisions(
    model: RobotModel,
    project: ProjectAssets,
    part_ids: Sequence[UUID],
    progress: Callable[[str, float], None] | None = None,
) -> dict[UUID, int]:
    """Compute and cache the collision hulls or pieces of these parts (the panel's Compute).
    Returns each part's piece count. Parts that collide as their mesh are skipped."""
    assets = _Assets(project)
    computed: dict[str, list[ConvexPiece]] = {}
    wanted = [
        p
        for p in model.parts
        if p.id in set(part_ids) and p.collision_shape is not CollisionShape.MESH
    ]
    counts: dict[UUID, int] = {}
    for n, part in enumerate(wanted):
        if progress is not None:
            progress(part.name, n / max(len(wanted), 1))
        counts[part.id] = len(collision_pieces(part, assets, computed))
    return counts


def _link_meshes(
    model: RobotModel,
    assets: _Assets,
    formats: Sequence[Format],
    urdf_visual_format: UrdfVisualFormat,
    linear: float,
    angular: float,
) -> LinkMeshes:
    files: dict[str, bytes] = {}
    triangles: dict[str, tuple[Any, Any, tuple[float, float, float] | None]] = {}
    visuals: dict[UUID, list[MeshRef]] = {}
    collisions: dict[UUID, list[MeshRef]] = {}
    urdf_visuals: dict[UUID, list[MeshRef]] = {}
    stl_visuals = "mjcf" in formats or "sdf" in formats or "usd" in formats
    urdf = "urdf" in formats
    dae = urdf and urdf_visual_format == "dae"
    per_link = urdf and urdf_visual_format == "dae_link"
    link_parts: dict[UUID, list[tuple[Part, str]]] = {}

    def geometry(part: Part, key: str) -> tuple[Any, Any, tuple[float, float, float] | None]:
        if key not in triangles:
            if part.source.kind is SourceKind.STEP:
                shape, colour = assets.step_product(part)
                mesh = tessellate(shape, linear, angular)
                if mesh.triangles.size == 0:
                    raise BuildError(f"part {part.name!r}: tessellation gave no triangles")
                triangles[key] = (mesh.points, mesh.triangles, colour)
            else:
                vertices, faces = assets.mesh_triangles(part)
                triangles[key] = (vertices, faces, None)
        return triangles[key]

    def file(part: Part, key: str, kind: MeshFormat) -> tuple[str, Rgba | None]:
        vertices, faces, colour = geometry(part, key)
        rgba: Rgba | None = None if colour is None else (*linear_to_srgb(colour), 1.0)
        stem = f"{MESH_DIR}/{_safe_name(part.name)}-{key[:8]}"
        uri = stem + MESH_SUFFIX[kind]
        if uri not in files:
            files[uri] = (
                stl_bytes(vertices, faces)
                if kind == "stl"
                else dae_bytes(vertices, faces, _safe_name(part.name), rgba)
            )
            if kind == "stl":
                arrays[uri] = (vertices, faces)
        return uri, rgba

    arrays: dict[str, tuple[Any, Any]] = {}
    hull_names: dict[str, Part] = {}
    computed: dict[str, list[ConvexPiece]] = {}

    def pieces_for(part: Part) -> list[ConvexPiece]:
        return collision_pieces(part, assets, computed)

    names: dict[str, Part] = {}
    for part in model.parts:
        if part.link is None or not (part.visual or part.collision):
            continue
        key = assets.geometry_key(part)
        first = names.setdefault(key, part)  # files are named after the first user
        if part.visual and per_link:
            link_parts.setdefault(part.link, []).append((part, key))
        stl_urdf = urdf and urdf_visual_format == "stl"
        mesh_collision = part.collision and part.collision_shape is CollisionShape.MESH
        if mesh_collision or (part.visual and (stl_visuals or stl_urdf)):
            uri, rgba = file(first, key, "stl")
            ref = MeshRef(uri, part.placement, rgba)
            if part.visual:
                visuals.setdefault(part.link, []).append(ref)
                if stl_urdf:
                    urdf_visuals.setdefault(part.link, []).append(ref)
            if mesh_collision:
                collisions.setdefault(part.link, []).append(ref)
        if part.collision and not mesh_collision:
            share = collision_share_key(part, assets)
            hull_first = hull_names.setdefault(share, part)  # files named after the first user
            stem = f"{MESH_DIR}/{_safe_name(hull_first.name)}-{share[:8]}"
            for i, piece in enumerate(pieces_for(part)):
                uri = f"{stem}-{i}{MESH_SUFFIX['stl']}"
                if uri not in files:
                    files[uri] = stl_bytes(piece.vertices, piece.triangles)
                    arrays[uri] = (piece.vertices, piece.triangles)
                collisions.setdefault(part.link, []).append(
                    MeshRef(uri, part.placement, convex=True)
                )
        if part.visual and dae:
            uri, rgba = file(first, key, "dae")
            urdf_visuals.setdefault(part.link, []).append(MeshRef(uri, part.placement, rgba))
    for link in model.links:
        members = link_parts.get(link.id)
        if not members:
            continue
        geometries: list[DaeGeometry] = []
        index: dict[str, int] = {}
        nodes: list[DaeNode] = []
        for part, key in members:
            vertices, faces, colour = geometry(names[key], key)
            if key not in index:
                index[key] = len(geometries)
                geometries.append(DaeGeometry(_safe_name(names[key].name), vertices, faces))
            rgba: Rgba | None = None if colour is None else (*linear_to_srgb(colour), 1.0)
            nodes.append(
                DaeNode(_safe_name(part.name), index[key], matrix_from_pose(part.placement), rgba)
            )
        uri = f"{MESH_DIR}/{_safe_name(link.name)}-{link.id.hex[:8]}.dae"
        files[uri] = dae_scene_bytes(geometries, nodes)
        urdf_visuals[link.id] = [MeshRef(uri)]
    return LinkMeshes(files, visuals, collisions, urdf_visuals, arrays)


# --- Export ------------------------------------------------------------------------------

FORMATS = ("urdf", "mjcf", "sdf", "usd")
type Format = Literal["urdf", "mjcf", "sdf", "usd"]
type UrdfVisualFormat = Literal["stl", "dae", "dae_link"]
URDF_VISUAL_FORMATS: tuple[UrdfVisualFormat, ...] = ("stl", "dae", "dae_link")
DEFAULT_URDF_VISUAL_FORMAT: UrdfVisualFormat = "dae_link"
"""One COLLADA file per link (the user's choice, 2026-11-25): one visual per link to load,
with the parts' colours."""
type MeshDetail = Literal["fine", "medium", "coarse"]
MESH_DETAILS: dict[MeshDetail, tuple[float, float]] = {
    "fine": (DEFAULT_LINEAR_DEFLECTION, DEFAULT_ANGULAR_DEFLECTION),
    "medium": (2.5e-4, 0.5),
    "coarse": (1e-3, 0.8),
}
"""Exported mesh detail: STEP tessellation (linear deflection in metres, angular in radians).

The angle bounds the facets on curved surfaces, which hold most triangles on CAD parts:
on the hexapod links, medium has about half the triangles of fine and coarse about a
quarter. Fine is the viewport's tessellation. Mass properties come from the B-Rep, so
they do not depend on this."""


def parse_mesh_detail(name: str) -> MeshDetail:
    """A mesh detail level by name; unknown names give ``"medium"``."""
    for known in MESH_DETAILS:
        if known == name:
            return known
    return "medium"


def parse_urdf_visual_format(name: str) -> UrdfVisualFormat:
    """A URDF visual mesh format by name; unknown names give the default."""
    for known in URDF_VISUAL_FORMATS:
        if known == name:
            return known
    return DEFAULT_URDF_VISUAL_FORMAT


@dataclass(frozen=True)
class ExportResult:
    written: tuple[Path, ...]
    warnings: tuple[str, ...]


def export_project(
    model: RobotModel,
    assets: ProjectAssets,
    out: Path,
    formats: Sequence[Format],
    meshes: bool = False,
    urdf_visual_format: UrdfVisualFormat = "dae_link",
    progress: Callable[[str, float], None] | None = None,
    mesh_detail: MeshDetail = "medium",
    name: str | None = None,
) -> ExportResult:
    """Write the chosen formats into ``out`` and return the files and warnings.

    Only the model and the project's assets are read. With
    ``meshes``, visual and collision STL files are written to ``out/meshes/`` and referenced
    from both formats, tessellated at ``mesh_detail`` (``MESH_DETAILS``). Raises
    :class:`BuildError` when the masses or meshes cannot be computed or an exporter rejects
    the model.

    The URDF, MJCF and SDF files are named ``<name>.urdf``, ``<name>.xml`` and
    ``<name>.sdf``: by default the model's name; front ends pass the project's name
    (``ProjectStore.name``). The robot name inside the files is always the model's.
    """
    from rigidforge.exporters.mjcf import MjcfExportError
    from rigidforge.exporters.sdf import SdfExportError
    from rigidforge.exporters.urdf import UrdfExportError
    from rigidforge.exporters.usd import UsdExportError, export_usd

    report = progress or (lambda phase, fraction: None)
    stem = _safe_name(model.name if name is None else name)
    read = _Assets(assets)
    report("mass properties", 0.0)
    masses = _link_masses(model, read)
    files: dict[str, bytes] = {}
    visuals: dict[UUID, list[MeshRef]] = {}
    collisions: dict[UUID, list[MeshRef]] = {}
    urdf_visuals: dict[UUID, list[MeshRef]] = {}
    arrays: dict[str, tuple[Any, Any]] = {}
    if meshes:
        report("meshes", 0.3)
        linear, angular = MESH_DETAILS[mesh_detail]
        built = _link_meshes(model, read, formats, urdf_visual_format, linear, angular)
        files.update(built.files)
        visuals, collisions, urdf_visuals = built.visuals, built.collisions, built.urdf_visuals
        arrays = built.arrays
    report("writing", 0.8)
    warnings: list[str] = []
    try:
        if "urdf" in formats:
            urdf = export_urdf(model, masses, urdf_visuals, collisions)
            files.update(_renamed(urdf.files, stem))
            warnings.extend(urdf.warnings)
        if "mjcf" in formats:
            mjcf = export_mjcf(model, masses, visuals, collisions)
            files.update(_renamed(mjcf.files, stem))
            warnings.extend(mjcf.warnings)
        if "sdf" in formats:
            sdf = export_sdf(model, masses, visuals, collisions)
            files.update(_renamed(sdf.files, stem))
            warnings.extend(sdf.warnings)
        if "usd" in formats:
            usd = export_usd(model, masses, visuals, collisions, arrays, name=stem)
            files.update(usd.files)
            warnings.extend(usd.warnings)
    except (UrdfExportError, MjcfExportError, SdfExportError, UsdExportError) as exc:
        raise BuildError(str(exc)) from exc
    out.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name in sorted(files):
        target = out / name
        target.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_bytes(target, files[name])
        written.append(target)
    return ExportResult(tuple(written), tuple(warnings))


def export_name(name: str) -> str:
    """The stem of exported URDF, MJCF and SDF files for a project or model ``name``."""
    return _safe_name(name)


def _renamed(files: Mapping[str, bytes], stem: str) -> dict[str, bytes]:
    """Top-level files renamed to ``<stem><suffix>``; files in subdirectories unchanged."""
    return {(n if "/" in n else stem + Path(n).suffix): data for n, data in files.items()}


GZ = "gz"
"""Gazebo's command-line tool; ``gz sdf -k`` validates SDF when Gazebo is installed."""


def check_sdf(path: Path, timeout: float = 60.0) -> str | None:
    """Validate an exported SDF file with ``gz sdf -k``. Returns the error, or ``None`` if it
    is valid. Raises ``FileNotFoundError`` when Gazebo's ``gz`` tool is not installed."""
    import shutil
    import subprocess

    tool = shutil.which(GZ)
    if tool is None:
        raise FileNotFoundError(GZ)
    done = subprocess.run(
        [tool, "sdf", "-k", str(path)], capture_output=True, text=True, timeout=timeout
    )
    output = (done.stdout + done.stderr).strip()
    if done.returncode == 0 and output.splitlines()[:1] == ["Valid."]:
        return None
    return output or f"gz sdf -k exited with {done.returncode}"


def check_usd(path: Path) -> str | None:
    """Open an exported USD entry file with ``Usd.Stage.Open`` and check its physics: one
    articulation root, a rigid body per link prim. Returns the problem, or ``None``."""
    from pxr import Usd, UsdPhysics  # pyright: ignore[reportMissingModuleSource]

    try:
        stage: Any = Usd.Stage.Open(str(path))  # pyright: ignore[reportAttributeAccessIssue]
    except Exception as exc:  # pxr raises Tf.ErrorException
        return str(exc).strip() or type(exc).__name__
    if stage is None:
        return "Usd.Stage.Open returned nothing"
    prims: list[Any] = list(stage.Traverse())
    roots = [p for p in prims if p.HasAPI(UsdPhysics.ArticulationRootAPI)]  # pyright: ignore[reportAttributeAccessIssue]
    bodies = [p for p in prims if p.HasAPI(UsdPhysics.RigidBodyAPI)]  # pyright: ignore[reportAttributeAccessIssue]
    if len(roots) != 1 or not bodies:
        return (
            f"expected one articulation root and rigid bodies, found {len(roots)} and {len(bodies)}"
        )
    return None


def check_mjcf(path: Path) -> str | None:
    """Compile an exported MJCF file in MuJoCo. Returns the error, or ``None`` if it loads."""
    import mujoco

    try:
        mujoco.MjModel.from_xml_path(str(path))  # pyright: ignore[reportAttributeAccessIssue]
    except Exception as exc:  # MuJoCo raises ValueError for compile errors
        return str(exc).strip() or type(exc).__name__
    return None
