# Milestone template

- **Done =** one testable sentence
- **Open before starting:** unresolved decisions to settle with the user
- **Tasks:** ordered, one sitting each, `->` for dependencies
- **Risks and spikes:** top 3, each with a 1-2 hour spike
- **Testing:** unit, golden-file, headless, and manual checks
- **Out of scope**

Workflow and branching rules are in CLAUDE.md ("Milestone workflow").

---

# Milestone 1: Headless core, STEP to URDF + MJCF

## Context
Repo has only the design doc and CLAUDE.md. CAD library is already settled (OCP, `STEPCAFControl_Reader`). Single-user, local. Chosen scope: headless core + CLI, URDF and MJCF exports, synthetic fixtures. No GUI, no USD/SDF, no xacro, no re-import (all later).

## Milestone (1-2 weeks)
**Done =** `rforge build robot.step --out out/` (or a Python test) takes a generated 2-3 part STEP assembly, builds a tree model with a revolute joint, computes SI mass/CoM/inertia, validates, saves/loads a `*.rforge/` project, and writes URDF and MJCF. The MJCF compiles in MuJoCo, the URDF loads in yourdfpy, inertia matches analytic box/cylinder/sphere, and a reloaded project exports byte-identical files. CI runs headless with no PySide6/VTK installed.

## Tasks (each one sitting; `->` = depends on)
1. Scaffold: `.python-version` 3.13, `pyproject.toml`, uv lock, `.gitignore`, pytest markers (`gui`, `gazebo`, `isaac`), layout `core/ importers/ physics/ exporters/ tests/`. Confirm ruff + pyright choice with user, then record commands in CLAUDE.md.
2. Model (`core/`): pydantic Link/Joint/Part with UUIDs, SI units, extension blocks, loop-constraint stub. -> 1
3. Validation (`core/`): single root, no cycles, unique names, joint limits sane. -> 2
4. Analytic inertia (`physics/`): box/cylinder/sphere oracles plus parallel-axis merge helper, mass > 0, SPD, triangle inequality checks. -> 1
5. Synthetic fixture generator (OCP): STEP files with assembly names and colours. -> 1
6. STEP importer (`importers/`): XCAF reader to part tree, unit check, scale to SI at the boundary. -> 5, 2
7. B-Rep mass properties on scaled geometry (`GProp_GProps`), mass provenance recorded. -> 6, 4
8. Mesh importer + watertight check (trimesh), mesh inertia. Formats: STL, OBJ, DAE and 3MF. For 3MF, read the model unit and scale to SI at the boundary, apply build-item and component transforms, and import each object as a candidate part. -> 2, 4
   - Add a synthetic 3MF fixture (a box in mm with a transform) and test that bbox, volume and inertia in SI match the analytic values.
   - Spike (1 h): load a real 3MF (for example from a slicer) and check units, transforms, multiple objects and watertightness.
9. Persistence: `project.json` (sorted keys, atomic save), `assets/` content-hash copy, `schema_version` + first golden fixture. -> 2
10. URDF exporter (lxml, pure function). -> 3, 7
11. MJCF exporter, compiled with MuJoCo. -> 3, 7
12. CLI (`rforge build`, `rforge validate`) wiring import -> save -> export. -> 9, 10, 11
13. Round-trip + determinism tests, import-boundary check that headless packages never import PySide6/VTK. -> 12
14. Update design doc with decisions from the spikes. -> spikes

