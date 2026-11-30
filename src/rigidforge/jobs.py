"""Work that runs in worker processes, and the progress channel back to the UI (M2 task 2).

Headless: no Qt, pyvista or VTK. The GUI's worker service (``rigidforge.ui.worker``) runs
these functions in a spawn-context process pool. Arguments and results must be picklable,
so shapes travel as BREP bytes and meshes as numpy arrays (design doc section 6, item 13).

Progress: the pool's initializer stores a multiprocessing queue in this module, and
``run_job`` records which job the process is running, so a job function only calls
``report_progress(phase, fraction)``. Outside a pool (in tests or the CLI) it does nothing.
OCCT calls cannot report progress from inside, so jobs report per phase.
"""

import contextlib
import signal
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from rigidforge.core.project import sha256_file
from rigidforge.geometry_cache import GeometryCache, cache_key
from rigidforge.importers.faces import FaceInfo, describe_faces
from rigidforge.importers.step import CadMaterial, StepLeaf, read_step
from rigidforge.importers.tessellation import (
    DEFAULT_ANGULAR_DEFLECTION,
    DEFAULT_LINEAR_DEFLECTION,
    FaceMesh,
    face_edge_lines,
    shape_from_brep,
    shape_to_brep,
    tessellate,
)
from rigidforge.physics.brep import brep_unit_mass_properties
from rigidforge.physics.mass import MassPropertiesError, UnitMassProperties

type ProgressMessage = tuple[int, str, float]
"""(job id, phase, fraction 0..1) as put on the progress queue."""

START_PHASE = "start"
"""Phase sent by ``run_job`` when a job starts; the service uses it to find crash suspects."""

_progress_queue: Any = None
_current_job: int | None = None


def init_worker(progress_queue: Any) -> None:
    """Pool initializer: keep the queue that ``report_progress`` writes to, and ignore
    Ctrl+C. Workers share the terminal's process group, so a Ctrl+C reaches them too; the
    GUI stops them itself when it closes (M2 task 24), instead of each printing a
    ``KeyboardInterrupt`` traceback."""
    global _progress_queue
    _progress_queue = progress_queue
    signal.signal(signal.SIGINT, signal.SIG_IGN)


def run_job(job_id: int, function: Callable[..., Any], *args: Any) -> Any:
    """Run ``function(*args)`` as job ``job_id`` (the pool calls this, not the UI)."""
    global _current_job
    _current_job = job_id
    report_progress(START_PHASE, 0.0)
    try:
        return function(*args)
    finally:
        _current_job = None


def report_progress(phase: str, fraction: float) -> None:
    """Report progress of the current job. Never raises: progress is best-effort."""
    if _progress_queue is None or _current_job is None:
        return
    # A full or closed queue must not fail the job.
    with contextlib.suppress(Exception):
        _progress_queue.put_nowait((_current_job, phase, min(max(float(fraction), 0.0), 1.0)))


# --- Jobs ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class LoadedProduct:
    """One STEP product: BREP bytes (no triangulation) and its display mesh, in metres."""

    key: str
    name: str
    colour: tuple[float, float, float] | None
    brep: bytes
    mesh: FaceMesh
    faces: tuple[FaceInfo, ...] = ()
    """One description per B-Rep face, indexed by ``face_id`` (for picking and snapping)."""
    unit: UnitMassProperties | None = None
    """Volume, CoM and inertia at 1 kg/m³ in the product frame (M2 task 11), or ``None``
    with ``unit_error`` saying why (for example a surface model with no solids)."""
    unit_error: str | None = None
    material: CadMaterial | None = None
    edges: NDArray[np.int64] | None = None
    """``face_edge_lines(mesh)``, computed here rather than on the GUI thread (task 25)."""
    """The material the STEP file gives this product (M2 task 21)."""


@dataclass(frozen=True)
class LoadedStep:
    """Picklable result of ``load_step``: what ``StepImport`` holds, plus meshes."""

    path: Path
    sha256: str
    """Of the file's bytes: the key of its geometry and of its copy in ``assets/``."""
    root_name: str
    file_unit: str
    scale_to_si: float
    products: dict[str, LoadedProduct]
    leaves: list[StepLeaf]
    _by_path: dict[tuple[str, ...], StepLeaf] = field(
        default_factory=dict[tuple[str, ...], StepLeaf], init=False, repr=False, compare=False
    )
    """``leaf_at``'s index, built on first use (M4 task 5: a search per part was quadratic)."""

    def product_of(self, leaf: StepLeaf) -> LoadedProduct:
        return self.products[leaf.product]

    def leaf_at(self, path: tuple[str, ...] | list[str]) -> StepLeaf | None:
        """The leaf with this instance-name path (``PartSource.assembly_path``), if any."""
        if not self._by_path:  # the leaves never change once loaded
            self._by_path.update((leaf.path, leaf) for leaf in reversed(self.leaves))
        return self._by_path.get(tuple(path))

    @property
    def triangle_count(self) -> int:
        return sum(p.mesh.triangle_count for p in self.products.values())


