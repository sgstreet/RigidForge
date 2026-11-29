# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project state

RigidForge is a desktop GUI for building robot models from CAD (STEP) and meshes and exporting them to URDF, MJCF, SDF and USD. Milestone M1 (headless core, STEP to URDF and MJCF, CLI, hexapod leg) is merged to `main` and tagged `m1`. M2 (the Qt GUI over a headless app layer, `rigidforge.app`) is merged to `main` and tagged `m2` (2026-11-28); its per-task GUI checklists in `doc/milestone-progress.md` are still open. M3 (SDF and USD export, collision shapes, CAD re-import, loop constraints) is merged to `main` and tagged `m3` (2026-11-28); its GUI checklists are still open; URDF/xacro import left M3 for sgstreet/RigidForge#5. M4 (release hardening and Briefcase packaging) is next. See `doc/milestone-progress.md`. The design document `doc/rigid-forge-software-stack.md`, which is the authoritative source for stack choices, versions, architecture and persistence format. Read the relevant section before implementing anything, and update the doc in the same change when a decision changes. The copies of this doc in the claude.ai Project are not authoritative; this repo copy is.

Licence: MPL-2.0.

## Open items (ask before building on these)

None are open now (design doc section 8). Ask the user before building on anything the design doc marks as proposed.

Settled on 2026-11-28 (user, pinned by M3 task 1): **Isaac Sim 6.2.0** is the USD target (`exporters.usd.ISAAC_SIM_VERSION`). The 6.2.0 release is the same build as 6.2.0-rc.14 (52805). It is installed at `/home/stephen/Workspace/isaac-sim`; set `ISAAC_PATH` there for the `isaac` tests.

