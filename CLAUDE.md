# CLAUDE.md

Guidance for Claude Code (claude.ai/code) working in this repository.

## What this is

RigidForge is a desktop app (PySide6 + VTK) that builds robot models from CAD (STEP) and meshes and exports them to URDF, MJCF, SDF and USD. Licence MPL-2.0. Milestones M1 to M4 built it; 0.5.0 is the first release. Later work comes from GitHub issues on sgstreet/RigidForge and new milestones in `doc/milestones.md`.

## Where things are written down

| Document | Holds | Keep it current by |
| --- | --- | --- |
| `doc/rigid-forge-software-stack.md` | **The authority**: stack and versions, architecture, the file format, every settled decision and spike finding, open items (section 8). | Reading the relevant section before building, and updating it in the same change when a decision changes. |
| `doc/user-guide.md`, `doc/tutorial.md`, `README.md` | What users see: install, workflow, menus, settings, and the hexapod-leg tutorial (its steps are run by `scripts/tutorial_leg.py` and `tests/ui/test_tutorial.py`, so a UI change that breaks them shows up). | Updating them when a user-visible behaviour changes; redoing `doc/images/` (below) when the UI looks different. |
| `CHANGELOG.md` | Release notes. | An "Unreleased" entry for each user-visible change. |
| `doc/milestones.md`, `doc/milestone-progress.md` | The plan and the `/milestone-step` loop's state, GUI checklists and run log. | The workflow below. |
| `doc/claude-md-2026-11-29.md` | This file as it was through M4, with its dated history. | Nothing: an archive. |

Copies of the design doc elsewhere (the claude.ai Project) are not authoritative. Ask the user before building on anything the design doc marks as proposed or open, and check items marked **(verify)** against primary sources, not memory.

## Rules that are easy to get wrong

- Python **3.12 to 3.14**, developed on 3.13. Take dependency pins from design doc sections 4 and 5, and re-check PyPI before adding or bumping a package.
- PySide6 only: `Signal`/`Slot`, never `pyqtSignal`. Set `QT_API=pyside6` before importing pyvistaqt or qtpy, and never install a second Qt binding.
- Depend on `cadquery-ocp-novtk` directly, not `cadquery` or `cadquery-ocp` (they pin an old vtk). Read STEP with `STEPCAFControl_Reader` on an XCAF document so the assembly tree, names and colours survive. Call `STEPControl_Controller.Init_s()` before setting `xstep.cascade.unit`, or the setting is silently ignored.
- Each export format is **generated directly from the internal model**; never derive one format from another. `gz sdf -k` is an optional validator. The PyPI `sdformat` package is unrelated: do not use it.
- The model is a **tree plus optional loop-closure constraints**, not a DAG: single root, no cycles, unique names.
- **Units:** convert geometry to SI (m, kg) at the import boundary, then compute mass properties on the scaled geometry. Never rescale inertia tensors afterwards.
- Inertia is about the CoM. Use parallel-axis shifts only when merging parts into one link. Validate mass > 0, a symmetric positive-definite tensor, the triangle inequality on principal moments, and watertight meshes.
- `TopoDS_Shape` is not picklable: pass BREP bytes (`importers.tessellation.shape_to_brep`) to worker processes and return numpy arrays. Background work goes through `app.workers.WorkerPool` (a spawn pool; job functions live in headless modules such as `rigidforge.jobs`; results arrive only from `poll()`, which `ui.worker.WorkerService` calls from a main-thread timer). Cancel kills the process, because OCCT calls cannot be interrupted. coacd runs in a worker process; only VTK and Qt calls run on the main thread. Spawned workers re-import `__main__`, so any script that starts the GUI needs a `__main__` guard.
- Names that reach an export (links, joints, loop constraints) use `_2` for duplicates: USD prim names cannot hold `:` and SDF reserves `::`. Joint origins, never exported, use `:2` (`core.edits.unique_name`).
- Do not create a subpackage named `io`.

## Architecture and layering

`src/rigidforge/`:

| Package | Holds |
| --- | --- |
| `core/` | The model (pydantic), edits, validation, mating maths, project files, migrations, recovery. |
| `importers/` | STEP (OCP), meshes, tessellation per B-Rep face, face snapping. |
| `physics/` | Mass properties, inertia, collision hulls and coacd pieces. |
| `exporters/` | URDF, MJCF, SDF, USD (layered: geometry plus physics), each a pure function `RobotModel -> files`. |
| `app/` | The headless application layer for any front end: document and snapshot undo, selection and visibility, mating by picking, edit commands, open/save/recovery (`files`, through a `FilesHost`), workers, settings, notices. |
| `ui/`, `viewport/` | The Qt GUI. They wrap `app/` pieces in Qt signals and widgets and hold no logic a second front end would need. |
| `jobs.py`, `pipeline.py`, `cli.py` | Worker job functions, the headless build and export pipeline, and the `rforge` command. |
| `samples/` | The shipped sample project (`hexapod-leg.rforge`). |
| `testing/` | Model and STEP builders shared by tests, scripts and the sample. |