def load_step(
    path: str | Path,
    scale_to_si: float | None = None,
    linear_deflection: float = DEFAULT_LINEAR_DEFLECTION,
    angular_deflection: float = DEFAULT_ANGULAR_DEFLECTION,
    cache_dir: str | Path | None = None,
) -> LoadedStep:
    """Read a STEP file and tessellate each product per face.

    With ``cache_dir`` (a project's ``cache/geometry``), the result is kept there and
    reused while the file's bytes, the scale, the deflections and the code that makes it
    are unchanged, which skips OCCT entirely (M2 task 25; ``geometry_cache``).
    """
    report_progress("read", 0.0)
    digest = sha256_file(Path(path))
    key = cache_key(digest, scale_to_si, linear_deflection, angular_deflection)
    cache = GeometryCache(Path(cache_dir)) if cache_dir is not None else None
    if cache is not None:
        hit = cache.get(key)
        if isinstance(hit, LoadedStep):
            report_progress("tessellate", 1.0)
            return replace(hit, path=Path(path))
    loaded = _load_step(path, digest, scale_to_si, linear_deflection, angular_deflection)
    if cache is not None:
        cache.put(key, loaded)
    return loaded


def _load_step(
    path: str | Path,
    digest: str,
    scale_to_si: float | None,
    linear_deflection: float,
    angular_deflection: float,
) -> LoadedStep:
    imported = read_step(path, scale_to_si=scale_to_si)
    report_progress("tessellate", 0.0)
    products: dict[str, LoadedProduct] = {}
    count = len(imported.products)
    for i, (key, product) in enumerate(imported.products.items()):
        brep = shape_to_brep(product.shape)  # before meshing, so no triangles are written
        mesh = tessellate(product.shape, linear_deflection, angular_deflection)
        faces = describe_faces(product.shape)
        unit: UnitMassProperties | None = None
        unit_error: str | None = None
        try:
            unit = brep_unit_mass_properties(product.shape, product.name)
        except MassPropertiesError as exc:
            unit_error = str(exc)
        products[key] = LoadedProduct(
            key,
            product.name,
            product.colour,
            brep,
            mesh,
            faces,
            unit,
            unit_error,
            product.material,
            face_edge_lines(mesh),
        )
        report_progress("tessellate", (i + 1) / count)
    return LoadedStep(
        path=imported.path,
        sha256=digest,
        root_name=imported.root_name,
        file_unit=imported.file_unit,
        scale_to_si=imported.scale_to_si,
        products=products,
        leaves=imported.leaves,
    )


def tessellate_brep(
    brep: bytes,
    linear_deflection: float = DEFAULT_LINEAR_DEFLECTION,
    angular_deflection: float = DEFAULT_ANGULAR_DEFLECTION,
) -> FaceMesh:
    """Re-mesh a shape sent as BREP bytes (for example at a finer deflection)."""
    report_progress("tessellate", 0.0)
    mesh = tessellate(shape_from_brep(brep), linear_deflection, angular_deflection)
    report_progress("tessellate", 1.0)
    return mesh


@dataclass(frozen=True)
class ExportOutcome:
    """What an export job wrote, and what checking it found (M2 task 14)."""

    written: tuple[str, ...]
    warnings: tuple[str, ...]
    mujoco_error: str | None
    """MuJoCo's compile error for the MJCF file, or ``None`` if it compiled (or no MJCF)."""
    mjcf_checked: bool
    sdf_error: str | None = None
    """``gz sdf -k``'s complaint about the SDF file, or ``None`` if valid (or not checked)."""
    sdf_checked: bool = False
    """The SDF file was checked; false without SDF, or when Gazebo is not installed."""
    usd_error: str | None = None
    """What ``pipeline.check_usd`` found wrong with the USD package, or ``None``."""
    usd_checked: bool = False