Settled on 2026-11-28 (user): the xacro import semantics (design doc section 5: one-way import, copy meshes into `assets/`, keep the original xacro and expanded URDF as provenance; the import is not in M3 but enhancement issue sgstreet/RigidForge#5) and the CAD re-import matching and change-report rules (section 7). Build them as written there.

Items the doc marks **(verify)** must be checked against primary sources when you reach them, not assumed. Verified on 2026-11-28 (M3 task 1, design doc sections 6 item 14 and 8): the Isaac Sim GA version (6.2.0, build 52805) and its USD layer conventions.

Verified on 2026-11-15 (see the spike findings in design doc section 6): the OCCT STEP unit setting and the MuJoCo 4.0 Python API. Verified on 2026-11-17 (section 6, item 11): `usd-core` does not conflict with PySide6 + pyvistaqt on Wayland, and the vtk wheel renders through the Qt-owned OpenGL context. Under `QT_QPA_PLATFORM=offscreen` the viewport widget cannot render, so headless tests must not assert on its pixels. Note: call `STEPControl_Controller.Init_s()` before setting `xstep.cascade.unit`, or the setting is silently ignored.

## Rules that are easy to get wrong

- Python **3.12–3.14**, developed on 3.13. Take dependency pins from design doc sections 4 and 5, and re-check PyPI before adding or bumping a package.
- PySide6 only: use `Signal`/`Slot`, never `pyqtSignal`. Set `QT_API=pyside6` before importing pyvistaqt/qtpy, and never install a second Qt binding.
- Depend on `cadquery-ocp-novtk` (OCP without the VTK pin) directly, not `cadquery` or `cadquery-ocp`, which pins `vtk==9.6.2`. Read STEP with `STEPCAFControl_Reader` on an XCAF document so the assembly tree, names and colours survive.
- Each export format is **generated directly from the internal model**. Never derive one format from another. `gz sdf -k` is an optional validator only. The PyPI `sdformat` package is unrelated and must not be used.
- The model is a **tree plus optional loop-closure constraints**, not a DAG. Validate single root, no cycles, unique names.
- **Units:** convert geometry to SI (m, kg) at the import boundary, then compute mass properties on the scaled geometry. Never rescale inertia tensors afterwards.
- Inertia is about the CoM. Use parallel-axis shifts only when merging parts into one link. Validate mass > 0, symmetric positive-definite tensor, the triangle inequality on principal moments, and watertight meshes.
- `TopoDS_Shape` is not picklable: pass BREP bytes (`rigidforge.importers.tessellation.shape_to_brep`, written before meshing) to a process pool and return numpy arrays. coacd runs in a worker **process**. Only VTK/Qt calls run on the main thread. Background work goes through `rigidforge.app.workers.WorkerPool` (spawn pool, job functions in headless modules such as `rigidforge.jobs`; it reports only from `poll()`, which the GUI's `rigidforge.ui.worker.WorkerService` calls from a timer on the main thread); cancel kills the process, because OCCT calls cannot be interrupted. Spawned workers re-import `__main__`, so scripts that start the GUI need a `__main__` guard.
- Do not create a subpackage named `io`.

## Architecture and layering

Layout: `core/` (model, validation), `importers/` (STEP, mesh, URDF/xacro), `physics/`, `exporters/`, `app/` (the headless application layer), `ui/` and `viewport/` (the Qt GUI), `tests/`. Layering rules follow design doc sections 5 to 7.

- **Headless core:** `core/`, `importers/`, `physics/`, `exporters/` and `app/` must never import PySide6, pyvista or VTK, nor `rigidforge.ui` or `rigidforge.viewport`. Only `ui/` and `viewport/` may. This keeps everything else testable without a display, in CI or a cloud session. Fix any violation rather than working around it.
- **App layer (M2 task 27):** `rigidforge.app` holds what runs the app over the core, for any front end (the Qt GUI now, maybe a web UI later): the project document and its snapshot undo stack (`document`, `undo`), selection and visibility, joint making by picking (`mating`), the edit commands and their menu list (`commands`), the property panel's computed values (`mass_view`), open/save/recovery/autosave (`files`, asking through a `FilesHost`), the worker pool (`workers`), settings with a pluggable store (`settings`), and the workspace, action log, text and theme modules. It notifies through `app.events.Event` callbacks; `ui/` wraps each piece with Qt signals and widgets and should hold no logic a second front end would need. Put new non-widget logic in `app/`, with tests in `tests/app/` that use no Qt.
- Exporters are pure functions `RobotModel -> files`. Simulator-specific data lives in namespaced extension blocks (`extensions.urdf`, `.mjcf`, `.sdf`, `.usd`), each its own pydantic model.
- Picking: tessellate per B-Rep face and store a `face_id` cell-data array so a triangle pick maps back to a `TopoDS_Face`.
- USD export lives in its own module and emits a layered structure (geometry layer plus physics layer).

## Persistence

A project is a `*.rforge/` directory: `project.json` (canonical model), `assets/` (copied, content-hashed CAD and meshes), and `cache/`, `workspace.json` and `export/` (the GUI's default export folder; all gitignored). Full rules are in design doc section 7. The ones to keep in mind:

- Persist inputs, not derived data. Caches are keyed by a hash of geometry, scale, density, method and calc-code version. The geometry cache (`rigidforge.geometry_cache`, `cache/geometry`) holds pickles signed with a per-user key; never load a cache pickle without checking its signature, and bump `CACHE_VERSION` when what `load_step` returns changes. Collision hulls and coacd pieces (`rigidforge.collision_cache`, `cache/collision`) are plain `.npz` arrays named by `collision_cache.signature(part)`; bump `physics.collision.COLLISION_VERSION` when what they hold changes.
- Every link, joint and part is referenced by a stable UUID. Names are not keys.
- Joint frames are numeric and authoritative. B-Rep snap references are hints only. Since schema version 3 a joint stores both anchors (`origin` in the parent link, `child_anchor` in the child link), and a link stores its `placement` for when it has no parent joint; the child's geometry is never rewritten by a joint (design doc section 7, "Mating and placement"). Since version 4 a link holds named joint origins, and a joint made from them references them and is refreshed from them after each origin edit (`core.joint_origins.refresh_linked_joints`). Since version 5 the model holds measured groups (parts weighed together, `RobotModel.mass_groups`); a group's mass replaces its members' own mass sources, shared by one density (default) or by scaling their own densities. Since version 6 the model holds the project's material library (`RobotModel.materials`, seeded with presets), and a part's density can be linked to a material, following it when the material's density changes. Since version 7 the model holds link groups (`RobotModel.link_groups`, named folders of links in the tree; organisational only, never exported). Since version 8 each part has a collision shape (`Part.collision_shape`: mesh, one convex hull, or coacd convex pieces with `collision_threshold`); new parts default to a hull, and migrated parts keep their mesh so old projects export as before.
- JSON is written with sorted keys and stable ordering. `schema_version` drives dict-to-dict migrations that run before pydantic validation. Unknown extension keys must round-trip.
- User preferences (Edit > Settings; data in `rigidforge.app.settings`, dialog in `rigidforge.ui.settings`) live in `QSettings` (`~/.config/RigidForge/rigidforge.ini`), never in the project. When a new user-adjustable behaviour comes up, add it there; the user asked for this (2026-11-26). Tests get a temporary settings folder from `tests/ui/conftest.py`.
- Saves are atomic (temp file, fsync, rename). While open, the GUI keeps `rforge.lock` (PID and host) and an autosaved `project.recovery.json` in the project directory (`core.recovery`); both are gitignored.

## Milestone workflow

Milestones live in `doc/milestones.md`, which opens with the template below. Work one milestone at a time, one task per sitting.

1. **Brief.** Fill in the template. Resolve every "open before starting" item with the user first.
2. **Spikes first.** Run the milestone's risk spikes as throwaway scripts. Record findings in the design doc in the same change.
3. **Tasks in order.** Each task ends with its tests, passing `ruff check`, `ruff format --check`, `pyright` and `pytest`, and one commit. Tasks in `ui/` or `viewport/` are reported as untested in the GUI, with a manual checklist for the user.
4. **Close-out.** Check the "Done =" definition end to end, update the design doc and this file for changed decisions, and tag the milestone.

Branching: one branch per milestone (`m1-core`, `m2-gui`, `m3-formats`, `m4-release`), one commit per task, merged to `main` once the done definition passes. Do not commit to `main` directly. Commit or push only when the user asks.

Automation: the `/milestone-step` skill (`.claude/skills/milestone-step/SKILL.md`) does one task per run and keeps its state in `doc/milestone-progress.md`. A desktop-app scheduled task runs it every two hours. When it needs a decision it sets `Status: BLOCKED` and writes the question there; fill in the `Answer:` line to unblock it.

Template: Done = (one testable sentence) / Open before starting / Tasks (`->` dependencies) / Risks and spikes (top 3) / Testing / Out of scope.

## Setup and commands

uv + `pyproject.toml` + `uv.lock`, src layout (`src/rigidforge/`). Python 3.13 from `.python-version`. `uv` is in `~/.local/bin`.

```bash
uv sync                       # install runtime + dev dependencies
uv run ruff check             # lint (includes the headless banned-import rule)
uv run ruff format --check    # format check (uv run ruff format to fix)
uv run pyright                # type check (strict on core/ and exporters/)
uv run pytest                 # tests; gui/gazebo/isaac tests skip when unavailable
uv run pytest tests/test_scaffold.py::test_ocp_available_without_vtk_pin   # one test
uv run rforge-gui [path/to/project.rforge]   # the GUI (Wayland; tests use QT_QPA_PLATFORM=offscreen)
```

Packages (M4; Briefcase 0.4.7 on the system Python, AppImage in Docker, Flatpak on the freedesktop 26.08 runtime; design doc section 6, item 17, and the Flatpak notes in section 7). Output goes to `dist/`; `build/`, `logs/` and `.briefcase/` are gitignored.

```bash
scripts/package.sh deb        # dist/rigidforge_<version>-1~ubuntu-resolute_amd64.deb
scripts/package.sh appimage   # dist/RigidForge-<version>-x86_64.AppImage (needs Docker)
scripts/package.sh flatpak    # dist/RigidForge-<version>-x86_64.flatpak (org.flatpak.Builder from Flathub)
scripts/package.sh run-deb    # build and start the .deb build without packaging
uv run rforge licences        # third-party licence notices (rigidforge.app.notices)
uv run python scripts/benchmark.py 100 50   # time each stage on a 5000-part assembly (M4 task 5)
scripts/vm-test.sh stephen@stephen-Standard-PC-Q35-ICH9-2009   # clean-machine test in the ubuntu26.04 VM (SSH key, passwordless sudo)
dist/RigidForge-0.1.0-x86_64.AppImage [path/to/project.rforge]   # run the AppImage (FUSE 2, or APPIMAGE_EXTRACT_AND_RUN=1)
```

The GUI stack (`PySide6-Essentials`, vtk, pyvista, pyvistaqt) is the optional `gui` extra; the dev group installs it plus `pytest-qt`. `ui/`, `viewport/` and `tests/ui/` have nested `ruff.toml` files that lift the Qt/VTK bans but keep the PyQt bans. Dev dependencies include `cadquery-ocp-stubs` (same version as the OCP build) so pyright can see OCP's compiled symbols. Environment markers auto-skip in `tests/conftest.py`: `gui` needs PySide6, `gazebo` needs `gz` on PATH, `isaac` needs `ISAAC_PATH` or an importable `isaacsim`.

## Testing

- Compare computed inertia against analytic box, cylinder and sphere.
- Export round-trips: load MJCF in MuJoCo, URDF in yourdfpy, USD via `Usd.Stage.Open`, and run `gz sdf -k` when available.
- Persistence: save/load equality property tests, one golden fixture per schema version, and byte-identical exports from a loaded project versus the original in-memory model.
- Use pytest markers so environment-dependent tests skip cleanly instead of failing: `gui` (needs a display or Qt), `gazebo` (needs `gz`), `isaac` (needs Isaac Sim). Run Qt widget tests headless with `QT_QPA_PLATFORM=offscreen`.

## What Claude Code cannot verify

A headless run cannot confirm viewport or GUI behaviour: picking, joint snapping, layout, camera. When a change touches `ui/` or `viewport/`, say it is untested in the GUI and ask the user to check, rather than reporting it as working. The same applies to anything needing Isaac Sim or Gazebo that is not installed.

## Dependencies and licences

The project is MPL-2.0 and the stack mixes LGPL (PySide6), MIT, BSD, Apache-2.0 (cadquery-ocp-novtk, mujoco) and TOST (usd-core) licences. Check licence compatibility before adding a dependency, and record it in the design doc if it is not already there.

## Code style

Decided: ruff (lint and format) and pyright, with type hints on all public functions. Configuration lives in `pyproject.toml` (`[tool.ruff]`, `[tool.pyright]`).

- Pyright runs strict on `app/`, `core/` and `exporters/`, and basic mode on `importers/`, `physics/`, `ui/` and `viewport/` (OCP, VTK and pyvista have weak stubs).
- Use a ruff banned-api rule to forbid PySide6, pyvista and vtk imports in `app/`, `core/`, `importers/`, `physics/` and `exporters/`, and to forbid `pyqtSignal`. Keep the import-blocking test as a backstop.
- Commands (once `pyproject.toml` exists): `uv run ruff check`, `uv run ruff format --check`, `uv run pyright`, `uv run pytest`.