### Hexapod leg fixture (tests/data/hexapod-leg)
Eight mm STEP files, each at its own origin: `coxa-frame`, `femur-frame`, `tibia-frame` (one solid each, one mirror half of the link), `tiba-shaft`, and the XL330 servo (`xl330-Body` assembly plus drive horn, idle horn and idle cap). Added tasks:
- **15. Instancing and mirror import.** Place a part as a rigid copy (rotation plus translation, no new geometry) or as a mirror about a plane of its own file's coordinate system (baked into the B-Rep before mass properties, no negative scale). -> 6, 7
- **16. Servo assembly.** Import the XL330 once as an assembly and instance it per link, with parallel-axis merging into the link. -> 6, 7
- **17. Measured-mass calibration.** Per part, a measured mass sets a density scale factor so computed mass matches; inertia scales with it at fixed shape. -> 7
- **18. Servo inertia override.** Accept a manufacturer inertia tensor, check its frame and CoM, and validate it as SPD. -> 4, 16
- **19. Leg assembly script.** Build the 3-joint leg (coxa yaw, femur pitch, tibia pitch), export URDF and MJCF with position actuators, and run the FK comparison. -> 12
- **Extra spike:** mirror correctness (positive volume, CoM mirrored, inertia equal after axis mirroring, no inside-out mesh in the exports).
- **Material:** PETG, 25% infill; the effective density is set from measured link mass, not a handbook value.
- **MJCF actuators:** position actuators are in M1 (rough kp, damping, effort limits, XL330 values to be verified against the datasheet).
- **Leg layout (from user, 2026-11-15, plus geometry inspection):** each servo is sandwiched between two mirrored frame halves. The coxa servo horn points up (servo z+ = world z+). The femur and tibia servos are rotated so servo z+ = world y+. XL330 local frame: origin on the horn axis, horn axis = z, body spans x -24.5..9.5, y ±10, z ±11.5 mm. Both horns have a 4-bolt pattern at 6 mm radius, matched by the frames' bolt patterns at their origins.
- **Proposed interpretation (to confirm):** coxa link = coxa frames + femur servo body (femur horn axis along y at x = 43.5 mm); femur link = femur frames + tibia servo body (tibia axis at x = 47.5 mm); tibia link = tibia frames + shaft (shaft along x). The coxa servo body belongs to the base. Horns rotate with the child link, so their mass goes to the child. Frame halves are placed by mating their bolt pattern to the drive horn and idle horn on opposite sides of the servo, not by mirroring about the file origin alone.
- **Confirmed (user, 2026-11-15):** the link breakdown above is right, and the coxa servo body belongs to the base. The drive horn is on servo z+ (idle horn on z-). The tibia frame origin is the tibia servo origin (joint axis). The shaft is centred between the tibia frame pair at the far end, along x, and the tibia link is 75 mm from joint axis to shaft tip.
- **From geometry (tibia-frame.step re-exported 2026-11-16):** the frame spans y -19.5..0, and its origin is on the seam face, which is the pair's centre plane and the tibia servo's centre plane. The shaft groove (r 3.58 mm, x = 31..45 mm, 14 mm deep) is a half-hole in the seam face, so the 44 mm shaft spans x = 31..75 mm, consistent with the 75 mm link length.
- **Femur frame (user, 2026-11-15):** origin is on the flange face opposite the servo horn; the flange is 2 mm thick. Geometry agrees: large y-normal planes at y = 0 and y = 2 mm.
- **Horns (user, 2026-11-15):** each horn's outer face is 3 mm from the servo body face, so at servo z = ±14.5 mm (body faces at ±11.5). The drive horn file's outer face is at its z = 1.45 mm, so the drive horn origin sits at servo z = +13.05 mm.
- **Frame offsets (verified 2026-11-16):** the servo centre is at the coxa frame origin, at y = +16.5 mm in the femur frame file (origin on the outer flange face), and at the tibia frame origin. With each horn's outer face at 14.5 mm from the servo centre (11.5 mm body half-thickness + 3 mm), every frame's horn face seats flush: frame material starts at 14.5 mm, with zero overlap and zero gap.
- **Tibia pair (user screenshot, 2026-11-16):** a U shape. The two arms bolt to the tibia servo horns, and the far-end blocks meet at the centre seam, clamping the shaft, which exits the end face centred. The groove radius (3.58 mm) is deliberately smaller than the shaft (3.76 mm) for a press fit, so the interference check must allow this shaft-to-groove overlap.
- **Second half of every pair (user, 2026-11-16):** coxa, femur and tibia pairs all use a copy of the same frame rotated 180° about the frame's x axis through the servo centre (the same printed part used twice; no mirrors in this leg). Verified: zero overlap within each pair (gaps: coxa 9 mm, femur 19 mm, tibia 0 mm, i.e. touching at the seam), and the tibia shaft overlaps each groove by 28.3 mm³ (the press fit). The model still supports mirrored copies for other designs; task 15 covers both.
- **Pre-assembled link fixtures (added by the user 2026-11-20, committed 2026-11-23):** `coxa-link.step`, `femur-link.step` (frame pair, XL330 servo, drive horn, idle horn, idle cap, M2 screws; 39 leaves each), `tibia-link.step` (tibia frame pair, shaft, `foot`, horns, cap, screws, bolts, nuts; 25 leaves) and `test-leg-link.step` (test-fixture frame pair, coxa servo, brass inserts, screws; 34 leaves), all in mm. For the mating design (M2 task 9) and GUI testing; the M1 leg build keeps using the individual part files.
- **Placement check for task 19:** after assembling, compute the Boolean common volume between every pair of parts (must be ~0) and check that each frame flange touches its horn face (gap ~0). This catches wrong offsets or mirror sides automatically.
- **Resolved for task 19 (user, 2026-11-17):** servos mate to frames by faces, with the 4-bolt pattern as reference. Joint limits: coxa +-90 deg, femur +-90 deg, tibia -90 to +150 deg; home (CAD pose) is 0 for every joint. Effort and velocity from the datasheet (XL330-M288-T at 5.0 V: stall 0.52 N·m, no load 103 rev/min, verified on emanual.robotis.com 2026-11-17). Link masses use PETG 25% infill (318 kg/m³) until the user weighs the links. Servo mass, CoM and tensor come from the ROBOTIS "moment of inertia" PDF for the XL330-M288 (18.0 g).