def export_model(
    model_json: str,
    asset_files: dict[str, str],
    cache: str | None,
    out: str,
    formats: list[str],
    meshes: bool,
    urdf_visual_format: str = "dae_link",
    mesh_detail: str = "medium",
    name: str | None = None,
) -> ExportOutcome:
    """Export a model (as JSON) with ``pipeline.export_project``, then compile the MJCF in
    MuJoCo and check the SDF with ``gz sdf -k`` (when Gazebo is installed). ``asset_files``
    maps asset names to local files, ``cache`` is the project's cache folder and ``name``
    the exported files' stem (the project's name). Raises ``pipeline.BuildError`` when the
    export cannot be made."""
    from rigidforge.core.model import RobotModel
    from rigidforge.pipeline import (
        FORMATS,
        ProjectAssets,
        check_mjcf,
        check_sdf,
        check_usd,
        export_project,
        parse_mesh_detail,
        parse_urdf_visual_format,
    )

    model = RobotModel.model_validate_json(model_json)
    assets = ProjectAssets(
        {asset: Path(path) for asset, path in asset_files.items()},
        Path(cache) if cache is not None else None,
    )
    result = export_project(
        model,
        assets,
        Path(out),
        [f for f in FORMATS if f in formats],
        meshes=meshes,
        urdf_visual_format=parse_urdf_visual_format(urdf_visual_format),
        progress=report_progress,
        mesh_detail=parse_mesh_detail(mesh_detail),
        name=name,
    )
    report_progress("checking", 0.9)
    xml = [p for p in result.written if p.suffix == ".xml" and p.parent == Path(out)]
    error = check_mjcf(xml[0]) if xml else None
    sdf = [p for p in result.written if p.suffix == ".sdf" and p.parent == Path(out)]
    sdf_error: str | None = None
    sdf_checked = False
    if sdf:
        try:
            sdf_error = check_sdf(sdf[0])
            sdf_checked = True
        except FileNotFoundError:
            pass  # Gazebo is not installed: the SDF is written but not checked
    usd = [p for p in result.written if p.suffix == ".usda" and p.parent == Path(out) / "usd"]
    usd_error = check_usd(usd[0]) if usd else None
    report_progress("done", 1.0)
    return ExportOutcome(
        tuple(str(p) for p in result.written),
        result.warnings,
        error,
        bool(xml),
        sdf_error,
        sdf_checked,
        usd_error,
        bool(usd),
    )


def compute_collision_shapes(
    model_json: str, cache: str, asset_files: dict[str, str], part_ids: list[str]
) -> dict[str, int]:
    """Compute and cache these parts' collision hulls or coacd pieces (M3 task 4; the
    property panel's Compute). Returns each part's piece count by part ID. Raises
    ``pipeline.BuildError`` when a part's geometry cannot be read or decomposed."""
    from uuid import UUID

    from rigidforge.core.model import RobotModel
    from rigidforge.pipeline import ProjectAssets, compute_collisions

    counts = compute_collisions(
        RobotModel.model_validate_json(model_json),
        ProjectAssets({n: Path(f) for n, f in asset_files.items()}, Path(cache)),
        [UUID(i) for i in part_ids],
        progress=report_progress,
    )
    report_progress("done", 1.0)
    return {str(k): v for k, v in counts.items()}


@dataclass(frozen=True)
class SourceComparison:
    """How a changed source file differs from the project's copy (M3 task 6)."""

    matched: int
    changed: int
    """Matched pieces whose shape or placement differs."""
    gone: int
    added: int

    @property
    def identical(self) -> bool:
        """Same geometry: the file was only re-exported (its hash changes every time)."""
        return self.changed == 0 and self.gone == 0 and self.added == 0


def _step_leaf_infos(path: Path) -> list[Any]:
    """``core.reimport.LeafInfo`` for every leaf of a STEP file, from its B-Rep (no meshing)."""
    from rigidforge.core.reimport import LeafInfo
    from rigidforge.importers.step import read_step
    from rigidforge.physics.brep import MassPropertiesError, brep_unit_mass_properties

    imported = read_step(path)
    units: dict[str, Any] = {}
    infos: list[Any] = []
    for leaf in imported.leaves:
        if leaf.product not in units:
            product = imported.product_of(leaf)
            try:
                units[leaf.product] = brep_unit_mass_properties(product.shape, product.name)
            except MassPropertiesError:
                units[leaf.product] = None
        unit = units[leaf.product]
        transform = np.asarray(leaf.transform, dtype=np.float64)
        if unit is None:
            volume, moments, com = 0.0, np.zeros(3), transform[:3, 3].copy()
        else:
            volume = float(unit.volume)
            moments = np.sort(np.linalg.eigvalsh(np.asarray(unit.inertia, dtype=np.float64)))
            com = (transform @ np.append(np.asarray(unit.com, dtype=np.float64), 1.0))[:3]
        name = imported.product_of(leaf).name
        infos.append(LeafInfo(tuple(leaf.path), name, volume, moments, com, transform))
    return infos


def compare_source_files(project_copy: str, original: str) -> SourceComparison:
    """Compare a source file at its original path with the project's copy by content
    (M3 task 6): an unchanged re-export has a new hash but the same pieces, shapes and
    placements (M3 spike 2)."""
    from rigidforge.core.reimport import leaf_changes, match_leaves

    report_progress("read", 0.0)
    old = _step_leaf_infos(Path(project_copy))
    report_progress("read", 0.5)
    new = _step_leaf_infos(Path(original))
    matching = match_leaves(old, new)
    changes = leaf_changes(
        {leaf.path: leaf for leaf in old}, {leaf.path: leaf for leaf in new}, matching
    )
    report_progress("done", 1.0)
    return SourceComparison(
        len(matching.matches),
        sum(1 for c in changes if c.changed or c.old != c.new),
        len(matching.orphans),
        len(matching.added),
    )