- **Headless core:** everything except `ui/` and `viewport/` must never import PySide6, pyvista or VTK, nor `rigidforge.ui` or `rigidforge.viewport`. A ruff banned-api rule enforces it (nested `ruff.toml` files in `ui/`, `viewport/` and `tests/ui/` lift the Qt/VTK ban but keep the PyQt ban), and an import-blocking test backs it up. Fix a violation; do not work around it.
- Simulator-specific data lives in namespaced extension blocks (`extensions.urdf`, `.mjcf`, `.sdf`, `.usd`), each its own pydantic model; unknown keys round-trip.
- Picking: each triangle carries a `face_id` cell-data array, so a pick maps back to its B-Rep face. Cell picks are exact (no picker tolerance).
- The app notifies through `app.events.Event` callbacks; `ui/` turns them into Qt signals.

## Persistence

A project is a single `*.rforge` file (a ZIP container, `core.container`) or a project folder kept for version control (`name/`; 0.5.0 named them `name.rforge/`); both hold `project.json` (the canonical model) and `assets/` (copied, content-hashed CAD and meshes). `core.store` puts both behind one interface (`ProjectStore`): code reads assets through `asset_files` (name to local file) and writes side files to `side_dir`, never to a path inside the project. A file's lock, recovery, workspace and caches go in per-project XDG folders; a folder keeps them inside (`cache/`, `workspace.json`, `export/`). The full rules are in design doc section 7. Keep in mind:

- Persist inputs, not derived data. Every link, joint, part and joint origin is referenced by a stable UUID; names are not keys. Joint frames are numeric and authoritative; B-Rep snap references are hints.
- JSON is written with sorted keys and stable order. Saves are atomic (temp file, fsync, rename). While open, the GUI keeps `rforge.lock` and an autosaved `project.recovery.json` in the project (`core.recovery`); untitled projects autosave beside the settings file.
- **Changing the model schema** means, in one change: bump `core.model.SCHEMA_VERSION`, add a dict-to-dict migration to `core.project.MIGRATIONS` (it runs before pydantic validation), add a golden fixture `tests/data/golden/project-v<N>`, rebuild the sample with `uv run python scripts/make_sample.py`, and describe the version in design doc section 7.
- **Changing the container** (the ZIP layout in `core.container`) means bumping `CONTAINER_VERSION` and adding `tests/data/golden/container-v<N>`; keep reading every older version. The `mimetype` entry stays first and uncompressed: the desktop's magic rule (`packaging/io.github.sgstreet.rigidforge.xml`) depends on it.
- Caches are keyed by a hash of their inputs and a code version. The geometry cache (`geometry_cache`, signed pickles: never load one without checking its signature) has `CACHE_VERSION`; collision arrays (`collision_cache`) have `physics.collision.COLLISION_VERSION`. Bump the version when what they hold changes.
- User preferences live in `QSettings` (`~/.config/RigidForge/rigidforge.ini`; data in `app.settings`, dialog in `ui.settings`), never in a project. New user-adjustable behaviour goes there (the user asked for this).

## Adding a feature

1. Read the design doc section it touches; if the design is not settled there, propose it and ask the user before building.
2. Put non-widget logic in `app/` (or lower), with tests in `tests/app/` or `tests/core/` that use no Qt; keep `ui/` to widgets and wiring.
3. Add tests (below), then make `ruff check`, `ruff format --check`, `pyright` and `pytest` pass.
4. Update the design doc, the user guide and README if users see it, and `CHANGELOG.md`.
5. For `ui/` or `viewport/` changes, write a manual GUI checklist and say the change is untested in the GUI.

## Workflow

- Work on a branch, never on `main`: one per milestone (`m4-release`, ...) or per piece of work. Commit or push only when the user asks; the `/milestone-step` loop commits one commit per task on its milestone branch. Stage explicit paths.
- Milestones live in `doc/milestones.md` (template: Done = one testable sentence / Open before starting / Tasks with `->` dependencies / Risks and spikes / Testing / Out of scope). Resolve "open before starting" items with the user, run spikes first and record findings in the design doc, then do the tasks in order. At close-out, check the "Done =" sentence end to end, update the docs, and ask before merging to `main` and tagging (`m1` ... `m4`).
- `/milestone-step` (`.claude/skills/milestone-step/SKILL.md`) does one task per run with its state in `doc/milestone-progress.md`, and a desktop-app scheduled task runs it every two hours. When it needs a decision it sets `Status: BLOCKED` and writes the question there; the `Answer:` line unblocks it.
- CI (`.github/workflows/ci.yml`) runs the four checks on pushes to `main`, milestone branches and `ci-*` branches and on pull requests, in an `ubuntu:26.04` container through `scripts/ci-checks.sh` (Qt's X11 platform under Xvfb, Mesa's software OpenGL, as an ordinary user). Dry-run it locally with the `docker run` line at the top of that script. The release workflow (`.github/workflows/release.yml`) runs on a `v*` tag: the checks, the three package builds, then a draft GitHub release; run by hand, it only builds.

## Commands