Tasks 4, 5 and 2 can proceed in parallel after 1.

## Top risks and spikes (do first, ~1-2 h each)
1. **STEP loading/units.** Spike: generate a mm-based STEP in OCP, read via `STEPCAFControl_Reader`, print names, colours, bbox, and the effect of `xstep.cascade.unit`. Resolves a design-doc (verify) item.
2. **Inertia accuracy.** B-Rep exact vs mesh, non-uniform density, hollow parts. Spike: compare `GProp_GProps` and trimesh on a box with a hole against the analytic result; decide the policy for parts with manual mass override (scale the inertia at fixed shape, not a tensor rescale).
3. **URDF vs MJCF semantics.** Spike: hand-write one 2-link robot in both, load in yourdfpy and MuJoCo (check the 4.0 `MjSpec` API, a (verify) item), compare FK at a few joint angles. Watch for MJCF `fusestatic`/`balanceinertia`, inertial frames, and joint axis/limit conventions.

## Testing
- Inertia: parametrised analytic box/cylinder/sphere, tolerance 1e-6 relative; parallel-axis merge vs a single compound solid; hypothesis tests for SPD and triangle inequality.
- Exports: golden-file tests (normalised XML) for a fixed model; MuJoCo compile succeeds; yourdfpy loads; FK agreement between the two at random joint angles.
- Kinematic validation (headless): table-driven bad models (two roots, cycle, duplicate name, zero mass, NaN limits) assert specific error codes.
- Persistence: hypothesis save/load equality, golden project per schema version, unknown extension keys round-trip, exports byte-identical after reload.
- Layering: a test that imports `core`, `importers`, `physics`, `exporters` with PySide6/VTK blocked.

## Out of scope for M1
SDF, USD (Isaac Sim version unpinned), xacro import, CAD re-import, any `ui/` or `viewport/` work.

---

# Milestone 2 (1-2 weeks): GUI over the M1 core
Starts after M1 is done. All GUI behaviour is **untested by Claude headless**; each task ends with a manual check by you.

## Done =
Open the app, import a STEP file, see the part tree and a 3D view, click a part (and a face) to select it, create a link and a revolute joint by snapping to a cylindrical face axis, edit joint limits/mass/density in a property panel, see mass/CoM/inertia and validation warnings live, undo/redo, save/reopen the `*.rforge/` project (camera/layout restored), and export URDF + MJCF from a dialog. Imports and tessellation run off the UI thread without freezing it.

## Tasks (`->` = depends on)
1. UI scaffold (`ui/`): `QT_API=pyside6`, main window, dock layout, `workspace.json` load/save. Core packages stay Qt-free. -> M1
2. Background worker: process pool for STEP load/tessellate (BREP bytes in, numpy out), progress + cancel via `Signal`/`Slot`. -> 1
3. Viewport (`viewport/`): `QtInteractor`, per-part actors from tessellation with `face_id` cell data, camera reset, axes. -> 2
4. Project tree + selection model shared by tree and viewport. Unassigned parts are grouped by source file and STEP assembly hierarchy; selecting a file or sub-assembly node selects all its parts (decided 2026-11-17). -> 1, 3
5. Face picking: triangle pick -> `face_id` -> `TopoDS_Face`; highlight; report surface type (cylinder axis / plane normal) via `BRepAdaptor_Surface`. -> 3
6. Command layer + `QUndoStack`: add/remove link, set joint, edit properties as model commands. Includes assigning parts to links: "Make link from selection" (one new link holding the selected parts, so a multi-part STEP file becomes one rigid body) and moving parts between links or back to unassigned, all undoable. -> 4
7. Joint creation by snapping: axis from picked cylinder, origin from face; store numeric frame, snap ref as hint only; joint frame gizmo. -> 5, 6
   - Open (2026-11-18): bringing a separately imported child onto its parent (mating). A two-pick mate was built and reverted at the user's request: "we need to develop a better method and model". This is now task 9; until it is done, Ctrl+J is the one-pick joint, which records the child where it is.
