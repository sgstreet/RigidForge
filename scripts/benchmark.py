"""Time RigidForge's headless work on a large assembly (M4 task 5).

    uv run python scripts/benchmark.py [MODULES] [PARTS_PER_MODULE]

Builds a synthetic STEP assembly (MODULES sub-assemblies of PARTS_PER_MODULE placed parts,
default 40 x 25 = 1000 parts), then times each stage a user goes through: reading and
tessellating the STEP file, adding it to a project, making one link per module, an edit
with undo and redo, validation, mass properties, saving and loading, and exporting all four
formats. Prints one line per stage; nothing is asserted.
"""

import os
import sys
import tempfile
import time
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np

from rigidforge.testing.step_fixtures import (
    AssemblyDef,
    Component,
    FixtureSpec,
    PartDef,
    Placement,
    write_step,
)

PARTS = (
    PartDef("plate", "box", (40.0, 30.0, 4.0), (0.6, 0.6, 0.65)),
    PartDef("post", "cylinder", (3.0, 25.0), (0.8, 0.5, 0.2)),
    PartDef("ball", "sphere", (4.0,), (0.2, 0.4, 0.8)),
    PartDef("block", "box", (12.0, 12.0, 8.0), (0.3, 0.7, 0.3)),
    PartDef("pin", "cylinder", (1.0, 10.0), (0.7, 0.7, 0.2)),
)


def large_assembly(modules: int, per_module: int) -> FixtureSpec:
    """``modules`` sub-assemblies of ``per_module`` parts in a row; every part has its own
    shape (sizes vary), as in a real assembly, so each is tessellated on its own."""
    rng = np.random.default_rng(0)
    parts: list[PartDef] = []
    assemblies: list[AssemblyDef] = []
    for m in range(modules):
        comps: list[Component] = []
        for i in range(per_module):
            base = PARTS[i % len(PARTS)]
            scale = float(rng.uniform(0.6, 1.4))
            part = PartDef(
                f"{base.name}_{m}_{i}",
                base.kind,
                tuple(d * scale for d in base.dims_mm),
                base.colour,
            )
            parts.append(part)
            where = tuple(float(v) for v in rng.uniform(-40.0, 40.0, 3))
            comps.append(Component(f"{part.name}_1", part.name, Placement(where)))  # type: ignore[arg-type]
        assemblies.append(AssemblyDef(f"module_{m}", tuple(comps)))
    root = AssemblyDef(
        "robot",
        tuple(
            Component(f"module_{m}_1", f"module_{m}", Placement((m * 120.0, 0.0, 0.0)))
            for m in range(modules)
        ),
    )
    return FixtureSpec(root="robot", parts=tuple(parts), assemblies=(*assemblies, root))


def timed(label: str, work: Callable[[], Any]) -> Any:
    start = time.perf_counter()
    result = work()
    print(f"{label:<34} {time.perf_counter() - start:8.2f} s", flush=True)
    return result


def main() -> None:
    modules = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    per_module = int(sys.argv[2]) if len(sys.argv) > 2 else 25
    from rigidforge.app.document import Document
    from rigidforge.core import edits
    from rigidforge.core.model import Density, JointLimits, JointType
    from rigidforge.core.store import FileStore
    from rigidforge.core.validation import validate
    from rigidforge.jobs import load_step
    from rigidforge.pipeline import ProjectAssets, compute_link_masses, export_project

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # extracted assets, the lock and the caches go to XDG folders: keep them in tmp
        os.environ["XDG_CACHE_HOME"] = str(root / "cache")
        os.environ["XDG_STATE_HOME"] = str(root / "state")
        spec = large_assembly(modules, per_module)
        step = timed("write STEP", lambda: write_step(spec, root / "large.step"))
        print(f"{modules * per_module} parts, {step.stat().st_size / 1e6:.1f} MB STEP")
        loaded = timed("read and tessellate STEP", lambda: load_step(step))
        store = FileStore(root / "large.rforge")
        doc = Document(store)
        timed("add to project", lambda: doc.add_step(loaded, step))

        def make_links() -> None:
            def build(m: Any) -> None:
                by_module: dict[str, list[Any]] = {}
                for part in m.parts:
                    part.mass = Density(density=1240.0)
                    by_module.setdefault(part.source.assembly_path[0], []).append(part.id)
                links = [
                    edits.make_link_from_parts(m, ids, name)
                    for name, ids in sorted(by_module.items())
                ]
                for parent, child in pairwise(links):
                    joint = edits.add_joint(m, parent.id, child.id, JointType.REVOLUTE)
                    joint.limits = JointLimits(lower=-1.0, upper=1.0, effort=1.0, velocity=1.0)

            doc.execute("links", build)

        timed("links per module, joints between", make_links)
        part = doc.model.parts[0]
        timed("rename a part (one edit)", lambda: doc.execute("rename", _rename(part.id)))
        timed("undo", doc.undo_stack.undo)
        timed("redo", doc.undo_stack.redo)
        timed("validate", lambda: validate(doc.model))
        timed("save project (single file)", lambda: doc.save_to(store))
        opened = timed("load project", store.open)
        assets = ProjectAssets.of(opened, store)
        timed("mass properties", lambda: compute_link_masses(doc.model, assets))
        timed(
            "export URDF, MJCF, SDF, USD (coarse)",
            lambda: export_project(
                doc.model,
                assets,
                root / "export",
                ("urdf", "mjcf", "sdf", "usd"),
                meshes=True,
                mesh_detail="coarse",
            ),
        )


def _rename(part_id: Any) -> Callable[[Any], None]:
    def edit(m: Any) -> None:
        for part in m.parts:
            if part.id == part_id:
                part.name = "renamed"

    return edit


if __name__ == "__main__":
    main()