uv + `pyproject.toml` + `uv.lock`, src layout. Python 3.13 from `.python-version`; `uv` is in `~/.local/bin`.

```bash
uv sync                                  # runtime and dev dependencies
uv run ruff check                        # lint, including the headless import bans
uv run ruff format --check               # format check (uv run ruff format fixes it)
uv run pyright                           # types: strict on app/, core/, exporters/
uv run pytest                            # tests; gui/gazebo/isaac tests skip when unavailable
uv run pytest tests/test_scaffold.py::test_ocp_available_without_vtk_pin   # one test
uv run rforge-gui [path/to/project.rforge]   # the GUI
uv run rforge --help                     # the command line: build, export, validate, licences
uv run python scripts/make_sample.py     # rebuild the shipped sample project
uv run python scripts/benchmark.py 100 50   # stage timings on a 5000-part assembly
uv run python scripts/screenshots.py     # redo doc/images in a desktop session (needs OpenGL; not Xvfb); look at the PNGs after
```

Packages (Briefcase 0.4.7 on the system Python; design doc section 6 item 17 and section 7). Output goes to `dist/`; `build/`, `logs/` and `.briefcase/` are gitignored.

```bash
scripts/package.sh deb        # dist/rigidforge_<version>-1~ubuntu-resolute_amd64.deb
scripts/package.sh appimage   # dist/RigidForge-<version>-x86_64.AppImage (needs Docker)
scripts/package.sh flatpak    # dist/RigidForge-<version>-x86_64.flatpak (org.flatpak.Builder from Flathub)
scripts/package.sh run-deb    # build and start the .deb build without packaging
scripts/vm-test.sh user@host  # clean-machine test of all three packages over SSH
```

**Releasing:** set the version in `pyproject.toml` (twice: `[project]` and `[tool.briefcase]`) and `rigidforge.__version__`, run `uv lock`, and move the changelog's "Unreleased" entries under `## <version> (<date>)` (`scripts/release_notes.py` takes the release text from there). Build the three packages and run `scripts/vm-test.sh`. Then, with the user's go-ahead, push the branch and the tag `v<version>`: the release workflow checks that the tag matches the version, builds the packages on GitHub and drafts the release, which the user publishes. GitHub turns the `~` in an uploaded file name into `.`, so user-facing docs name the `.deb` `rigidforge_<version>-1.ubuntu-resolute_amd64.deb`. A version change makes `scripts/package.sh` start each format's build folder afresh.

## Testing

- Inertia against analytic box, cylinder and sphere.
- Export round-trips: MJCF loaded in MuJoCo, URDF in yourdfpy, USD with `Usd.Stage.Open`, and `gz sdf -k` when available.
- Persistence: save/load equality, one golden fixture per schema version (and per container version, `tests/data/golden/container-v<N>`), and byte-identical exports from a loaded project and from the in-memory model. `tests/conftest.py` points `XDG_CACHE_HOME`, `XDG_STATE_HOME` and `XDG_DATA_HOME` at temporary folders, so tests never touch the user's.
- Markers skip environment-dependent tests cleanly (`tests/conftest.py`): `gui` needs PySide6, `gazebo` needs `gz` on PATH, `isaac` needs `ISAAC_PATH` or an importable `isaacsim`. Qt tests run headless with `QT_QPA_PLATFORM=offscreen`, where the viewport cannot render: never assert on its pixels, though geometric picking works.
- Fix a regression with a test that fails before the fix.

## What Claude Code cannot verify

A headless run cannot confirm viewport or GUI behaviour: picking feel, joint snapping, layout, fonts, camera. When a change touches `ui/` or `viewport/`, say it is untested in the GUI and give the user a checklist, rather than reporting it as working. The same goes for anything needing Isaac Sim, Gazebo or the clean VM when they are not available, and for CI until it has run on GitHub.

## Dependencies and licences

MPL-2.0, over LGPL (PySide6, OCCT), MIT, BSD, Apache-2.0 (cadquery-ocp-novtk, mujoco) and TOST (usd-core) components. Check licence compatibility before adding a dependency and record it in the design doc. `app.notices` builds the third-party notices from installed metadata; a new dependency without a licence file needs a supplement there.

## Code style

ruff (lint and format) and pyright, configured in `pyproject.toml`; type hints on all public functions. Pyright is strict on `app/`, `core/` and `exporters/`, basic elsewhere (OCP, VTK and pyvista have weak stubs; `cadquery-ocp-stubs` matches the OCP build). Comments and docstrings say why, in plain sentences.

## This machine

- Isaac Sim 6.2.0 (the USD target, `exporters.usd.ISAAC_SIM_VERSION`) is installed at `/home/stephen/Workspace/isaac-sim`; set `ISAAC_PATH` there for the `isaac` tests.
- The clean-machine VM is `ubuntu26.04` in virt-manager: `scripts/vm-test.sh stephen@stephen-Standard-PC-Q35-ICH9-2009` (SSH key, passwordless sudo).
- Running `rforge-gui .` in the repo root writes `assets/` and `workspace.json` there (both gitignored or untracked): stage explicit paths.