8. Property panel: mass source (density x volume vs explicit), joint limits/type/axis, manual inertia override. -> 6
9. Mating design (added 2026-11-23 at the user's request; later tasks renumbered; design agreed and built 2026-11-24, see design doc sections 7 and 8). Design with the user, then build: how a joint brings a separately imported child onto its parent (what is picked, how the child moves, face-to-face vs coaxial, rotation and offset about the axis), what the model stores about a mate beyond the numeric joint frame, and what undo, deleting the joint, re-import and saving do with it. Record the agreed design in the design doc (section 7 model, section 8 open item closed) before writing code; then implement it with headless tests of the mate math and a GUI checklist. Lessons from the reverted attempt are in design doc section 8. -> 7, 8
   - Includes numeric positioning (added 2026-11-24 at the user's request): translation (mm) and rotation (deg) fields in the property panel for a root link (moves the link with its parts and anything jointed below; a link with a parent joint shows its joint origin instead) and for a single part within its link (or read-only for parts of an imported assembly, to be decided). Undoable. Today only a joint's origin has these fields.
   - Open before starting: the design, agreed with the user. The loop asks rather than builds.
10. Joint origins (added 2026-11-24 at the user's request, modelled on Fusion 360's Joint Origin; later tasks renumbered). A link holds named joint origins: a frame in the link (ID, name, pose, snap hint), schema version 4. Create one on a selected link by picking a face (snaps as the mate does: bore or shaft axis, flat-face normal at the click, or the bore beside the click) or between two parallel faces; edge-intersection placement waits for edge picking. Edit the name and, as for a link's geometry, the rotation (deg) and shift (mm) from the snapped frame with ±90° buttons about its x, y and z, and Reset to Snap, in the property panel (changed from Fusion's offset/angle/flip at the user's request, 2026-11-24). Shown as a sphere plus a small triad on top of the parts (highlighted when selected, pickable), under a "Joint origins" group per link in the tree with visibility checkboxes, and View > Show Joint Origins. Ctrl+J accepts a joint origin or a face on either side; two joint origins give origin = the parent's frame and child anchor = the child's frame flipped so the z axes oppose, with the dialog's flip, rotate, offset, type, axis and limits. **Linked** (user decision 2026-11-24): a joint made from joint origins references them, so editing an origin moves the joint and child; deleting a referenced origin leaves the joint with its last numbers. -> 9
11. Live physics/validation panel: recompute via cache (keyed by hash), show inertia ellipsoid/CoM marker, list validation errors, click error -> select item. -> 4, 8
12. Joint slider preview (FK with scipy), values saved in `workspace.json`. -> 7
13. Save/open/recover: file dialogs, autosave recovery file, lock file, stale-source hint (no re-import yet). -> 6
14. Export dialog: pick targets, output dir, run exporters in worker, show MuJoCo compile / validation result. Writes visual and collision mesh files from the B-Rep tessellation (the M1 gap), honouring each part's `visual` and `collision` flags (schema version 2). COLLADA visual meshes for URDF added at the user's request (2026-11-25). -> 11
15. Error dialogs and empty states (from the original polish task): a clear dialog for an unsupported or unreadable STEP file instead of a traceback, and empty-state hints in the tree, the viewport and the panels when nothing is loaded or selected. -> 13
16. Viewport colours (from the GUI checks of M2 tasks 3 and 5): a selection highlight that stays distinct from red and orange part colours (the coxa frame is red in its STEP file), and readable black parts on the dark viewport (edges, a lighter background or a headlight, to be chosen with the user). -> 5
17. Unify the orient UI: one look and behaviour for every place that rotates or shifts a frame (a link's Orient geometry, a joint origin's Orient section, and the numeric pose fields for root links, parts and joints). -> 9, 10
18. Move the viewport's orientation axes to the upper right corner, and orient the default view so +x points to the upper right. -> 3
19. Add a view cube (like Fusion 360's ViewCube) for changing the viewport orientation: click a face, edge or corner to turn the camera to that view. -> 18
20. Add a project material density library: named materials with densities (for example PETG, PLA, steel, brass) kept with the project, chosen from a list when setting a part's or link's density instead of typing a number. Part.material exists in the model already; Decided by the user (2026-11-26): parts are linked to a library entry and follow its density; the library starts with common presets (also added to existing projects). -> 8
21. View and use a part's material: show the material a part carries (its `Part.material`, and any material name and density its STEP file gives through XCAF) in the property panel and the tree tooltip, and let it set the part's density (directly, or through the matching library entry). Checked 2026-11-24: the hexapod files carry a material name and density per product (STEP `material property` definitions, read by `STEPCAFControl_Reader` with `SetMatMode(True)` as an `XCAFDoc_Material` linked by `XCAFDoc.MaterialRefGUID_s()`): coxa frame "PET Plastic" 1541 kg/m³; XL330 case parts and screws "Steel" 7850; LED cap "Acrylic, Clear" 1190; connector shell and pins "PET Plastic". The file states kg/m³, but XCAF reported 0.001541 for PET (g/mm³ in a reader at OCCT's default unit), so the unit conversion must be checked under the importer's metre setting. The materials are CAD defaults, not checked values: the XL330's plastic case is tagged Steel. -> 20
22. Duplicate a collection of links and joints with rename (added 2026-11-25): select links (for example one hexapod leg's subtree) and the joints between them, and copy them as one unit. The copy gets new UUIDs for every link, joint, joint origin, part and measured group, with all references remapped inside the copy (joint parent/child, joint origin links, group members); parts reuse the same assets. A rename rule (find and replace, or a prefix or suffix, for example `l1_` to `r1_`) names the copies, and the names are checked unique before the edit is applied. One undo step. To be decided with the user: where the copy attaches (a new joint to a chosen parent link, or unattached at the original pose) and whether it can be mirrored (task 15 of M1 supports mirrored parts). Before building it, discuss with the user how the link and joint tree should look for a robot made of repeated assemblies, for example a hexapod with six identical legs attached to one body: whether each leg is a plain copy in the tree (a body root with six leg subtrees, each joined by its own coxa joint) or a reusable leg definition placed six times, how the copies are named and found in the tree view, and whether an edit to one leg should reach the others. Decided by the user (2026-11-26): plain, independent copies (one definition placed several times is enhancement sgstreet/RigidForge#3); a joint from outside the selection into it is copied too, so the copy hangs off the same parent, and the joint gains a Parent origin choice to move it to another of the parent's joint origins; no mirroring (enhancement sgstreet/RigidForge#4). -> 6, 10
23. Context menus and shortcuts for every action (added 2026-11-25): every action the GUI offers (menus, toolbar, panel buttons, tree and viewport operations) is also on a right-click menu wherever it applies, and the menu holds only what applies to what was clicked and the current selection (a link, joint, joint origin, part, a mix of them, empty space in the tree, or the viewport), with items that cannot apply hidden or disabled. Every action has a keyboard shortcut (standard keys where the platform has one, such as Delete, Ctrl+D, F2 for rename; no clashes, and none swallowed by the viewport's VTK key handling), shown in its menu item and tooltip, and listed in a Help > Keyboard Shortcuts page. Also add File > Open Recent (added 2026-11-26 at the user's request): a submenu of the projects most recently opened or saved, newest first (up to 10; the number kept is an Edit > Settings item), each shown by its name with the full path in the tooltip, plus Clear Recent. The list is the user's, kept in `QSettings` with the other settings (never in a project). A project that no longer exists is shown disabled, or removed with a message when chosen. Opening one asks to save unsaved changes first, as File > Open does. Comes after the other polish tasks so it covers their actions too. -> 15, 16, 17, 18, 19, 20, 21, 22
24. Ctrl+C stops the GUI (added 2026-11-26): pressing Ctrl+C in the terminal that runs `rforge-gui` does nothing today, because Qt's event loop runs in C++ and Python's SIGINT handler never gets to run. Make Ctrl+C (and SIGTERM) close the app the way File > Quit does, but with no dialog: unsaved edits are left in the recovery file (task 13) and offered next time, `rforge.lock` is released, and the worker processes are stopped; a second Ctrl+C exits at once. The usual ways: `signal.set_wakeup_fd` with a `QSocketNotifier`, or a short `QTimer` that lets Python run its handlers; check which works with the spawn worker pool and the portal file dialogs. Tested headless by sending the signal to a running window. -> 13
25. Faster project and STEP loading (added 2026-11-26): measure first, on the hexapod project and the large link files: time each stage (STEP read and XCAF transfer, tessellation, per-face descriptions, unit mass properties, BREP serialisation, pickling the results back, building viewport meshes, tree and panel rebuilds) and record the numbers in the design doc. Then cut the largest costs. Candidates: an on-disk geometry cache in `cache/` keyed by file hash, scale, mesh detail and calc-code version (design doc section 7: persist inputs, cache derived data), so reopening a project skips OCCT; loading files in parallel across the worker pool; tessellating once for display and reusing it; avoiding repeated full tree and panel rebuilds while geometry arrives. Done = the hexapod project's open time and a large STEP import time, before and after, with the cache's cold and warm times. -> 13
26. Link groups in the project tree (added 2026-11-26): named groups of links, for example "leg 1" holding a coxa, femur and tibia link, shown as folders in the tree's Links section. A link is in at most one group; a group need not follow the joint tree. Selecting a group selects its links, so Duplicate, Hide, Isolate and the mass editor act on a whole leg; Rename and Delete work on the group (deleting a group keeps its links). Duplicating a group copies its links (as in task 22) and makes a renamed group ("leg 1" to "leg 2" through the rename rule). Kept in `project.json` (schema version bump, migration and golden fixture). Organisational only in M2: no export changes. URDF has no grouping (xacro macros expand to a flat file); MJCF nests bodies by the kinematic tree and has `childclass`, `<replicate>` and `<attach>`; SDF has nested models and `<include>`; USD has prim hierarchies, references and instancing (all from memory, to be verified before an exporter uses them). Mapping a group that is a clean subtree to an SDF nested model or a USD prim belongs with one definition placed several times (sgstreet/RigidForge#3). -> 6, 22
27. Headless app layer (added 2026-11-27 at the user's request, before the GNOME look, so that another front end such as a web UI can reuse it): the logic that runs the app was written inside `ui/` and is tied to Qt, so a second front end would have to rewrite it. Move it into a new headless package `rigidforge.app`, held to the same import ban (ruff banned-api) and layering test as `core/`, and make `ui/` a thin Qt layer over it. What moves: the project document (model, loaded geometry, joint preview pose, world transforms, save with asset copying, `expand_groups`) with plain callbacks instead of `Signal`s, and a pure-Python snapshot undo stack with merge keys in place of `QUndoStack`/`QUndoCommand` (`ui/document.py`, `ui/commands.py`); selection and hide/isolate state (`ui/selection.py`, `ui/view_state.py`); the display dataclasses `PartDisplay` and `JointDisplay` out of `viewport/scene.py`, so the document no longer pulls in pyvista; the joint-making math now in `MainWindow` (`MatePick`, `mate_pick`, `_mate_problem`, `_mate_edit`, `origins_align`, the between-faces origin, `_create_joint_origin`); a command list (id, label, shortcut, enabled check, run) behind `ui/actions.py`, which Qt menus are built from; the values the property panel computes (measured-group shares, own-source totals, `mass_source_label`, `limits_for_type`); the open, save, lock, recovery and autosave flow (`ui/project_files.py`), asking questions through an `ask(title, text, choices)` interface; the worker process pool, reporting through callbacks, with the Qt `WorkerService` as an adapter that hands results to the main thread; the `Settings` dataclass and its defaults (today imported from dialog modules) with swappable storage (`QSettings` in the GUI); and the Qt-free `ui/text.py`, `ui/action_log.py` and `ui/workspace.py`. Qt wrappers keep the signals the widgets use, so behaviour is unchanged. Update CLAUDE.md's layering rules and the design doc in the same change. Done = every existing test passes with behaviour unchanged, `rigidforge.app` imports with Qt, pyvista and VTK blocked (the layering test covers it), and its document, undo, selection, mating, commands, files and workers have headless tests that do not use Qt. Out of scope: the web UI itself. -> 26
28. Look more like a GNOME app on Ubuntu (added 2026-11-25 as task 24; moved last as task 27 at the user's request, 2026-11-26; task 28 since the app layer went before it, 2026-11-27): today the GUI uses Qt's Fusion style with the desktop's light/dark palette (`rigidforge.ui.style`), which reads as a generic Qt app. Bring it closer to GNOME/Adwaita (Ubuntu's Yaru): accent colour, fonts, spacing, rounded controls, flat toolbars, dialog button order and wording, and icons from the desktop's icon theme (`QIcon.fromTheme`). Qt has no GTK header bar, so how far to go (a stylesheet over Fusion, or an Adwaita-style Qt theme package, checked for licence and maintenance first) is to be decided with the user, with screenshots side by side with a GNOME app such as Files. Decided (user, 2026-11-27): a stylesheet over Fusion, built from the desktop's palette, with a setting to switch back to plain Fusion; no Adwaita Qt theme package. -> 1

Tasks 15 to 23 and 28 (the GNOME look, numbered 24 until the user moved it last on 2026-11-26, when Ctrl+C, faster loading and link groups became 24 to 26, and 28 once the app layer became task 27 on 2026-11-27) were one polish task until the user asked for them to be split (2026-11-25); the requests behind them date from 2026-11-24 and 2026-11-25.

Tasks 5 and 6 can run in parallel after 3/4.

## Top risks and spikes
1. **pyvistaqt + PySide6 integration.** Spike (1 h): minimal `QtInteractor` window with `QT_API=pyside6`, no second Qt binding installed, on your Linux GPU/Wayland setup; confirm `usd-core` import does not break it (design-doc verify item).
2. **Face picking fidelity.** Spike: tessellate a cylinder-through-box per face, pick with `vtkCellPicker`, confirm `face_id` -> `TopoDS_Face` -> correct axis; check cost on a ~100-part assembly.
3. **Threading/responsiveness.** Spike: load a large STEP in the process pool, confirm the UI stays live and cancel works; confirm results marshal to the main thread only for VTK calls.

## Testing
- Headless Qt (`QT_QPA_PLATFORM=offscreen`, marker `gui`): model/command tests with `QUndoStack` (do/undo/redo restore model equality), selection-model sync, workspace.json round-trip, worker `Signal` delivery with `pytest-qt`.
- Pure-logic unit tests (no Qt): face-id lookup, snap-frame math (cylinder axis -> joint frame), FK preview vs yourdfpy.
- Not verifiable by Claude: rendering, picking feel, gizmo, layout. Each task gets a short manual checklist; I will say "untested in GUI" and ask you to confirm.

## Open before starting M2
Code style/tooling (ruff + pyright) must be confirmed; the Isaac Sim version, xacro semantics and re-import rules remain unresolved and are deferred to M3+.

---

# Milestone 3 (outline): Remaining formats and CAD workflow
Starts after M2. Needs the open items below resolved first.

## Done =
Export SDF and USD from the same model, re-import a changed CAD file with a change report, and generate collision geometry, without losing joint frames or overrides. (URDF/xacro import was removed from M3 on 2026-11-28 at the user's request; it is enhancement issue sgstreet/RigidForge#5.)

## Tasks (`->` = depends on)
1. Pin Isaac Sim 6.2 and confirm its USD layer conventions (design doc verify item). The target is 6.2, corrected by the user on 2026-11-28 (6.3 was a mistake). The conventions were found in the installed 6.2.0-rc.14 by spike 1 and built into the USD exporter by task 3. What is left: record the version in a constants file (for example `ISAAC_SIM_VERSION` in `exporters/usd.py`, also written into the package's layer metadata), and confirm against the 6.2.0 general release (2026-10-13) that the release candidate's layout and schema names did not change.
2. SDF exporter (lxml, direct from the model); validate with `gz sdf -k` under the `gazebo` marker. -> M1
3. USD exporter in its own module: geometry layer plus physics layer, tuning in `extensions.usd`; check with `Usd.Stage.Open`, and open in Isaac Sim under the `isaac` marker. -> 1
4. Collision workflow: coacd in a worker process, hull cache keyed by hash, stale flags. -> M2
5. CAD re-import: import records, matching (XCAF name/path, then volume + bbox, then ask), preserved vs recomputed data, change report, orphans, undoable. Rules must be confirmed first. -> M2
6. Stale-source detection on project open, offer re-import. -> 5
7. (Removed from M3 on 2026-11-28 at the user's request: URDF/xacro import is now enhancement issue sgstreet/RigidForge#5, with the confirmed rules and spike 3's findings. Numbering kept so task 8 stays task 8.)
8. Loop-closure constraints: UI to add them, validation, MJCF/SDF export (URDF warns). -> M2

## Risks and spikes
1. **USD/Isaac conventions.** Spike: hand-author a 2-link USD with `UsdPhysics`, open it in the pinned Isaac Sim version.
2. **Re-import matching.** Spike: re-export a modified STEP and test whether name/path matching survives.
3. **xacro resolution.** Spike: expand a real-world xacro using `$(find pkg)` and see what fails.

## Testing
Golden files for SDF and USD, `gz sdf -k` and Isaac checks under their markers, re-import fixtures (moved, resized, removed and added parts). (The xacro round-trip test goes with sgstreet/RigidForge#5.)

## Open before starting M3
Resolved by the user on 2026-11-28: target Isaac Sim 6.2 (first given as 6.3, corrected by the user the same day), and the xacro import semantics and re-import rules confirmed as proposed in the design doc (sections 5 and 7).

---

# Milestone 4 (outline): Release hardening and Briefcase packaging

## Done =
A Briefcase-built Linux package (`.deb`, and an AppImage) installs and runs on a clean Ubuntu 26.04 Wayland virtual machine, opens the hexapod leg sample project, and exports all four formats; it is published as RigidForge 0.5.0, a GitHub release tagged `v0.5.0`.

## Tasks
1. Packaging spike: build a minimal Briefcase app bundling PySide6, VTK, cadquery-ocp-novtk and usd-core, as both a `.deb` (Briefcase's system package) and an AppImage. Check that the Wayland plugin, the OpenGL context and USD `plugInfo.json` resources work from each. (Briefcase's docs call system packages and Flatpaks more reliable than AppImages for distribution; the spike says whether the AppImage holds up.)
2. Briefcase config in `pyproject.toml`; build and run scripts. Record the exact commands in CLAUDE.md.
3. Fix bundling gaps found in the spike (data files, plugin paths, licence notices for LGPL PySide6 and TOST usd-core).
4. Clean-machine test: a fresh Ubuntu 26.04 virtual machine in virt-manager (the user's choice), with a virtio GPU with 3D acceleration so OpenGL works. Install the `.deb`, and separately run the AppImage, then open the sample project and export all four formats. Script the install and the export without a window; the user runs the GUI checklist in the VM.
5. Schema-migration tests for every version, crash-recovery polish, performance pass on large assemblies.
6. Sample project: the hexapod leg (the user agreed to ship its CAD; built by `rigidforge.testing.hexapod_leg` from `tests/data/hexapod-leg`), installed with the package and offered from the GUI (for example Help > Open Sample Project). Then user docs and release notes, and the version: 0.5.0 (in `pyproject.toml` and `rigidforge.__version__`, now 0.1.0), released as a GitHub release on sgstreet/RigidForge tagged `v0.5.0` with the `.deb` and the AppImage attached. Creating the release, tagging and pushing are the user's go-ahead. Done last: -> 8, 9.
    Added by the user on 2026-11-29:
    1. A user-friendly `README.md` (now empty), with the logo (from `src/rigidforge/ui/brand/`): what RigidForge does, install from the `.deb`, AppImage or Flatpak, a first robot from the sample project, the export formats, building from source, and the licence.
    2. CI: GitHub Actions on sgstreet/RigidForge running `ruff check`, `ruff format --check`, `pyright` and `pytest` headless (`QT_QPA_PLATFORM=offscreen`; the `gazebo` and `isaac` tests skip). Package builds in CI are not part of this unless the user asks.
    3. Keep a copy of the current `CLAUDE.md` in `doc/` (the repo's docs folder), then refactor `CLAUDE.md` for future maintenance and feature work: the milestone-by-milestone history and settled decisions move to the design doc or the copy, and it keeps the rules, layering, commands and workflow a new session needs.
    4. (Added later the same day.) A release workflow: a `v*` tag builds the three packages on GitHub and drafts the release with them.
7. Icons and splash screen (added 2026-11-28 at the user's request). Source: the user's brand kit, kept outside the repo at `~/Documents/rigid-forge-brand`, which holds:
    - SVG masters (the icon, a simplified small icon for 32 px and below, and horizontal and stacked logos for dark and light backgrounds, with and without a solid background);
    - PNG renders (icon at 16 to 1024 px, plus the logos);
    - `rigidforge.ico` and `rigidforge.icns`;
    - the colours: dark steel #17202B, off-white #F1F4F7, red #C1121F.

    Copy the files the app needs into the package, as Qt resources or package data under `ui/`, and record their source and licence (the user's own) in the design doc. Then:
    - **Window and taskbar icon:** a `QIcon` built from each PNG size. On Wayland the compositor takes the icon from the `.desktop` file that matches the app ID, so also set `QGuiApplication.setDesktopFileName` and install the icon and a `.desktop` entry with the package.
    - **Briefcase:** the `icon` setting, with the PNG sizes it asks for on Linux (and `.ico`/`.icns` if Windows or macOS builds come later).
    - **Splash screen:** shown while the main window builds and a project opens. Use the horizontal logo, choosing the dark or light version from the desktop's colour scheme, with a status line (loading geometry, opening the project). It closes when the window appears, can be turned off in Edit > Settings, and must not delay start-up.
    - **About:** Help > About shows the logo, the version and the licences.

    Untested in the GUI by Claude; checklist for the user. -> 2
8. Flatpak (added 2026-11-29 at the user's request, reversing the 2026-11-28 "no Flatpak"). Build a Flatpak with Briefcase (`briefcase build linux flatpak`) beside the `.deb` and the AppImage: pick the runtime (Briefcase's default freedesktop runtime, or KDE's, which carries Qt) and check what the earlier formats needed (Wayland and OpenGL through the sandbox, USD's plugin path, spawned workers, the portal theme and file chooser, the desktop's GLib). Add it to `scripts/package.sh` and the clean-VM test, and attach it to the release. Flathub submission is out of scope. Settled by the user on 2026-11-29: the freedesktop runtime, the app ID `io.github.sgstreet.rigidforge` (as the `.deb`), home folder access in the sandbox, and `org.flatpak.Builder` installed from Flathub for the user. -> 2
9. UI bug fixes (added 2026-11-29 at the user's request): the user lists the GUI problems to fix before the release; each fix gets a regression test where it can be tested headless and a GUI checklist entry. The list (user, 2026-11-29):
    1. The View menu has entries that do nothing: the show/hide items for panels that have been disabled. Remove them.
    2. A border line under the menu bar.
    3. The "Project" title and the tree's column headers in the same font and weight as the selected panel tab ("Properties").
    4. With the hexapod leg open and nothing selected, a click on empty viewport space selects a random part (in the tree and the viewport) and shows a normal arrow away from it; each click picks another. A click on empty space must select nothing.
    5. Show the face normal arrow only while making a joint.

## Risks
- **Bundle size and missing data files** (VTK, USD plugin metadata). Spike first.
- **Briefcase on Linux** produces a system package (deb) or Flatpak/AppImage-style bundle; confirm which format works with Wayland and OpenGL.
- **conda-forge fallback** if OCP or VTK wheels conflict with the bundle.

## Open before starting M4
Resolved by the user on 2026-11-28: Linux packages as a `.deb` and an AppImage (no Flatpak, reversed on 2026-11-29: task 8 adds one; Windows and macOS later); the clean machine is an Ubuntu 26.04 virtual machine in virt-manager; the sample project is the hexapod leg; the first release is 0.5.0, a GitHub release tagged `v0.5.0`.

## Testing
Smoke test of the built package on a clean machine; exports from the bundle compared against the source-installed app; licence-file check. The packaged app shows the RigidForge icon in the dock and window list, and the splash screen at start.
