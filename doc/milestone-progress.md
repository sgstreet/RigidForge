# Milestone progress

State file for the `/milestone-step` loop (`.claude/skills/milestone-step/SKILL.md`). The loop reads and updates this file on every run. Edit the `Answer:` line to unblock it.

- **Milestone:** M4 (release hardening and Briefcase packaging)
- **Branch:** `m4-release`
- **Status:** READY

## Pending question

(none)

## Answered questions

- 2026-11-29: **M4 close-out: release 0.5.0?** Every M4 task is done. The done definition, checked end to end: the `.deb`, the AppImage (and the Flatpak) install and run headless on the clean Ubuntu 26.04 VM, each opens the hexapod leg sample it ships and exports all four formats, byte for byte as the source tree (42 files; MuJoCo and USD checks pass; no Gazebo in the VM). Not yet done: the GitHub release, and the GUI checklists (M2, M3, M4 tasks 2, 4 to 9), which a headless run cannot cover. Things to know before releasing: CI and the release workflow have only been dry-run here (in an `ubuntu:24.04` container, and the `.deb` route in Briefcase's Docker image), never on GitHub; the sample ships the ROBOTIS XL330 CAD, which you agreed to ship; and the AppImage still adds no menu entry (sgstreet/RigidForge#6).

  The release goes like this, each step only on your go-ahead:
    1. Merge `m4-release` into `main` (fast-forward) and tag `m4` (annotated, as m1 to m3).
    2. Tag `v0.5.0` on that commit and push `main` and both tags to GitHub. CI runs on `main`; the tag starts the release workflow, which reruns the checks, builds the three packages on GitHub and creates a **draft** release with them and the changelog notes.
    3. You check the draft (or I fall back to uploading the VM-tested packages from `dist/` with `gh release` if a build fails there) and publish it.

  Recommended answer: "yes: merge, tag m4 and v0.5.0, push; I publish the draft". If you want to run the GUI checklists first, answer "wait".

  Answer (user, in chat): proceed with the release. Applied: `m4-release` fast-forwarded into `main`, tagged `m4` and `v0.5.0` (annotated), `main` and the tags pushed; the release workflow drafts the release for the user to publish.
- 2026-11-29: M4 task 9 (UI bug fixes) is the only task that can start (task 6, the release, waits for it), and it needs your list. Which GUI problems should it fix? For each, say where it shows up (panel, dialog, menu, viewport; which package: source tree, `.deb`, AppImage or Flatpak), what happens, and what you expect instead. If there is nothing to fix, say "none" and the loop will mark task 9 done and start task 6.
  Recommended: work through the open GUI checklists in this file (M2, M3, and M4 tasks 2, 4, 5, 7 and 8) and list what fails.

  Answer (user, in chat): 1. unused View menu entries (hide/show of panels that are disabled); 2. a border line under the menu bar; 3. the "Project" title and the tree headers in the same font and weight as the selected panel tab ("Properties"); 4. after opening the hexapod leg with nothing selected, a click on empty viewport space selects a random part and shows a disconnected normal arrow, a different one on each click; 5. show the normal arrow only while making a joint (push back if that causes problems). Recorded as task 9's list in `doc/milestones.md`.
- 2026-11-29: M4 task 8 (Flatpak) has three open items. Briefcase 0.4.7 needs the runtime named explicitly (`flatpak_runtime`, `flatpak_runtime_version`, `flatpak_sdk`), so the task cannot start on a default.
    1. **Runtime:** `org.freedesktop.Platform` (and its Sdk), or `org.kde.Platform`? The PySide6 wheel bundles its own Qt (as in the `.deb` and AppImage), so KDE's Qt would go unused, and the freedesktop runtime is smaller. Recommended: freedesktop, at its current stable branch, checked on Flathub when the task starts.
    2. **App ID:** `io.github.sgstreet.rigidforge`, the same as the `.deb`'s desktop entry? Recommended: yes.
    3. **Sandbox file access:** the home folder (`--filesystem=home`), or only what the portal file chooser grants? A project is a directory (`project.json`, `assets/`, the lock, the recovery file, `cache/`), opened again from Open Recent or the command line, and an export writes a folder of files. The portal's document store grants single files or folders per pick, so reopening recent projects and writing beside them would fail or need a pick every time. Recommended: home folder access (plus the Wayland, X11 fallback, GPU (`--device=dri`) and IPC permissions the GUI needs); the files stay under the user's own control, as with the `.deb`.

  Also: `flatpak` 1.16.6 is installed with the Flathub remote, but `flatpak-builder` is not. Briefcase uses it, so the task will install `org.flatpak.Builder` from Flathub as a user install (`flatpak install --user flathub org.flatpak.Builder`), unless you prefer the distribution package (`sudo apt install flatpak-builder`).

  Recommended answer: "1. freedesktop 2. yes 3. home folder; Builder from Flathub".

  Answer (user, in chat): 1. freedesktop 2. keep 3. home folder access 4. install for the user.
- 2026-11-28: M4 task 4 (clean-machine test) needs SSH into the VM `ubuntu26.04`. It is running at 10.0.0.35 (bridge `br0`, virtio GPU with 3D acceleration and SPICE GL), but port 22 refuses connections and the QEMU guest agent is not running, so nothing can be copied or run in it. `scripts/vm-test.sh user@host` is ready (uncommitted). It copies both packages and a test project, installs the `.deb` with apt, runs a headless export from the `.deb` and from the AppImage, checks FUSE 2, and compares the exports byte for byte with the source tree (the AppImage already matches here). In the VM, please:
    1. `sudo apt install openssh-server`
    2. Add this machine's key (`~/.ssh/id_rsa.pub`) to `~/.ssh/authorized_keys` in the VM, for example by running `ssh-copy-id <user>@10.0.0.35` from this machine.
    3. For `apt install` of the `.deb`, either allow passwordless sudo for apt (the script then runs unattended), or run step 2 of the script yourself (`sudo apt install ~/rf-test/rigidforge_*.deb`).

  Which VM user should the script log in as, and which sudo option do you want?
  Recommended: your own user; passwordless sudo for apt only, removed after the test (`echo "$USER ALL=(root) NOPASSWD: /usr/bin/apt-get" | sudo tee /etc/sudoers.d/rf-test`).

  Answer (user, in chat): SSH works as `ssh stephen@stephen-Standard-PC-Q35-ICH9-2009` with a key; sudo then made passwordless; FUSE installed.
- 2026-11-28: M4 open items (package formats, clean machine, sample project, version)? Answer (user, in chat): 1. deb and AppImage; 2. virt-manager; 3. hexapod leg; 4. 0.5.0 as a GitHub release, tagged (`v0.5.0`, as recommended). Applied to the M4 done definition and tasks 1, 4 and 6, and the design doc's packaging row.
- 2026-11-28: M3 close-out done; merge `m3-formats` into `main` and tag `m3`? Answer (user, in chat): merge and tag. Fast-forwarded `main` to `m3-formats` and tagged `m3` (annotated, as `m1` and `m2`). M4 needs its branch (`m4-release`) and its brief.
- 2026-11-28: correction from the user: the Isaac Sim target is 6.2, not 6.3 ("I made a mistake with 6.3"); rewrite task 1 to use 6.2. Applied: task 1 now pins 6.2 and checks the 6.2.0 general release against the installed 6.2.0-rc.14; milestones, design doc, CLAUDE.md and the USD exporter's docstring updated. Earlier entries that name 6.3 are kept as history.
- 2026-11-28: commit the uncommitted USD follow-up and the task 7 move first, then task 8? Answer (user, in chat): two commits, then task 8.
- 2026-11-28: task 3 (USD exporter) waits for task 1, which waits for Isaac Sim 6.3; build it now? Answer (user, in chat): build against 6.2 (the installed 6.2.0-rc.14 and spike 1's layout); task 1 stays open to recheck and pin when 6.3 is released.
- 2026-11-28: commit the uncommitted task 4 follow-up (collision status line and clearing) first, then task 5? Answer (user, in chat): commit, then task 5.
- 2026-11-28: M3 task 4 (collision workflow): per-part collision shape (Mesh, Convex hull, Convex pieces with a coacd threshold, default 0.05; shared editor on the link form), new parts Convex hull and existing projects migrated to Mesh, hulls and pieces computed in workers when exporting or on Compute and cached with computed / not computed / out of date states, one STL and one collision element per hull or piece in URDF, SDF and MJCF, and View > Show Collision Shapes? Answer (user, in chat): agree to all five.
- 2026-11-28: M3 open items (Isaac Sim target, xacro import semantics, CAD re-import rules)? Answer (user, in chat): 1. target Isaac Sim 6.3; 2. confirm the xacro proposal; 3. confirm the re-import proposal. Note: 6.3 was not public on 2026-11-28 (newest public release 6.2.0, 2026-10-13; a `release/6.3` branch exists), so task 1 pins 6.3 only once it is released. Isaac Sim is installed (user, 2026-11-28) at `/home/stephen/Workspace/isaacsim`, version `6.2.0-rc.14+release.52805` (a 6.2.0 release candidate, not the 6.3 target); `isaac` tests run with `ISAAC_PATH=/home/stephen/Workspace/isaacsim`. Spike 1 can try the layer conventions in this 6.2 build now and recheck them in 6.3 once it is released and installed.
- 2026-11-28: M2 close-out done; merge `m2-gui` into `main` and tag `m2`? Answer (user, in chat): merge and tag. Fast-forwarded `main` to `m2-gui` and tagged `m2` (annotated, as `m1`). M3 needs its branch (`m3-formats`) and its open items settled first.
- 2026-11-27: task 28 (GNOME-like look): how far should it go (a stylesheet and palette over Fusion, an Adwaita Qt theme package, or minimal)? Answer (user, in chat): stylesheet over Fusion.
- 2026-11-26: task 22 (duplicate links and joints): tree design for repeated assemblies, where the copy attaches, and mirroring? Answer (user, in chat): plain independent copies for now, with an enhancement issue for one definition placed several times (sgstreet/RigidForge#3); the copy keeps the joint to the same parent, then is re-pointed with a new Parent origin choice on the joint; no mirroring now, with an enhancement issue for it (sgstreet/RigidForge#4).
- 2026-11-26: task 20 (material library): should parts follow a material when its density changes in the library, and what does a new library start with? Answer (user, in chat): linked (parts follow; typing a density unlinks), and common presets (PLA, PETG, ABS, PA12, aluminium, steel, stainless, brass, CFRP), added to existing projects too.
- 2026-11-26: uncommitted task 15 follow-up (project tree empty-state message reverted at the user's request): commit first? Answer (user, in chat): commit, then task 16. Task 16 choices (user, in chat): selection shown as an outline plus tint (the part's own colour lightened toward cyan, with a cyan silhouette); black parts made readable with feature edges and a camera headlight.
- 2026-11-25: uncommitted task 14 follow-ups (shared copy meshes, per-link COLLADA default, mesh detail, export folder and file names, polish split into tasks 15 to 24): commit first? Answer (user, in chat): commit, then task 15.
- 2026-11-24: user asked for link "joint origins" (named frames on a link, shown as spheres, a joint built by selecting two of them), modelled on Fusion 360. Proposal given (model, placement, editing, display, Ctrl+J with joint origins or faces). User: linked (a joint references its joint origins and follows edits to them); add as task 10 and renumber.
- 2026-11-24: Task 9 (mating design and position fields): do you agree with the whole proposal in design doc section 8 ("Proposal (2026-11-24, task 9)")? Points 5a (joint types and axes) and 5b (the axis choice in the dialog and properties) were agreed in chat on 2026-11-24. Still to confirm:
    1. A joint stores both anchors: `origin` (joint frame in the parent link) and a new `child_anchor` (joint frame in the child link). The child's position is derived; its geometry is never rewritten. Exporters re-express the child for URDF/MJCF. Schema version 3.
    2. Links get a `placement` used while they have no parent joint (the "link position" fields).
    3. Ctrl+J: pick a parent face, then a child face; face to face for two flat faces, coaxial otherwise; live preview with flip, rotate, offset and the axis choice; one undo step.
    4. Deleting a joint returns the child to its own placement automatically.
    5. Position fields: root links editable; jointed links show the joint; parts editable only when they come from a single-part file. Should parts of a multi-part STEP assembly be read-only (recommended) or editable?
    Recommended: agree to all, with read-only assembly parts.
    Answer: agree to all, with read-only assembly parts (user, in chat, 2026-11-24).
- 2026-11-24: what happens to a part unticked in the tree: still counted for mass, excluded from meshes? Answer: the tick is view-only (workspace.json) and affects neither mass nor export; tying export to it would make a temporary hide break exports. User: add visual and collision mesh flags per part and show them in the properties. Done as schema version 2.
- 2026-11-23: user: "remove support for link mixing files". Asked whether that meant the GUI or the core model (the M1 leg build mixes files per link). Answer: option 1, restrict it in the GUI. Make Link and Move to Link refuse mixed files; the tree has no file rows under links; the core model still allows mixed links.
- 2026-11-23: why does the Properties panel differ for a STEP file made into a link versus its unassigned parts, and is losing the hierarchy in a link intended? Answer: the link form edits the link (a model item); a file node only selects its parts, hence the shared part-mass editor. The flat list under a link was a task 4 simplification, not a requirement (parts keep their assembly paths). User agreed to both changes: group a link's parts by file and sub-assembly, and add a shared part-mass editor to the link form.
- 2026-11-23: Four untracked STEP files appeared in `tests/data/hexapod-leg/` on 2026-11-20 (5.4 MB in total), and no task explains them, so the loop has not touched them and has not started task 8. Read-only inspection: each is a complete link assembly in millimetres, with fasteners.
    - `coxa-link.step` and `femur-link.step`: two frame halves, the XL330 servo (16 leaves), drive horn, idle horn, idle cap and M2 screws (39 leaves each).
    - `tibia-link.step`: two tibia frame halves, the shaft, a new `foot` part, horns, cap, M2 screws, button-head bolts and hex nuts (25 leaves).
    - `test-leg-link.step`: two `test-fixture-frame` halves, a coxa servo, brass M2 inserts and screws (34 leaves).
    
    What are they for, and may the loop commit them as test fixtures (one separate "test data" commit on `m2-gui`) and then continue with task 8?
    Recommended: yes, commit them as fixtures, and note in `doc/milestones.md` (hexapod leg fixture section) that they are pre-assembled links for the mating design (task 9) and for GUI testing; the loop will not change the M1 leg build that uses the individual part files.
    Answer: yes, commit them (user, in chat, 2026-11-23).
- 2026-11-18: after trying the two-pick mate (and "delete joint returns the child"), the user asked to undo the joint mate selection and restore the previous behaviour: "we need to develop a better method and model". Reverted 4791f57, 41d912f and ba8ee5a in one commit; the code is back to 11ffa23 (one-pick Ctrl+J, visibility and Unhide kept). Mating is now an open design item (design doc section 8, CLAUDE.md open items, milestones task 7) to be designed with the user before any rebuild.
- 2026-11-17: the user could not pick a servo horn link hidden by the servo link; asked for a link visibility toggle and whether a link can be dragged elsewhere in the viewport. Done: visibility (tree checkboxes, Hide H, Isolate Shift+H, Show All Alt+H, saved in workspace.json; hidden parts are unpickable). Dragging: not done; a view-only offset would make picks disagree with the model, and moving geometry is a model edit (exact link frames come in task 8). User decided (2026-11-17): no dragging; hiding is enough.
- 2026-11-17: is it intended that an empty link stays in the tree? Answer: yes (frame-only links, links about to be refilled; auto-deleting would drop joints), but empty links should be visible. User agreed to: a `link_without_mass` validation warning (stronger message for a moving link) and "(empty)" in grey in the tree.
- 2026-11-17: when is a multi-part STEP file treated as one entity? Answer (user, in chat): yes to the proposal. (1) Task 4 follow-up: group unassigned parts in the tree by source file and STEP assembly hierarchy, and make selecting a file or sub-assembly node select all its parts. (2) Task 6 gains "Make link from selection" and moving parts between links (undoable); a link is the single rigid body. (3) No "import as one link" option. Recorded in `doc/milestones.md` tasks 4 and 6.
- 2026-11-17: M1 close-out done; start M2 (GUI)? Answer (user, in chat): yes, start M2. `main` already holds M1 (c3a70ce), tag `m1` exists, branch `m2-gui` created by the user.
- 2026-11-17: leg assumptions. Answer (user, in chat): the 18 g excludes the idle horn, idle cap and idle horn screw; the shaft is a hollow carbon-fibre tube, 1.15 g per 44.5 mm; tensor about the CoM (believed); positive joint angle = servo +z (yes). Applied: idle horn and cap are massed parts with placeholder densities; shaft is a tube override (1.137 g for 44 mm, inner radius 3.0 mm inferred).
- 2026-11-17: Task 19 (leg assembly script) has unresolved "Open before task 19" items in `doc/milestones.md`. I need these to build and export the leg; I will not guess them:
1. Servo-to-frame attachment: by mating faces (horn face flush with frame flange, as verified) or by bolt holes? Recommended: faces, with the bolt pattern only as a placement check.
2. Joint limits (rad) for coxa yaw, femur pitch, tibia pitch, and the joint angles the CAD files are posed at (so the zero pose is defined). Also effort and velocity limits (XL330 datasheet values OK?).
3. Measured masses for the coxa, femur and tibia links (g), or may I use PETG 25% infill placeholder density and flag them as unmeasured?
4. XL330 mass, CoM and inertia source (datasheet mass ~18 g; the datasheet has no tensor). Recommended: use mass 18 g with CoM at the geometry-derived centre and the uniform-density tensor from the servo STEP, marked as an estimate.
Answer:
    Answer (user, in chat, 2026-11-17): 1. Mate the faces; use the bolt pattern as reference. 2. Limits: coxa +-90 deg, femur +-90 deg, tibia -90..+150 deg; home pose is 0 deg for all joints; datasheet effort and velocity are fine. 3. Use PETG 25% infill placeholder density for now; user will measure link masses later. 4. User supplied `XL330,XC330 Moment of Inertia.pdf` (ROBOTIS, reference only): the servo is the XL330-M288: 18.0 g, CoM (-0.29100243, -9.2403727, -13.121748) mm, tensor (g*mm^2) Ixx 2555.5250, Iyy 1271.1372, Izz 2271.2629, Ixy -20.247808, Ixz -11.076849, Iyz -229.79973, in the PDF's servo frame (X right, Y up the horn side view, Z toward the horn; origin on the horn axis).
- 2026-11-16: Task 1 (scaffold): `cadquery-ocp` 8.0.1.1.0, the package CLAUDE.md and design doc section 5 name, hard-pins `vtk==9.6.2`. Two problems follow. M1's done definition says CI runs with no PySide6 or VTK installed, which is impossible with this package. And M2 plans VTK 9.7.2 for the viewport, which this pin blocks.
    PyPI also has `cadquery-ocp-novtk` 8.0.1.1.0 (same Apache-2.0 licence and `OCP` module, depends only on `cadquery-ocp-proxy`). Checked 2026-11-16 on Python 3.13: it reads `tests/data/hexapod-leg/coxa-frame.step` through `STEPCAFControl_Reader` with `xstep.cascade.unit = M` set after `Init_s()`, installs no VTK, and imports cleanly next to `vtk==9.7.2` in the same environment. RigidForge does not use OCP's VTK bridge (`OCP.IVtk`), because the viewport tessellates per face itself.
    Should the project depend on `cadquery-ocp-novtk` instead of `cadquery-ocp`? If yes, the loop updates design doc section 5, CLAUDE.md and the licence note, then finishes and commits the scaffold. The scaffold is written but uncommitted (pyproject.toml, .python-version, .gitignore, `src/rigidforge/` with core, importers, physics, exporters).
    Recommended: yes, use `cadquery-ocp-novtk`, and add `vtk` 9.7.2 plus PySide6 and pyvista only in the M2 GUI dependency group.
    Answer: yes, switch to `cadquery-ocp-novtk` (user, in chat, 2026-11-16)
- 2026-11-16: Uncommitted changes are on `m1-core` (the re-exported tibia frame was committed separately): `CLAUDE.md`, `doc/milestones.md`, `doc/rigid-forge-software-stack.md`, `doc/milestone-progress.md` and `.claude/skills/milestone-step/`. The loop will not start task 1 on top of uncommitted work it did not make. May it commit these as one "planning docs and fixtures" commit on `m1-core` and then start task 1?
    Recommended: yes.
    Answer: yes

## M4 status

Spikes (findings go in the design doc):

| Item | Status |
|---|---|
| Spike: Briefcase bundle with PySide6, VTK, OCP and usd-core (task 1) | DONE (design doc section 6, item 17) |

Tasks (numbers and dependencies as in `doc/milestones.md`):

| # | Task | Status |
|---|---|---|
| 1 | Packaging spike | DONE (commit "M4 task 1: packaging spike") |
| 2 | Briefcase config, build and run scripts | DONE (needs GUI check) (commit 8caac21) |
| 3 | Fix bundling gaps, licence notices | DONE (commit f62160f) |
| 4 | Clean-machine test | DONE (needs GUI check) (commit 9ee937c) |
| 5 | Migration tests, crash recovery, performance | DONE (needs GUI check) (commit e96f415) |
| 6 | Sample project, user docs, release notes, version tag | DONE (needs GUI check; the release itself awaits the go-ahead) (commit 94401ba) |
| 7 | Icons and splash screen | DONE (needs GUI check) (commit bc71d4d) |
| 8 | Flatpak | DONE (needs GUI check) (commit 5c5253b) |
| 9 | UI bug fixes | DONE (needs GUI check) (commit 053bce5) |

## M3 status

Spikes (findings go in the design doc):

| Item | Status |
|---|---|
| Spike 1: USD/Isaac conventions (hand-written 2-link USD with `UsdPhysics`) | DONE in 6.2.0-rc.14 (design doc section 6, item 14; commit "M3 spike 1: USD layout for Isaac Sim") |
| Spike 2: re-import matching (modified STEP, name/path matching) | DONE (design doc section 6, item 15; commit "M3 spike 2: re-import matching") |
| Spike 3: xacro resolution (`$(find pkg)` on a real xacro) | DONE (design doc section 6, item 16; commit "M3 spike 3: xacro resolution"; findings carried into sgstreet/RigidForge#5) |

Tasks (numbers and dependencies as in `doc/milestones.md`):

| # | Task | Status |
|---|---|---|
| 1 | Pin Isaac Sim 6.2 and its USD layer conventions | DONE (commit "M3 task 1: pin Isaac Sim 6.2.0") |
| 2 | SDF exporter | DONE (needs GUI check; commit "M3 task 2: SDF exporter") |
| 3 | USD exporter (geometry and physics layers) | DONE (needs GUI check; against Isaac Sim 6.2, the target; commit "M3 task 3: USD exporter") |
| 4 | Collision workflow (coacd, hull cache, stale flags) | DONE (needs GUI check; commit "M3 task 4: collision shapes") |
| 5 | CAD re-import | DONE (needs GUI check; commit "M3 task 5: CAD re-import") |
| 6 | Stale-source detection and re-import offer | DONE (needs GUI check; commit "M3 task 6: changed sources on open") |
| 7 | URDF/xacro import | REMOVED from M3 (user, 2026-11-28): enhancement issue sgstreet/RigidForge#5 |
| 8 | Loop-closure constraints | DONE (needs GUI check; commit "M3 task 8: loop-closure constraints") |

## M2 status

"Open before starting M2": code style/tooling (ruff + pyright) is confirmed (CLAUDE.md "Code style: Decided"); Isaac Sim, xacro and re-import are deferred to M3+. Nothing blocks M2.

Spikes (findings go in design doc section 6):

| Item | Status |
|---|---|
| Spike 1: pyvistaqt + PySide6 on Wayland, usd-core import | DONE (2026-11-17) |
| Spike 2: face picking fidelity | DONE (2026-11-17) |
| Spike 3: threading/responsiveness | DONE (2026-11-17) |

Tasks (numbers and dependencies as in `doc/milestones.md`):

| # | Task | Status |
|---|---|---|
| 1 | UI scaffold | DONE (needs GUI check) (commit "M2 task 1: UI scaffold") |
| 2 | Background worker | DONE (needs GUI check) (commit "M2 task 2: background worker") |
| 3 | Viewport | DONE (needs GUI check) (commit "M2 task 3: viewport") |
| 4 | Project tree + selection model | DONE (needs GUI check) (commit "M2 task 4: project tree and selection model") |
| 5 | Face picking | DONE (needs GUI check) (commit "M2 task 5: face picking") |
| 6 | Command layer + QUndoStack | DONE (needs GUI check) (commit "M2 task 6: command layer and undo") |
| 7 | Joint creation by snapping | DONE (needs GUI check) (commit "M2 task 7: joint creation by snapping") |
| 8 | Property panel | DONE (needs GUI check) (commit "M2 task 8: property panel") |
| 9 | Mating design, plus link and part position fields | DONE (needs GUI check) (commit "M2 task 9: mating and placement") |
| 10 | Joint origins (linked to joints; schema v4) | DONE (needs GUI check; commit "M2 task 10: joint origins") |
| 11 | Live physics/validation panel | DONE (needs GUI check; commit "M2 task 11: live physics and validation panels") |
| 12 | Joint slider preview | DONE (needs GUI check; commit "M2 task 12: joint slider preview") |
| 13 | Save/open/recover | DONE (needs GUI check; commit "M2 task 13: save, open and recover") |
| 14 | Export dialog (with STL and COLLADA meshes) | DONE (needs GUI check; commit "M2 task 14: export dialog and mesh files") |
| 15 | Error dialogs and empty states | DONE (needs GUI check; commit "M2 task 15: import error dialogs and empty states") |
| 16 | Viewport colours (selection highlight, black parts) | DONE (needs GUI check; commit "M2 task 16: viewport colours") |
| 17 | Unified orient UI | DONE (needs GUI check; commit "M2 task 17: unified orient UI") |
| 18 | Viewport axes upper right, +x to the upper right | DONE (needs GUI check; commit "M2 task 18: viewport axes upper right") |
| 19 | View cube | DONE (needs GUI check; commit "M2 task 19: view cube") |
| 20 | Project material density library | DONE (needs GUI check; commit "M2 task 20: material library") |
| 21 | View and use a part's material | DONE (needs GUI check; commit "M2 task 21: CAD materials") |
| 22 | Duplicate links and joints with rename | DONE (needs GUI check; commit "M2 task 22: duplicate links and joints") |
| 23 | Context menus and shortcuts for every action | DONE (needs GUI check; commit "M2 task 23: context menus, shortcuts, Open Recent") |
| 24 | Ctrl+C stops the GUI | DONE (needs GUI check; commit "M2 task 24: Ctrl+C stops the GUI") |
| 25 | Faster project and STEP loading | DONE (needs GUI check; commit "M2 task 25: geometry cache and faster loading") |
| 26 | Link groups in the project tree | DONE (needs GUI check; commit "M2 task 26: link groups") |
| 27 | Headless app layer (`rigidforge.app`) | DONE (needs GUI check; commit "M2 task 27: headless app layer") |
| 28 | GNOME-like look (moved last) | DONE (needs GUI check; commit "M2 task 28: GNOME-like look") |

## M1 status (done, tag `m1`)

Spikes (findings in design doc section 6, "Spike findings"):

| Item | Status |
|---|---|
| Spike: STEP units and XCAF assembly | DONE (2026-11-15) |
| Spike: inertia accuracy | DONE (2026-11-15) |
| Spike: URDF vs MJCF semantics | DONE (2026-11-15) |
| Spike: mirror correctness | DONE (2026-11-15) |
| Spike: leg pair placement and horn seating | DONE (2026-11-16) |
| Spike: real 3MF file (part of task 8) | DONE (2026-11-16) |

Tasks (numbers and dependencies as in `doc/milestones.md`):

| # | Task | Status |
|---|---|---|
| 1 | Scaffold (pyproject, uv lock, .gitignore, markers, ruff + pyright) | DONE (commit "M1 task 1: scaffold") |
| 2 | Model (pydantic, UUIDs, extensions) | DONE (commit "M1 task 2: core model") |
| 3 | Validation | DONE (commit "M1 task 3: validation") |
| 4 | Analytic inertia + checks | DONE (commit "M1 task 4: analytic inertia and checks") |
| 5 | Synthetic fixture generator | DONE (commit "M1 task 5: synthetic STEP fixtures") |
| 6 | STEP importer | DONE (commit "M1 task 6: STEP importer") |
| 7 | B-Rep mass properties | DONE (commit "M1 task 7: B-Rep mass properties") |
| 8 | Mesh importer (STL, OBJ, DAE, 3MF) | DONE (commit "M1 task 8: mesh importer") |
| 9 | Persistence | DONE (commit "M1 task 9: persistence") |
| 10 | URDF exporter | DONE (commit "M1 task 10: URDF exporter") |
| 11 | MJCF exporter | DONE (commit "M1 task 11: MJCF exporter") |
| 12 | CLI | DONE (commit "M1 task 12: CLI") |
| 13 | Round-trip, determinism and layering tests | DONE (commit "M1 task 13: round-trip, determinism and layering tests") |
| 14 | Design doc update from spikes | DONE (commit "M1 task 14: design doc update from spikes") |
| 15 | Instancing and mirror import | DONE (commit "M1 task 15: instancing and mirror import") |
| 16 | Servo assembly | DONE (commit "M1 task 16: servo assembly") |
| 17 | Measured-mass calibration | DONE (commit "M1 task 17: measured-mass calibration") |
| 18 | Servo inertia override | DONE (commit "M1 task 18: servo inertia override") |
| 19 | Leg assembly script | DONE (commit "M1 task 19: leg assembly") |

## GUI checks for the user

Run these on your Wayland desktop and note any failure here (or tell a session).

### M4 task 6: sample project and release

- [ ] Help > Open Sample Project: the hexapod leg opens from `~/RigidForge/hexapod-leg.rforge` with geometry; the title shows that path.
- [ ] Choose it again: it asks Open Copy / New Copy / Cancel; Open Copy keeps your changes, New Copy opens `hexapod-leg-2.rforge`.
- [ ] Help > About shows version 0.5.0.
- [ ] Read `README.md` on GitHub (light and dark mode) once pushed: the logo shows, and the CI badge turns green after the first run.

### M4 task 9: UI bug fixes (from the source tree, `uv run rforge-gui`)

- [ ] View menu: no panel show/hide entries; Reset Layout still restores the panels.
- [ ] A thin line runs under the menu bar, in light and dark mode and in both looks (Edit > Settings > Appearance).
- [ ] "Project", the selected tab ("Properties") and the tree's headings ("Links (4)", "Joints (3)") look the same in font, size and weight; still so after changing the interface font in Settings.
- [ ] Open the hexapod leg with nothing selected and click empty space around the model several times: nothing is selected and no arrow appears. Clicking a part still selects it and highlights the face.
- [ ] Ctrl+J, pick a link origin (O shows them) as a side and finish the joint: a joint origin "<link>_origin" appears under that link in the tree; with O off and J on its sphere still shows; Undo removes the joint and that joint origin together; joining from the same link origin again reuses it.
- [ ] Clicking a face to select a part shows no normal arrow (flat face) and no axis line (round face). Ctrl+J, then pick faces: the arrows and axis lines show; Esc removes them. Add Joint Origin on a face shows them too.

### M4 task 8: the Flatpak (installed for your user here and in the VM)

- [ ] Start RigidForge from the Activities overview (the Flatpak's entry; the `.deb`'s is named the same, so check `flatpak ps` shows it running): the window, icon and orange accent are right.
- [ ] Open the sample or test project from your home folder, then File > Open Recent reopens it; File > Export writes all four formats beside it.
- [ ] Import a STEP file through the file chooser from another folder in home: it loads, with geometry.
- [ ] Remove it when done: `flatpak uninstall --user io.github.sgstreet.rigidforge`.

### M4 task 7: icons, splash screen and About

- [ ] Installed `.deb` (in the VM or here): the dock, the Activities overview and the window list show the RigidForge icon, not a generic one.
- [ ] Start it: the splash (logo on dark steel in dark mode, on off-white in light mode) shows "Building the window…" and, with a project, "Opening <name>…", and closes as the window appears; start-up is not slower than before.
- [ ] Start it on a project another RigidForge holds open (or with an untitled project left for recovery): the question is not hidden behind the splash.
- [ ] Edit > Settings > Appearance > untick "Show the splash screen at start": the next start shows no splash.
- [ ] Splash screen time (default 5 s): the splash stays up that long, then the window appears; a click on the splash shows the window at once; 0 s shows the window as soon as it is built.
- [ ] Help > About RigidForge: the logo suits the theme, the version reads 0.1.0, the link opens the GitHub page, and Third-Party Licences shows the notices.
- [ ] From the source tree (`uv run rforge-gui`) and the AppImage: the window works as before (they show the generic dock icon until the AppImage is integrated into the desktop).

### M4 task 5: untitled recovery and a large assembly

- [ ] Start RigidForge without a project, import a STEP file and make a link, then end it from the terminal (Ctrl+C or `kill <pid>`): it says the untitled project's edits were kept for recovery.
- [ ] Start it again without a project: it offers "Recover Unsaved Project"; Recover shows the parts and link, with geometry, as unsaved changes; Save As then makes a project with the file in `assets/`.
- [ ] Start once more: nothing is offered (the recovered project's file was removed when saved). Repeat with Discard: the offer does not come back.
- [ ] A large assembly (for example `uv run python scripts/benchmark.py` sizes, or your largest STEP file): editing a part's name or density, selecting, hiding and undoing respond without long pauses.

### Interface font setting (2026-11-28, user request)

- [ ] Edit > Settings > Appearance: Interface font shows "Desktop font (Ubuntu Sans 11 pt)"; the family and size fields are greyed out.
- [ ] Choose Custom: the fields start at Sans Serif 9 pt; OK changes menus, panels, the tree and the property fields at once, with no clipped text (position and orientation fields, sliders, tabs).
- [ ] Reopen the app: the custom font stays. Switch back to Desktop font: Ubuntu Sans 11 returns.
- [ ] Same in the AppImage (after the GLib fix, it shows the orange accent).

### M4 task 4: in the clean VM (`ubuntu26.04`)

`scripts/vm-test.sh` installed the `.deb` there and left the AppImage in `~/rf-test/`; the scripted exports and a GUI start over SSH passed. In the VM's desktop:

- [ ] RigidForge is in the app menu (from the `.deb`) and starts; the window is sharp and the viewport renders (virtio 3D).
- [ ] Open `~/rf-test/project.rforge`: the gripper shows, orbit, pan, zoom and picking work.
- [ ] File > Export all four formats into a new folder; the export dialog's checks pass (SDF check skipped: no Gazebo in the VM).
- [ ] Close the window, then run `~/rf-test/RigidForge-0.1.0-x86_64.AppImage ~/rf-test/project.rforge`: same results.

### M4 task 2: the packages (`scripts/package.sh deb`, `scripts/package.sh appimage`)

Smoke-tested headless and by starting the GUI on a project; not clicked through.

- [ ] Install the `.deb` (`sudo apt install ./dist/rigidforge_0.1.0-1~ubuntu-resolute_amd64.deb`), start RigidForge from the app menu, open the hexapod leg project: it shows the model and the action log says geometry loaded.
- [ ] Export all four formats from the packaged app (File > Export); the checks in the export dialog pass.
- [ ] Run `dist/RigidForge-0.1.0-x86_64.AppImage` on the same project: same results, including the USD export.
- [ ] Close the AppImage with its window: no RigidForge process stays behind (`pgrep -af RigidForge`).

### M2 task 1: UI scaffold (`uv run rforge-gui`)

- [ ] `uv run rforge-gui` opens a window titled "RigidForge" with a "Viewport" placeholder in the centre, "Project" on the left, "Properties" and "Physics" tabbed on the right, and "Validation" and "Log" tabbed at the bottom.
- [ ] Docks can be dragged to other edges, floated, tabbed together and closed; View menu toggles bring them back; View > Reset Layout restores the default.
- [ ] File > Quit and Ctrl+Q close the window.
- [ ] `mkdir /tmp/t.rforge && uv run rforge-gui /tmp/t.rforge`: title is "t.rforge - RigidForge". Rearrange docks and resize the window, quit, relaunch with the same path: layout and size come back (position is up to the compositor on Wayland). `/tmp/t.rforge/workspace.json` exists.
- [ ] Write `{broken` into that `workspace.json` and relaunch: the window opens with the default layout and the Log dock says it used defaults.
- [ ] HiDPI: fonts and dock title bars look sharp and correctly sized at your display scale.
- [ ] (after restyle) Panels are visually separated, the viewport area is a dark gradient, and switching GNOME between light and dark style recolours the panels while the app is running. No `qt.qpa.wayland.textinput` lines appear in the terminal.

### M2 task 2: background worker (File > Import STEP)

- [ ] File > Import STEP (or Ctrl+I) opens a file dialog filtered to STEP files; pick `tests/data/hexapod-leg/xl330-Body.step`. The status bar shows a progress bar and Cancel while it loads, then the Log says "Loaded xl330-Body.step: 7 parts, 16 instances, ... triangles". Nothing appears in the viewport yet (task 3).
- [ ] While importing a large STEP file (any big assembly you have), the window stays responsive: you can move docks and open menus.
- [ ] Press Cancel during a large import: the Log says "cancelled" within about a second, and the progress bar disappears.
- [ ] Import a file that is not STEP (rename any text file to `.step`): the Log reports the failure and the app keeps working.
- [ ] Quit during an import: the app closes at once, with no leftover `python` processes (`pgrep -af multiprocessing` prints nothing).

### M2 task 3: viewport

- [ ] On start the viewport shows the gradient, the axes marker in the lower left, and the hint "Import a STEP file to start".
- [ ] Import `tests/data/hexapod-leg/xl330-Body.step`: the servo appears (black housing, green PCB, white connector), fitted in an isometric view with z up; the hint disappears.
- [ ] Left-drag rotates, middle-drag (or Shift+left) pans, the wheel zooms; motion is smooth.
- [ ] Curved faces look smooth, edges between faces look crisp, and no faces are missing or inside-out (holes and bosses look right).
- [ ] View > Reset Camera (Home key) fits the view again after rotating away.
- [ ] Import `coxa-frame.step` as well: it is added without the view jumping.
- [ ] With a project directory (`uv run rforge-gui /tmp/t.rforge`): rotate the view, quit, relaunch: the camera comes back.
- [ ] Resizing the window and dragging docks does not distort or blank the 3D view; HiDPI looks sharp.
- [ ] No `vtkOpenGLRenderWindow ... Failed to get red color buffer size` lines in the terminal at start-up (reported by the user 2026-11-17, now hidden).
- [ ] Known: black parts are low-contrast on the dark gradient (the file's real colour). Say if you want edges, a lighter background or a headlight (task 16 otherwise).

### M2 task 4: project tree and selection

- [ ] The Project dock shows "Links (0)", "Joints (0)" and "Unassigned parts (0)" before any import; group rows cannot be selected.
- [ ] Import `xl330-Body.step`: "Unassigned parts (16)" lists the 16 parts (hover shows the assembly path and asset name).
- [ ] Click a part in the 3D view (without dragging): it turns orange, its row is selected in the tree, and the status bar says "Selected <name>".
- [ ] Ctrl+click another part: both are selected in the view and the tree. Ctrl+click one again: it is deselected.
- [ ] Click empty background: the selection clears. A rotate-drag that starts on a part does not change the selection.
- [ ] Select rows in the tree (click, Shift+click, Ctrl+click): the same parts turn orange in the view.
- [ ] Collapse "Unassigned parts", import another file: the group stays collapsed, the count updates, and the selection is kept.
- [ ] (grouping) Under "Unassigned parts" each imported file is a node with a part count; the XL330 shows its case parts, screws and LED cap, plus two connector sub-assemblies `XL330_B3B_EH:1 (4)` and `:2 (4)` (collapsed).
- [ ] Click the `xl330-Body.step (16)` node: all 16 parts turn orange and their rows are selected. Click a connector node: only its shell and 3 pins.
- [ ] Click a pin in the 3D view: its connector expands in the tree to show the selected row.
- [ ] Known: the orange selection colour is close to red parts' own colour (the coxa frame is red in its STEP file). User decided 2026-11-17: leave it for polish (now task 16).

### M2 task 5: face picking

- [ ] Import `coxa-frame.step`, click its top face: the face turns cyan, a yellow arrow points up from where you clicked, and the status bar reads "coxa-frame, face N: plane, normal (0.000, 0.000, 1.000), area ... mm²".
- [ ] Rotate so you can see inside one of the bores and click its wall: the wall turns cyan, a yellow axis line runs through the bore (visible even where the solid hides it), and the status bar gives "cylinder r ... mm, axis ... through ... mm" with a plausible radius.
- [ ] Try a countersink or a fillet if the parts have them (cone, torus) and a curved organic face (B-spline: "BSplineSurface surface, area ...").
- [ ] Ctrl+click another part: the face overlay and axis disappear and both parts are selected. Clicking empty space clears everything.
- [ ] Select a different part in the tree: the face overlay disappears.
- [ ] Rotating the view keeps the overlay glued to the face, with no flicker or z-fighting; the axis line stays on top.

### M2 task 6: commands and undo

- [ ] Import `xl330-Body.step`, click its file node, Edit > Make Link from Selection (Ctrl+L): "Links (1)" holds a link named after the first part with all 16 parts; nothing moves in the 3D view; the title shows `*`.
- [ ] F2 (or Edit > Rename): rename the link to "servo"; the tree updates. Renaming another link to "servo" is refused with a message in the Log.
- [ ] Edit > Add Link, then right-click parts in the tree > Move to Link > the new link: they move in the tree but not in the view. Edit > Unassign Parts puts them back under "Unassigned parts".
- [ ] Delete (Del) a link: its parts return to unassigned, in place.
- [ ] Ctrl+Z repeatedly undoes each step (including the import), Ctrl+Shift+Z redoes them; the Edit menu shows "Undo <step>" / "Redo <step>".
- [ ] Menu items are greyed out when they do not apply (for example Make Link with nothing selected).
- [ ] Edit > Add Link (or move every part out of a link): the link shows as "name (empty)" in grey, with a tooltip saying it has no mass; moving a part in removes the marker.

### M2 task 7: joint creation by snapping

- [ ] Import `xl330-Body.step` and `coxa-frame.step`, make each a link (click file node, Ctrl+L). Click the large hole at the coxa frame's servo end (or the flat face right next to it): the status bar describes the face; Edit > Add Joint at Picked Face (Ctrl+J) is enabled.
- [ ] Ctrl+J: the dialog says what it snapped to (a cylinder with a plausible radius; clicking the flat face next to a hole should still snap to the hole), offers the servo link as parent, and the coxa frame as child. Choose revolute, OK.
- [ ] A triad appears at the hole (x red, y green, z blue along the hole axis) with a white axis line, visible through the part; nothing moves; "Joints (1)" lists it and it is selected (thicker triad).
- [ ] Try "Reverse the axis direction": the triad's z flips. Try fixed and prismatic (limits in mm).
- [ ] Ctrl+J again on the same child: refused with a message in the Log. Picking a part that is not in a link: refused.
- [ ] Ctrl+Z removes the joint and its triad; Ctrl+Shift+Z brings it back.
- [ ] (visibility, added 2026-11-17) Untick the servo link in the tree (or select it and press H): the servo disappears, its parts turn grey in the tree, and clicks reach the horn behind it. Shift+H isolates the selection; H again shows a hidden selection; Shift+H again ends the isolation; Show All (Ctrl+Shift+H) shows everything (since task 23: Alt+H opens Help). Hidden items come back hidden after reopening a project directory.

### M2 task 8: property panel

- [ ] Select nothing: the Properties dock says "Select a part, link or joint to edit its properties."
- [ ] Import `coxa-link.step`, select `coxa-frame:1`: the panel shows its name, source and instance path, and "(unassigned)". Set Mass source to Density and type 318 + Enter: Ctrl+Z undoes the whole value change in one step and the field shows the old value.
- [ ] Select both frame halves (Ctrl+click): "Mass edits apply to all 2 parts"; set the density once for both.
- [ ] Make a link, tick "Override mass properties": mass, CoM (mm) and six tensor fields (g·mm²) appear; enter the XL330 values (18 g, Ixx 2555.525 …); untick removes the override.
- [ ] Select a joint: change type, limits (degrees), origin (mm and roll/pitch/yaw degrees: the child moves and its triad follows), axis, damping. Fixed hides the limits; prismatic shows them in mm.
- [ ] Rename a link to an existing name: a red message in the panel, nothing changes.
- [ ] The panel never needs a horizontal scroll bar at the default dock width; long rows wrap.
- [ ] (added 2026-11-24) Select a screw: an Export section has "Visual mesh" and "Collision mesh", both ticked; unticking changes nothing in the 3D view (they apply at export) but is undoable. Select several parts with different values: a partial tick; clicking sets all. A link's form has "Export of its N parts". Reopening a project saved before this change keeps everything ticked.
- [ ] (added 2026-11-23) Import `test-leg-link.step`, click its file node, Ctrl+L: the link is named "test-leg-link". Under the link there is no "test-leg-link.step" row: `coxa-servo:1 (16)`, the inserts and the screws sit directly under it; hovering the link names the file. Selecting parts from two files and pressing Ctrl+L, or moving another file's part into a link, is refused with a message in the Log (one STEP file per link). Select only the servo's parts (its node) and Ctrl+L: named "coxa-servo". File and sub-assembly rows have checkboxes aligned with the part rows beside them; unticking `coxa-servo:1` hides the servo, the file row shows a partial tick, ticking it shows everything.
- [ ] (added 2026-11-23) Make `coxa-link.step` a link: under the link the tree keeps "coxa-link.step (39)", the frames, "xl330-servo:1 (16)" (collapsed) and the screws; clicking the servo node selects its 16 parts. Select the link: the panel shows "Mass of its 39 parts"; a density there applies to all 39; ticking the override adds the note that part masses are not used. Renaming the link updates the status bar.
- [ ] (fixed 2026-11-23) A part shows File (original name, e.g. coxa-link.step; tooltip gives the stored asset) and Instance (e.g. "xl330-servo:1 / XL330_B3B_EH:1 / pin:1") on their own rows; long names wrap and every row grows to fit when the dock is narrowed or widened; the Name field is full height.

### M2 task 9: mating and placement

- [ ] Import `xl330-Body.step` and `xl330-drive-horn.step`, make each a link. Ctrl+J: the status bar asks for the parent face; click the servo's top face beside the output shaft, then the horn's hub underside (hide the servo with H if needed). Esc cancels at any point.
- [ ] The dialog shows parent "cylinder r=0.0025", the child feature and "face to face"; while it is open the horn is previewed on the shaft, and Flip, Rotate, Offset and Axis update the preview at once.
- [ ] OK: the horn sits on the shaft; the joint triad and white axis are on the shaft; the joint's panel shows Axis "Mate axis (joint z)", Origin about (0, 0, 11.5) mm and Child anchor about (0, 0, -4.15) mm; the numbers fit the dock.
- [ ] Change Axis to Joint x and back, tick Reverse: the white axis line follows; nothing moves. Choose Custom: three fields appear.
- [ ] Select the joint and press Del: the horn returns to where it was imported; Ctrl+Z brings the joint (and the seated horn) back.
- [ ] Select the servo link (no joint): Placement fields; changing Z moves the servo, and the horn follows while jointed. Select the horn link: "Placed by joint horn_joint".
- [ ] Select a part of the servo: its placement is read-only with the note about multi-part assemblies. Import `coxa-frame.step` and select its part: its placement is editable.
- [ ] Projects saved before this change open unchanged (schema version 2 or 1 migrates to 3).
- [ ] (added 2026-11-24, revised) Select a link: "Orient geometry" shows Rotation from CAD and Shift from CAD (zero after import). X +90° turns the servo's horn face from up to sideways and the roll field then reads 90; the link's origin triad keeps z up and Placement stays at zero. Typing a shift sets it from CAD. Centre on link origin fills in the shift (and does nothing when already centred); Reset to CAD puts the geometry back and the fields to zero. Ctrl+Z undoes each change.
- [ ] (added 2026-11-24) A joint's motion axis is a white line through the joint origin, drawn over the joint's red/green/blue triad (it covers the blue z arm when the axis is the mate axis); selecting the joint makes both thicker.
- [ ] (added 2026-11-24) Joint rows in the tree have a checkbox: unticking hides the joint's triad and axis line (the mated parts stay); H hides a selected joint and shows it again; hidden joints are remembered for a project directory.
- [ ] (added 2026-11-24) View > Show Link Origins (or O): a red/green/blue triad at each link's frame, drawn through the solids (for the mated horn: at the horn file's origin, above the joint triad); a selected link's triad is thicker; hiding a link removes its triad; the option is remembered for a project directory.

### M2 task 10: joint origins

- [ ] Import `xl330-Body.step` and `xl330-drive-horn.step`, make each a link. Edit > Add Joint Origin (Ctrl+Shift+J), click the servo's top face beside the shaft: a teal sphere with a small triad appears on the shaft axis, named `xl330-Body_origin`, selected, with z out of the face; it is listed under the link's "Joint origins (1)" row. Esc before clicking cancels.
- [ ] Do the same on the horn's hub underside. Clicking a sphere selects it (Ctrl+click adds); the sphere turns the selection colour; the spheres show through the solids.
- [ ] Edit > Add Joint Origin Between Faces: click one flat face, then the parallel face opposite on the same link: the origin sits midway between them. A face on another link, or one that is not parallel, is refused in the Log.
- [ ] (added 2026-11-24) Rotate a joint origin (X +90°), then Ctrl+J and click just beside its sphere: the status bar and dialog name the joint origin (not a cylinder or plane), and the joint uses the rotated frame.
- [ ] Ctrl+J, click the servo sphere, then the horn sphere: the dialog says "origins meet (z axes opposed; Flip aligns them)", the preview shows the horn on the shaft, and Flip, Rotate and Offset update it. OK joins them.
- [ ] (revised 2026-11-24) Select the servo's joint origin: the panel shows Link, Snapped to, Used by (the joint), an Orient section like a link's (X/Y/Z ±90° buttons, Rotation from snap, Shift from snap, Reset to Snap) and the frame. Shift z 2 mm: the horn follows. X +90°: the origin turns in place, Rotation reads 90, 0, 0, Shift stays 2 mm, and the horn turns with it. Reset to Snap puts it back (then greys out); Ctrl+Z undoes each step.
- [ ] Select the joint: Origin and Child anchor are read-only with "Follows joint origin ..." notes.
- [ ] F2 renames a joint origin; Del deletes it: the joint stays where it is (and its anchors become editable). Mixing a face and a joint origin in Ctrl+J also works.
- [ ] Unticking a joint origin hides its sphere; H hides it and shows it again; View > Show Joint Origins hides all and is remembered for a project directory.
- [ ] Projects saved before this change open unchanged (schema version 3 or older migrates to 4).
- [ ] (added 2026-11-24) With View > Show Link Origins (O) on, each link's origin has a light grey sphere (selection colour when the link is selected); clicking it selects the link. In Ctrl+J, a link origin works as either side: servo shaft joint origin then the horn's link-origin sphere puts the horn's file origin on the shaft with its axes aligned to the shaft origin (dialog: "origins meet (axes aligned; Flip opposes z)"); a joint origin turned with the Orient buttons keeps its turn when joined to a link origin; each origin picked as a side is highlighted (larger, cyan) until the dialog closes or Esc; (added 2026-11-24) in Add Joint Origin and Ctrl+J, moving the mouse outlines the face under it in blue; in Add Joint Origin, white dots mark the snap points (a bore's centre and ends; a flat face's centre and its arc centres), the one near the cursor turns yellow and larger, and clicking puts the origin there; away from the dots a click snaps as before; a link origin with a face mates the face to the link origin's z.

Task 11 (live physics/validation panel), 2026-11-24:

- [ ] Import `xl330-Body.step` and `coxa-frame.step` and make a link of each. The Validation dock's tab reads "Validation (n errors ...)" and lists one "has no mass source" error per part, plus "several roots".
- [ ] Click an issue: its part (or link) is selected in the tree and the viewport.
- [ ] Select all parts and set a density (for example PETG 1270 kg/m³) in Properties: the part errors go at once, and the Physics tab shows the total mass (about 24 g for these two at 1270).
- [ ] Select the coxa frame link: Physics shows its mass, CoM x, y, z (mm, link frame), Ixx to Iyz (g·mm², about the CoM), principal moments and "From 1 part". Select one part: a Part section adds its mass in its file frame, density, volume and method.
- [ ] Change a density, or Ctrl+Z: the numbers update straight away (no freeze).
- [ ] View > Show Mass Properties (M): each link gets a translucent pink ellipsoid (the uniform ellipsoid with its mass and inertia) and a pink CoM dot drawn on top; with links selected, only theirs. Hidden links get none. The setting is remembered for a project directory.
- [ ] A fresh window with nothing imported shows "No problems found." and the Physics guidance text.
- [ ] (added 2026-11-24) Select one `XL330l_PHS_1_7X20_5_DC10` screw: the Mass section says "Also applies to 3 other parts with the same name". Set Measured mass 0.4 g: all four screws get it (their errors go together), other parts are untouched, and Ctrl+Z undoes it for all four.
- [ ] (added 2026-11-24) With Density selected, the Mass section shows "Mass (g)" (coxa frame at 1270 kg/m³: about 5.68 g) and it follows the density as you type; with Measured mass, it shows "Density (kg/m³)" instead (measured 0.4 g on a screw gives its implied density).
- [ ] (added 2026-11-24) Select the XL330 link (or all 16 servo parts). In Mass, choose "Measured mass, all together", set "Together they weigh" to 9 g: the sentence below says every part gets about 615.6 kg/m³ (9 g ÷ 14.62 cm³), Physics shows 9.000 g for the link, and the part errors are gone. Switch "Share it by" to scaling: with no own densities it says each part needs one. Select one case half: it shows "Weighed together with 15 other parts", its share, and Leave the group. Choosing Density for the whole selection ends the group. Ctrl+Z undoes each step.

Task 12 (joint slider preview), 2026-11-24:

- [ ] Join the coxa frame to the servo with a revolute joint (limits -90 to 90). The Joints tab (next to Properties and Physics) shows the joint with a slider and a value in degrees, and a note that this is a preview only.
- [ ] Drag the slider: the coxa turns smoothly about the joint, its joint triad and any joint origins move with it, and the title gets no `*` (nothing to undo). Type 45 in the value field: the slider follows.
- [ ] With the coxa turned, click a face on it: the picked face overlay sits on the turned part. Add a joint origin on it, then Zero All: the origin returns with the part (it is stored in the link).
- [ ] View > Show Mass Properties: the coxa's ellipsoid and CoM turn with it.
- [ ] Fixed joints have no row; with no moving joints the tab shows guidance text.
- [ ] For a project directory, close and reopen: the slider values come back (and the panel layout resets once, because the dock set changed).

Task 13 (save/open/recover), 2026-11-25:

- [ ] Start `uv run rforge-gui` with no project, import `coxa-frame.step`, make a link. The title is `RigidForge *`. Ctrl+S opens a save dialog; save as `~/robots/leg` (any new directory). It becomes `leg.rforge/` with `project.json`, `assets/coxa-frame-<hash>.step`, `rforge.lock` and (on close) `workspace.json`; the title is `leg.rforge - RigidForge`.
- [ ] File > Open Project, choose `leg.rforge`: the status bar shows "Loading geometry" and the parts appear without the window freezing; the camera, hidden items and joint sliders are as you left them.
- [ ] Make an edit, wait 30 s, then kill the app (`kill -9` on its PID, or close the terminal). `leg.rforge/project.recovery.json` exists. Start it again on `leg.rforge`: it offers "Recover Unsaved Changes" with the time. Recover: the edit is back and the title has `*`; Ctrl+Z returns to the saved project.
- [ ] With `leg.rforge` open, start a second `rforge-gui leg.rforge`: it says the project is open in another RigidForge (your user, host and PID). Open Read-Only: the title says "(read-only)" and Ctrl+S asks for a new location. Cancel closes nothing.
- [ ] Make an edit and close the window (or Ctrl+N, or Open): it asks Save / Don't Save / Cancel; Cancel keeps the window open with the edit.
- [ ] Edit `leg.rforge/project.json` in a text editor while it is open, then save in RigidForge: it asks before overwriting.
- [ ] Import a STEP from a folder outside the project, save, change that original file (re-save it in CAD), reopen: a "Source Files Changed" note lists it; the project still shows its imported copy.
- [ ] Save As into a non-empty folder that is not a project is refused with a message.
- [ ] (added 2026-11-25) Start `uv run rforge-gui .` (a directory with no `project.json`), make an edit, Ctrl+S: the Save As dialog opens in that directory instead of saving there silently. After saving as `x.rforge`, Ctrl+S saves in place.
- [ ] (added 2026-11-25) Open and Save As show GNOME's own file chooser (the portal one, as in Files), not the old GTK3 one; its path bar works, and you can go up to a parent folder and save there.
- [ ] (added 2026-11-25) Open `leg.rforge`, move a joint slider: the title gets `*`, and quitting asks Save / Don't Save / Cancel. Don't Save, reopen: the old pose is back. Move it again, Save, reopen: the new pose is back with no `*`. On an untitled project, a moved slider also makes quit ask.
- [ ] Note: `rforge-gui .` in the repo root now also writes `rforge.lock` there while open (gitignored, removed on close), and Save writes `project.json` there.

Task 14 (export dialog), 2026-11-25:

- [ ] Open a project whose links all have mass (for example a saved `leg.rforge`), File > Export (Ctrl+E): the dialog shows URDF and MJCF ticked, "Write visual and collision meshes" ticked, URDF visual meshes STL, and a folder `<name>-export` beside the project. Any validation or mass warnings are listed under the fields.
- [ ] Export: the status bar shows "Export: n%" and the window stays usable; then a box says which files were written, how many mesh files, and "MuJoCo compiles the MJCF". The folder holds `<name>.urdf`, `<name>.xml` and `meshes/*.stl`.
- [ ] `uv run python -m mujoco.viewer --mjcf=<folder>/<name>.xml` (or `simulate`) shows the robot with its parts in place and coloured as in RigidForge.
- [ ] Export again with URDF visual meshes set to COLLADA: `meshes/` now also holds `.dae` files; the URDF's visuals use them, its collisions and the MJCF still use STL. Open the URDF in a viewer you use (RViz, or `yourdfpy <file>.urdf`): the parts show their colours.
- [ ] Export with URDF visual meshes "COLLADA, one file per link": `meshes/` has one `.dae` per link (plus STL for collisions and MJCF); each URDF link has one `<visual>`. In a URDF viewer the parts sit where they do in RigidForge, with their colours.
- [ ] Export dialog on a saved project that has never been exported suggests `<project>.rforge/export`, and the exported URDF and MJCF are named `<project>.urdf` and `<project>.xml`. A project already exported keeps its remembered folder.
- [ ] On a project with no remembered export settings, "URDF visual meshes" defaults to "COLLADA, one file per link".
- [ ] Export dialog "Mesh detail" defaults to Medium, is greyed out when meshes are off, and is remembered on the next export. Coarse gives visibly smaller STL files that still look right in a viewer; screw heads and holes look faceted only up close.
- [ ] Untick "Write visual and collision meshes": the URDF/MJCF have no mesh geometry. Untick both formats: Export is disabled.
- [ ] Clear a part's mass source (or add a second root link), Ctrl+E: the dialog lists the error and Export is disabled.
- [ ] Reopen the dialog: it remembers the last folder and choices (also after closing and reopening the project).
- [ ] Start a large export (the whole hexapod) and press Cancel on the progress bar: the log says "Export cancelled".

Task 1 result 2026-11-17 (user, in chat): "it appears to work, but is ugly still", plus repeated `qt.qpa.wayland.textinput ... disableSurface` warnings. Restyled and the warning silenced (see the run log); the look is open to the user's direction, and further polish is task 13.

### M2 task 15: import error dialogs and empty states

- [ ] New Project: the Project dock shows the empty Links, Joints and Unassigned parts groups as before; the viewport's top line reads "Import a STEP file (Ctrl+I) or open a project (Ctrl+O) to start".
- [ ] Import STEP on an STL or text file renamed to anything: an "Import Failed" dialog says it is not a STEP file RigidForge can read, adds the extension hint for a non-.step name, and shows the details without the full path. The viewport goes back to its start hint.
- [ ] While an import runs on an empty project, the viewport says "Loading..."; when it finishes, the tree lists Links, Joints and Unassigned parts as before.
- [ ] Open a project after corrupting or emptying one file in its `assets/` folder (a copy of a project, not your real one): one "Some Geometry Is Missing" dialog lists that file after loading; the other parts draw; if no part draws, the viewport says the geometry could not be loaded.

### M2 task 16: viewport colours

- [ ] Open the hexapod leg project. Every part shows thin face edges: light grey on the black servo case, screws and the red coxa frame, a darker shade on the light grey and white parts. No edge runs up the side of a screw or shaft (seams are left out).
- [ ] Black parts are readable: their outline and edges show against the dark background, and faces turned toward you get a highlight from the headlight. Light parts are not washed out.
- [ ] Click the red coxa frame: it turns a cyan-tinted red, its edges turn cyan and thicker, and a thick cyan outline follows its silhouette as you rotate the view (curved sides included). It is easy to tell from an unselected red or orange part.
- [ ] Select a link with several parts, then click empty space: every outline and tint goes away.
- [ ] Hide a selected part (H): its edges and outline hide with it; Show All brings them back. Moving a part (link placement or joint) moves its edges and outline with it.
- [ ] A picked face shows lime (not cyan) over the tinted part; the hover outline while placing a joint origin is lime too. Selected joint and link origins are still orange.
- [ ] Load time and rotation speed on the full leg are no worse than before.

### M2 task 16 follow-up: Edit > Settings

- [ ] Edit > Settings... (and Ctrl+,) opens a Settings dialog with a Viewport group and a Projects and export group; Cancel changes nothing.
- [ ] Untick Edges: part edges disappear, but a selected part still shows its cyan edges and outline. Change the edge width: edges get thicker.
- [ ] Untick Headlight: dark parts lose the highlight; the strength field greys out. Set the strength to 80 %: faces toward you look brighter.
- [ ] Show selection as Outline only: a selected part keeps its own colour with a cyan outline. Solid colour: the old look, no outline. Tint strength greys out unless Tint and outline is chosen.
- [ ] Selection colour opens a colour chooser; the button shows the chosen colour and the outline and tint use it.
- [ ] Restore Defaults puts every field back; OK keeps the choice after restarting the GUI (file `~/.config/RigidForge/rigidforge.ini`).
- [ ] On a project never exported, File > Export starts with the export defaults from Settings; a project already exported keeps its own last choice.
- [ ] Viewport tab: tick Orthographic: the view loses perspective without jumping in size; reopening a project keeps orthographic. Choose Turntable: dragging orbits about the vertical and the model never rolls over; middle drag pans and the wheel zooms as before; a click without dragging still selects.
- [ ] Modelling tab: set revolute limits to -150 to 150 and effort 0.6: Ctrl+J's dialog starts with them; changing a joint's type to prismatic in the property panel gives the prismatic range. Set the default density to 1270: switching a part's source to Density starts at 1270 kg/m³.
- [ ] Projects and export tab: Background workers shows "Automatic (n)"; set 1 while a STEP import runs: the import finishes normally, and later imports run one at a time.

### M2 task 17: unified orient UI

- [ ] Select a root link, a single-part-file part, a joint, a joint origin, and a link with parts (Orient geometry): each frame group looks the same: optional note, "Position in ... (mm)" and "Rotation in ... (deg)" with three fields each, then X/Y/Z +90° and −90° buttons in two rows, then its reset buttons.
- [ ] On a root link: type a position, then press Z +90°: the link turns in place (stays where it is); Reset puts it back at the world origin; each press is one Ctrl+Z.
- [ ] On a joint: Origin and Child anchor turn buttons turn the joint frame in place; the child moves to match.
- [ ] Orient geometry still turns about the link origin, and Centre and Reset to CAD work as before; a joint origin's Orient and Reset to Snap work as before.
- [ ] A part of a multi-part assembly, and a joint whose origin follows a joint origin, show the same fields greyed out and no buttons.
- [ ] The groups fit the dock without sideways scrolling.

### M2 task 18: viewport axes upper right

- [ ] The x/y/z orientation axes draw in the upper right corner, not the lower left, and stay readable at small and large window sizes; they do not overlap the start hint at the top.
- [ ] New Project, then import a STEP file: the view shows +x toward the upper right, +y toward the upper left and +z straight up (check against the corner axes).
- [ ] View > Reset Camera (Home) on the hexapod project gives the same view. (The project first opens with its own saved camera.)
- [ ] Follow-up: with the viewport focused, the letters W, S, P, F, 3, E, Q, V, + and − do nothing (no wireframe, no window closing, no line width changes); R resets the camera like Home; H, O and M still work.
- [ ] Follow-up: with Turntable on, drag up and down as far as it goes: the view stops just short of straight down and straight up, never rolls, and no "Resetting view-up" warning appears in the terminal; then press R: same view as Home, no warning.

### M2 task 19: view cube

- [ ] A small bevelled cube (about 85 px, near-white sides, grey bevels, labels TOP, FRONT, RIGHT and the others) sits in the upper right corner with small red x, green y and blue z axes beside one corner, and turns with the view as you orbit. Labels read the right way round, and no label shows through from the far side.
- [ ] At rest the cube is translucent; hovering makes it solid and lights up the side, bevelled edge or corner under the cursor in light blue; moving away clears it. It stays the same size when the window is resized (and on a HiDPI screen).
- [ ] Click TOP: the view looks straight down with +y up on screen. Click FRONT, RIGHT, an edge and a corner: the view turns to look from there, z up, without zooming or moving the centre.
- [ ] Clicking the cube never selects or deselects parts; a click in the scene still selects.
- [ ] With Turntable on, clicking TOP or BOTTOM stops just short of straight down or up, with no VTK warning.
- [ ] The cube does not hide the start hint at the top.
- [ ] Follow-up (ortho faces, the new default camera): on test-leg-link, click FRONT: the screw holes facing you show as plain circles with no inner walls visible, and the model stays the same size. Drag to orbit: perspective returns without a jump in size. Click a corner, or press Home: perspective. Zoom while in the FRONT view, then orbit: the size carries over.
- [ ] Settings > Viewport > Camera lists "Perspective, orthographic on cube faces", "Perspective" and "Orthographic"; Perspective keeps perspective on face clicks, Orthographic stays orthographic while orbiting.

### M2 task 20: material library

- [ ] Edit > Materials opens a Materials window listing PLA, PETG, ABS, Nylon PA12, Aluminium 6061, Steel, Stainless steel 304, Brass and Carbon fibre (CFRP) with densities and notes; it stays open beside the main window.
- [ ] Open the hexapod project (an older file): it gains the same presets (save, reopen: still there, once).
- [ ] Select a frame part: the mass Source list reads Not set, Material, Density (typed), Measured mass, Massless. Choose Material: a material picker appears with the density it gives (read-only); choose PETG: 1270 kg/m³ and the Physics dock mass changes; parts with the same name follow.
- [ ] In the Materials window change PETG to 1000: the part's density and the Physics mass follow; "Used by" counts the parts. Ctrl+Z in the main window puts it back and the table follows.
- [ ] Switch the source to Density (typed): the value stays (1270), now editable; later PETG changes no longer reach it.
- [ ] Add a material, type its name and density; try a duplicate name or a word as density: a message explains and the table resets. Remove a material in use: its parts keep the density, as Custom.

### M2 task 21: a part's CAD material

- [ ] Select the coxa frame: the Mass group (no separate Material group) says "The CAD file says PET Plastic, 1541 kg/m³." with a Use it button; a servo case part says Steel, 7850 kg/m³; a McMaster screw shows no hint. The tree tooltip of each part adds "Material (CAD): ..." where there is one.
- [ ] Use it on the frame adds PET Plastic to Edit > Materials and sets the source to Material: PET Plastic; the button then disappears. Ctrl+Z removes the library entry and the link together. On a servo case part, Use it links the Steel preset (nothing added).
- [ ] With several parts selected that share a CAD material the hint shows for all of them; with different CAD materials it does not.
- [ ] The hint "The CAD file says ..." wraps in full in a narrow Properties dock, with the Use it button on the line below.
- [ ] test-leg-link's brass insert: the hint reads "The CAD file says Brass, 8490 kg/m³. The library's Brass is 8500 kg/m³." with "Use library Brass (8500)" and "Use 8490 kg/m³" on separate rows. Use 8490 sets a typed 8490 (Edit > Materials still shows Brass 8500); Use library links to Brass (8500).

### M2 task 22: duplicate links and joints

- [ ] On a project with a body and one leg jointed to it at a body joint origin (mount), select all of the leg's links in the tree (Ctrl+click) and press Ctrl+D (or Edit > Duplicate, or right-click > Duplicate): the dialog previews copies of exactly the selected links, the joints between them, the joint from the body, and their joint origins; selecting only one link copies only that link. Tick "Also copy the links below the selection" with only the coxa selected: the preview adds the links below it (the whole leg); untick: back to the coxa alone, with names from Find/Replace (pre-filled from the shared prefix). Type r1_ in Replace with: the preview follows. A name already in use shows a problem and greys out Duplicate.
- [ ] Duplicate: the copies appear in the tree under the body, selected, sitting exactly on the original leg; parts keep their names and colours; Ctrl+Z removes them all in one step.
- [ ] Select the copied joint from the body: Properties shows Parent origin = the original mount; choose another of the body's joint origins: the copied leg moves there. Choose "(none: ...)": it stays where it is, with its numeric origin editable again.
- [ ] Changing a mass, a joint limit or a part placement on the copy leaves the original unchanged (plain copies).
- [ ] Export URDF and MJCF: the copied links and joints appear with their new names, and MuJoCo compiles the MJCF.

### M2 task 23: context menus, shortcuts and Open Recent

- [ ] Every menu item shows its key; hovering an item (or a toolbar-less action in a menu) shows the key at the end of its tooltip. Help > Keyboard Shortcuts (Ctrl+?) lists every action, its menu and keys, and the mouse controls.
- [ ] With the viewport focused (click in it), H, Shift+H, Ctrl+Shift+H, O, M, J, R and Home work, Alt+H opens the Help menu, and none of W, S, P, F, 3, E, Q, V does anything.
- [ ] Right-click in the tree on a row that is not selected: that row becomes the selection, then its menu shows. On empty space: Add Link, Import STEP (and Show All if anything is hidden). On a part: Make Link from Selection, Move to Link, Unassign Parts, Hide Selected, Isolate Selected, Rename, Delete. On a link: Duplicate, Hide Selected, Isolate Selected, Rename, Delete. On a joint or joint origin: Hide Selected, Rename, Delete. With two items selected there is no Rename.
- [ ] Right-click in the viewport on a part not selected: it becomes selected (no face overlay or axis appears, and a face picked before is cleared) and the part menu appears at the cursor; on empty space: Reset Camera and a Show submenu (Joint Origins, Link Origins, Mass Properties), plus Show All if anything is hidden. A right-button drag still zooms without a menu. While making a joint (Ctrl+J) the menu is only Cancel Joint.
- [ ] Right-click the tree headings: Links offers Add Link and Hide All Links; Joints offers Add Joint (greyed out until there are two links) and Hide All Joints; Unassigned parts offers Import STEP and Hide All Unassigned Parts; a link's Joint origins heading offers the two Add Joint Origin actions and Hide All Joint Origins. After Hide All, the same item reads Show All.
- [ ] H on a selection hides it and the View menu item then reads Show Selected; H again shows it. Shift+H isolates (the View item then reads End Isolation, no checkbox); Shift+H again shows everything. Ctrl+Shift+H (Show All) shows every hidden item.
- [ ] File > Open Recent lists projects you opened or saved, newest first, with the full path as tooltip; reopening one asks to save unsaved changes first. Rename or move a project folder: its entry shows "(not found)". Clear Recent empties the list. Edit > Settings > Projects and export > Recent projects changes how many are kept.

### M2 task 24: Ctrl+C stops the GUI

- [ ] Start `uv run rforge-gui` from a terminal, open a project, make an edit without saving, press Ctrl+C in the terminal: the window closes at once with no dialog, the terminal shows "RigidForge: Ctrl+C, closing; unsaved edits kept for recovery in ...", and no Python traceback appears (from the app or its worker processes).
- [ ] Start it again and open that project: it offers to recover the unsaved edits.
- [ ] Press Ctrl+C during a STEP import: it still closes cleanly.
- [ ] `kill <pid>` (SIGTERM) does the same as Ctrl+C.

### M2 task 25: faster loading

- [ ] Open the hexapod project twice (close RigidForge in between): the second open shows the geometry noticeably faster (here 2.0 s, then 0.6 s), and `cache/geometry` in the project holds one file per STEP file.
- [ ] The parts look as before: colours, smooth shading, face edges, selection tint and outline, picking and hiding.
- [ ] Delete the project's `cache/` folder: it opens as before (at the first-open speed) and rebuilds the cache.
- [ ] A cache copied from another user's machine is ignored (opens at the first-open speed, then rebuilt): optional.

### M2 task 26: link groups

- [ ] Select the coxa, femur and tibia links, press Ctrl+G (or right-click > Group Links): a folder row with a folder icon appears at the top of Links, named from the links' shared prefix (or "group"), holding the three links; it is selected, and F2 renames it (try "leg 1").
- [ ] Click the group row: its links' parts are highlighted in the viewport, and Properties shows the group's name, its links, and one Mass editor and one Export editor for all their parts.
- [ ] With the group selected: H hides its links, Shift+H isolates them; the group's checkbox unticks and reticks all three, and shows a partial tick when only some are hidden.
- [ ] Right-click the group: Duplicate, Ungroup, Hide, Isolate, Rename, Delete. Delete removes only the folder (the links stay, ungrouped); Ctrl+Z brings it back.
- [ ] Right-click a link: Group Links, Move to Group (lists the groups), and Ungroup when the link is in a group.
- [ ] Duplicate the group (Ctrl+D) with the rename rule for the link prefix: the preview lists "Link groups (1)" with "leg 1" to "leg 2", and after Duplicate the new group "leg 2" is selected, holding the copies.
- [ ] Save, close and reopen: the groups come back. Exports are unchanged by grouping.

### M2 task 27: headless app layer

Nothing should look or behave differently: this moved logic out of the Qt layer. Check that the everyday paths still work.

- [ ] Open the hexapod project: geometry loads, the progress bar runs and goes away, and the title has no unsaved mark.
- [ ] Edit > Undo and Redo read "Undo <edit>" and "Redo <edit>" after an edit (for example "Undo Rename coxa"), are greyed out when there is nothing to undo or redo, and Ctrl+Z / Ctrl+Shift+Z work. Undoing back to the saved state clears the title's unsaved mark.
- [ ] Typing in a property field and then undoing takes it back in one step.
- [ ] Ctrl+J between two faces, and joint origins on a face and between two parallel faces, work as before (the joint dialog's preview moves the child; refusals such as "not in a link" appear in the log).
- [ ] Right-click menus, Group Links / Ungroup, Duplicate and Delete work as before.
- [ ] Edit > Settings: change the selection colour and autosave interval, close and reopen RigidForge: both are kept (the colour matches what you picked).
- [ ] Quit with unsaved edits and reopen: recovery is offered as before.

### M2 task 28: GNOME-like look

Compare side by side with a GNOME app such as Files, in light and dark mode (Edit > Settings > Appearance > Look).

- [ ] Buttons, combo boxes, text fields and spin boxes are rounded and borderless on a faint grey; the default button (OK, Export, Save) is in the desktop accent colour (orange on Yaru).
- [ ] Tabbing through a dialog shows a soft accent-coloured focus ring; hover darkens buttons slightly.
- [ ] Position, orientation and other three-across number fields show their values (fixed 2026-11-28: they were blank with a sliver at the left).
- [ ] Combo boxes show a down chevron; spin boxes show small up and down chevrons that still step the value when clicked.
- [ ] Menus and the menu bar have rounded hover highlights in grey, not orange; separators are thin.
- [ ] Settings tabs show the selected tab with an accent underline; group boxes in Properties and Physics are rounded.
- [ ] Joint sliders have a round handle and an accent-coloured track; the import progress bar is thin and accent-coloured.
- [ ] Scroll bars are thin with no arrows (the Properties panel at its narrowest still has no horizontal scroll bar).
- [ ] Question boxes (close with unsaved edits, recover changes) put Cancel on the left and the default (Save, Recover) on the right; Esc still cancels and Enter still picks the default.
- [ ] Link group folders in the tree use the desktop's folder icon.
- [ ] Switch the desktop between light and dark while the app is open: the controls follow, and the chevrons stay visible.
- [ ] After that switch the project tree's names stay readable, and parts hidden through their link stay grey (fixed 2026-11-28).
- [ ] Joint slider handles are round and full size, not thin (fixed 2026-11-28).
- [ ] Edit > Settings > Appearance > Look > Plain Qt (Fusion) switches at once to the old look, and back; the choice is kept after a restart.
- [ ] Anything that looks wrong or worse than before (clipped text, oversized rows, a control that lost its arrow): say which and where.

### Joint display setting (2026-11-28)

- [ ] Edit > Settings > Viewport > Joints > "Motion axis only": joint triads disappear and only the white motion axes stay.
- [ ] Selecting a joint (tree or viewport) shows its triad; deselecting hides it again. A fixed joint shows only while selected.
- [ ] Switching back to "Frame and motion axis" shows every triad; the choice is kept after a restart.

### Panels dock only (2026-11-28)

- [ ] No panel has a float or close button, and no panel can be dragged to another place; dragging the splitters between panels still resizes them.
- [ ] Properties, Physics, Joints, Validation and Log show their name only on their tab (no second title inside); Project keeps its title.
- [ ] The Wayland warning "This plugin supports grabbing the mouse only for popup windows" no longer appears.
- [ ] View menu panel toggles still hide and show panels; View > Reset Layout still works (also puts back a layout arranged before this change).

### M3 task 2: SDF exporter

- [ ] File > Export shows a third format box, "SDF (Gazebo)", off at first; ticking only SDF still enables Export.
- [ ] Exporting SDF writes `<project>.sdf` (and STL meshes with meshes on); the report ends "Gazebo accepts the SDF (gz sdf -k)."
- [ ] The SDF choice is remembered for the project the next time File > Export opens.
- [ ] Optional: `gz sim <project>.sdf` from the export folder shows the robot fixed to the ground with its meshes (not checked headless).

### M3 task 4: collision shapes

- [ ] Select a part: Properties > Export shows "Collision shape" (Convex hull for newly imported parts, Mesh for parts in projects saved before this change), a concavity threshold (only enabled for Convex pieces) and a state line.
- [ ] The state line starts with what exports ("Exports: a convex hull, computed (1 piece)", "Exports: the mesh as it is"); a link or group lists the mix ("Exports: 2 convex hulls, 37 meshes; ...").
- [ ] Changing the shape or threshold is one undo step each and clears the old result: the state then says "not computed yet", and `cache/collision` holds no file for the old shape.
- [ ] Compute (saved projects only) runs in the background with the progress bar; afterwards the state says "Computed: n pieces" and the log says how many.
- [ ] Convex pieces on a concave part (a frame or horn) gives several pieces; a high threshold gives fewer. Note how long coacd takes on your largest part.
- [ ] Selecting a link or link group: the same controls set every part at once ("(mixed)" when they differ).
- [ ] View > Show Collision Shapes (C) draws the computed hulls see-through in orange over their parts; they move with the joint sliders and disappear when the part is hidden. Still on after reopening the project.
- [ ] Export with meshes: each hull or piece is its own STL in `meshes/`; MuJoCo compiles the MJCF and Gazebo accepts the SDF.
- [ ] An existing project (the hexapod leg) still exports exactly as before until you change a part's shape.

### M3 task 5: CAD re-import

Best done with a real edit in your CAD tool: re-export one of the hexapod link files after changing a hole size, moving one part and deleting another.

- [ ] Select a part, link or link group from one STEP file: File > Re-import Source File... (Ctrl+Shift+I) and Refresh From Source File (Ctrl+Alt+I) are enabled; with parts of two files selected, or nothing, they are not.
- [ ] Re-import opens a file chooser at the original file; after loading, the report lists the matches, a table of changed pieces (volume %, centre moved, placement moved and turned) and, for a deleted piece, a choice (keep, delete, or use a new piece).
- [ ] After Re-import: the changed parts show the new geometry in place; links, joints, masses, collision settings and any Orient geometry turn are unchanged; new pieces appear as unassigned parts; the log summarises it.
- [ ] A joint whose frame no longer lies on its link's geometry gets a warning (the joint keeps its numbers).
- [ ] Edit > Undo returns everything to the old file.
- [ ] Refresh re-reads the original path; if the file is gone it says so and points to Re-import.
- [ ] Save, close, reopen: the project opens with the new file; a kept orphan still shows its old geometry.
- [ ] Note whether your CAD tool kept the instance numbers (`:1`, `:2`) of the remaining parts after deleting one (spike 2's open question): the report's "matched by" column shows it.

### M3 task 6: changed sources on open

- [ ] Re-export a source file from CAD without changing it, then open the project: no question; the log says the file was saved again but its geometry is unchanged.
- [ ] Change the file in CAD (move a part, change a hole), then open: "Source Files Changed" lists it with changed, gone and new counts and offers Re-import Now or Later.
- [ ] Later: the project opens as before, still on its copies; File > Refresh From Source File re-imports when you want.
- [ ] Re-import Now: after the geometry has loaded, the re-import report appears (one per changed file); OK applies it as in task 5.
- [ ] A missing source file is only logged (the project keeps its copy).

### M3 task 3: USD exporter (against Isaac Sim 6.2)

- [ ] File > Export shows "USD (Isaac Sim)", off at first; exporting it writes `usd/<project>.usda` and `usd/payloads/...`; the report says the package opens.
- [ ] Open `usd/<project>.usda` in Isaac Sim (GUI): the robot appears with its colours; the Physics variant is "physx"; collision shapes show as guides.
- [ ] Press Play: the robot stays fixed at its base and the joints swing under gravity, each about the right axis, stopping at its limits.
- [ ] Optional: in Isaac's Physics inspector the masses and joint limits match RigidForge's (limits in degrees).
- [ ] The parts show their colours as real materials (Looks), not only display colours; the robot shows in Isaac's robot tools (it carries IsaacRobotAPI).
- [ ] A joint's PhysX properties show its maximum velocity (deg/s) and friction; the drive shows damping.

### M3 task 8: loop-closure constraints

- [ ] Select two joint origins on different links (where a loop should close, for example the ends of a parallel linkage): Edit > Add Loop Constraint (Ctrl+Alt+L) is enabled; with one origin, or an origin and a link, it is not.
- [ ] The new constraint is selected; the tree shows "Loop constraints (1)"; the property form shows its kind (connect), its links and a gap of 0.000 mm if the origins meet.
- [ ] The viewport shows a magenta line with a dot at each end between the two frames (a single dot when they meet); thicker when selected.
- [ ] Switching to Weld, renaming (F2), Delete and Undo work; with origins that do not meet, the Validation panel warns how far apart they are.
- [ ] Export: the MJCF compiles in MuJoCo (equality), the SDF passes Gazebo, the URDF export warns that the loop was left out.

## Run log

- 2026-11-16: loop set up; waiting for the commit question above.
- 2026-11-16: answer "yes" applied; planning docs, CLAUDE.md and the skill committed on `m1-core`.
- 2026-11-16: started task 1 (scaffold). Paused: `cadquery-ocp` pins vtk 9.6.2; asked whether to switch to `cadquery-ocp-novtk`. Scaffold left uncommitted, task 1 IN PROGRESS.
- 2026-11-16: still waiting for an answer (cadquery-ocp-novtk question); no work done.
- 2026-11-16: answer applied (switch to `cadquery-ocp-novtk`); task 1 (scaffold) done: uv project, src layout, ruff banned-api, pyright strict on core/exporters, markers with auto-skip, `cadquery-ocp-stubs` for OCP types. ruff, format, pyright and pytest (7 passed, 1 skipped) pass.
- 2026-11-16: task 2 (model) done: `rigidforge.core` geometry, extensions and model (links, joints, parts, loop constraints, UUID refs, mass sources, overrides), with round-trip and extension tests. All checks pass (24 passed, 1 skipped).
- 2026-11-16: task 3 (validation) done: `rigidforge.core.validation` with stable issue codes (tree, names, IDs, references, limits, axes, poses, mass inputs, loop constraints); 35 table-driven error cases, 3 warning cases and a hypothesis random-tree test. Tensor SPD/triangle checks deferred to task 4. All checks pass (66 passed, 1 skipped).
- 2026-11-16: task 4 (analytic inertia) done: `rigidforge.core.inertia.check_inertia` (mass, finite, symmetric, SPD, triangle inequality, extreme-ratio warning) wired into validation for inertial overrides; `rigidforge.physics.inertia` with box/cylinder/sphere oracles (match OCCT GProp to 1e-6), rotation, parallel-axis, frame change and combine, plus hypothesis tests. All checks pass (101 passed, 1 skipped).
- 2026-11-16: task 5 (synthetic fixtures) done: `rigidforge.testing.step_fixtures` builds XCAF assemblies from analytic primitives (names, colours, nested sub-assembly, a part instanced twice) and writes STEP in mm or m, with the expected placements, volumes and bboxes; read-back tests through `STEPCAFControl_Reader`. Finding: OCCT STEP output is not byte-reproducible (recorded in design doc section 6, item 7). All checks pass (115 passed, 1 skipped).
- 2026-11-16: task 6 (STEP importer) done: `rigidforge.importers.step` (XCAF tree to shared products and placed leaves in metres, declared-unit and document-unit checks, `scale_to_si` override applied to the B-Rep, candidate parts) and `rigidforge.core.transforms`; tested on the synthetic fixtures (mm and m) and the hexapod coxa frame and XL330 assembly. All checks pass (149 passed, 1 skipped).
- 2026-11-16: task 7 (B-Rep mass properties) done: `rigidforge.physics.brep` (adaptive GProp, Eps 1e-12, closed shells only; rejects surface models and reversed solids) and `rigidforge.physics.mass` (unit-density results, density and override paths with provenance, link merge, geometry cache key); `StepImport.leaf_at`. Finding: default GProp integration is 2e-6 to 1e-5 off on the hexapod frames, recorded in design doc section 7. Measured mass raises until task 17. All checks pass (177 passed, 1 skipped).
- 2026-11-16: task 8 (mesh importer) done: `rigidforge.importers.mesh` (STL, OBJ, DAE, 3MF to metres, one candidate part per object, composed placements, non-rigid transforms baked, welded closed-mesh check) and `rigidforge.physics.mesh` (exact tetrahedron mass properties); synthetic 3MF/STL/OBJ/DAE box fixtures with analytic checks; real-3MF spike recorded in design doc section 6, item 8; `pycollada` added. All checks pass (194 passed, 1 skipped).
- 2026-11-16: task 9 (persistence) done: `rigidforge.core.project` (canonical atomic `project.json` with rotating backup, migration chain, read-only for newer schemas, content-hashed asset copy and checks), golden fixture `tests/data/golden/project-v1`, hypothesis save/load test, byte-identical resave. All checks pass (223 passed, 1 skipped).
- 2026-11-16: task 10 (URDF exporter) done: `rigidforge.exporters.urdf.export_urdf(model, masses, visuals, collisions)` writes deterministic URDF with lxml (validates first; rpy with gimbal-lock handling; requires effort and velocity on revolute and prismatic joints; loop constraints dropped with a warning); tested against analytic box inertia, URDF inertia order and yourdfpy FK at random poses. `types-lxml` (Apache-2.0) added as a dev dependency for pyright strict. All checks pass (237 passed, 1 skipped).
- 2026-11-16: task 11 (MJCF exporter) done: `rigidforge.exporters.mjcf.export_mjcf` (bodies from the joint tree, `fullinertia` in MJCF order, hinge/slide joints with range, damping, friction and effort limits, position actuators from `extensions.mjcf`, loop constraints as site-based connect/weld, mesh assets with visual group 2 and collision group 3); shared `MeshRef` and number formatting moved to `exporters/common.py`. Tested by compiling in MuJoCo (masses, principal moments, full tensor, joints, actuators, meshes, loops) and FK against the URDF export at 50 random poses. All checks pass (246 passed, 1 skipped).
- 2026-11-16: task 12 (CLI) done: `rforge build|export|validate` (`rigidforge.cli`) over `rigidforge.pipeline` (JSON build spec with links, joints in the import frame, densities and MJCF position actuators; default is one link per leaf joined by fixed joints from the first; masses recomputed from the project's own assets). Tested on the synthetic arm (analytic masses, MuJoCo compile, yourdfpy FK, export from a reloaded project byte-identical), a mesh input and bad specs. Not done here: visual/collision mesh files in the exports (the exporters accept `MeshRef`s; B-Rep tessellation is not written yet), and mirrored parts (task 15). All checks pass (266 passed, 1 skipped).
- 2026-11-16: task 13 done: `tests/test_layering.py` (fresh-interpreter import of all headless packages, pipeline and CLI with PySide6/VTK/pyvista/PyQt blocked and a leak check; AST backstop; no `io` subpackage) and `tests/test_roundtrip.py` (in-memory vs reloaded exports, save/load/save byte stability, repeated and location-independent exports, nested STEP and STL inputs). All checks pass (280 passed, 1 skipped).
- 2026-11-16: task 14 done: design doc section 6 gains spike item 9 (leg pair placement and horn seating); section 7 gains an exporters, CLI and layering note (tasks 10 to 13). Doc-only change; checks pass. Next: task 15 (instancing and mirror import).
- 2026-11-16: task 15 done: `rigidforge.core.instancing` (`rigid_copy`, `mirrored_copy`) and `rigidforge.physics.mirror` (B-Rep via `gp_Trsf.SetMirror`, mesh with reversed winding, reflection matrix); `compute_link_masses` now handles mirrored parts. Tests: reflected CoM and R I Rᵀ on the hexapod frames for three planes, valid mirrored B-Rep, outward-wound meshes, instances and mirrors through the pipeline. All checks pass (300 passed, 1 skipped). Next: task 16 (servo assembly).
- 2026-11-16: task 16 done: `rigidforge.core.instancing.instantiate_assembly` places one imported assembly (the XL330, 16 leaves, one stored file) in a link as rigid copies with composed placements and an optional default density; link merging reuses the parallel-axis `combine`. Tests compare link mass, CoM and inertia against a direct reference, with two servos in one link. Densities for the servo are placeholders until tasks 17 and 18. All checks pass (303 passed, 1 skipped). Next: task 17 (measured-mass calibration).
- 2026-11-16: task 17 done: `part_mass_properties` handles `MeasuredMass` via an effective density (measured / volume), with provenance `measured_mass`; tests against the analytic box and the equivalent density. All checks pass. Next: task 18 (servo inertia override).
- 2026-11-16: task 18 done: `instantiate_assembly(override=, override_on=, com_bounds=)` accepts a manufacturer mass/CoM/tensor in the assembly root frame, validates it (positive mass, SPD, triangle inequality, CoM inside geometry bounds to catch frame/unit mistakes), stores it on one part in that part's frame and marks the rest `Massless` (new mass source; skipped by link merging and the pipeline). Tests: link mass, CoM and rotated tensor against the datasheet values, named carrier, validation errors. All checks pass (308 passed, 1 skipped). Next: task 19 (leg assembly script), which needs user input on joint limits, CAD pose angles, measured link masses and XL330 inertia source, so the next run should ask.
- 2026-11-17: no task started. Task 19 is blocked on the user inputs listed under Pending question; Status set to BLOCKED. Working tree clean.
- 2026-11-17: still waiting for an answer (task 19 questions); no work done.
- 2026-11-17: still waiting for an answer (task 19 questions); no work done.
- 2026-11-17: still waiting for an answer (task 19 questions); no work done.
- 2026-11-17: still waiting for an answer (task 19 open items); no work done.
- 2026-11-17: still waiting for an answer (task 19 questions); no work done.
- 2026-11-17: answer applied (limits, face mating, PETG 25%, XL330-M288 table). Task 19 done: `rigidforge.testing.hexapod_leg.build_leg` (4 links, 3 revolute joints with limits, datasheet effort/velocity, MJCF position actuators, three servos with the manufacturer override) and `tests/physics/test_leg_assembly.py` (model structure, link masses vs geometry, servo tensor mapping, reload-identical exports, pairwise Boolean overlap = only the shaft press fit, flange-horn gaps < 1e-6 m, URDF/MJCF FK vs independent FK at 50 random poses). Verified the XL330-M288 spec on emanual.robotis.com. All checks pass (316 passed, 1 skipped). Bolt-pattern alignment is not checked automatically (placement is verified by overlap and gap instead). Paused for the assumptions above and the close-out decision.
- 2026-11-17: leg assumptions answered and applied (idle horn/cap massed, hollow carbon shaft override); all checks pass. Paused for the close-out go-ahead.
- 2026-11-17: M1 close-out. "Done =" checked clause by clause: CLI build of a generated 2-part STEP arm with a revolute joint (tests/cli), SI mass/CoM/inertia against analytic values (tests/cli, tests/physics), validation, project save/load, URDF + MJCF written; MJCF compiles in MuJoCo, URDF loads in yourdfpy, FK agrees; reloaded project exports byte-identical (tests/test_roundtrip.py, tests/cli); headless with PySide6/VTK/pyvista blocked (tests/test_layering.py). ruff, format, pyright and pytest pass (317 passed, 1 skipped). Beyond the definition: mirror/instancing, mesh and 3MF input, servo override, measured mass, and the hexapod leg. Known gaps carried forward: no visual/collision mesh files in exports yet (B-Rep tessellation), placeholder densities (idle horn, idle cap), link masses unweighed. CLAUDE.md project state updated. Not merged or tagged.
- 2026-11-17: user: the STEP shaft bore is accurate (volume 764 mm³ confirms it is a tube). Dropped my inferred 3.0 mm bore and the tube override; the shaft is now the STEP geometry with `MeasuredMass` 1.137 g. All checks pass.
- 2026-11-17: still waiting for an answer (start M2?); no work done. Noted: `main` is at c3a70ce, tag `m1` exists and `m2-gui` is checked out, but the Answer line is empty, so the loop did not start M2.
- 2026-11-17: answer applied (start M2); progress file switched to M2 on `m2-gui`. Started spike 1.
- 2026-11-17: spike 1 done. PySide6 6.12 + vtk 9.7.2 + pyvistaqt 0.13.2 render on Wayland (GL 4.6 core, radeonsi); no second Qt binding; usd-core 26.11 is fine in either import order (closes that verify item). Offscreen Qt cannot render the viewport, so gui tests check scene contents, not pixels. Use `PySide6-Essentials`, not the meta-package. Findings are in design doc section 6, item 11. Next: spike 2 (face picking).
- 2026-11-17: spike 2 done. Per-face tessellation plus `face_id` cell data plus `vtkCellPicker` mapped 718/718 picks to the correct `TopoDS_Face`, with exact cylinder axes. A boolean splits a cylinder into coaxial faces, so snapping must group faces by axis. On 100 hexapod parts (459k tris): 0.6 ms per pick, 17 ms per frame. OCP 8 names: `OCP.collections.IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher`, `TopoDS.Face`. Findings are in design doc section 6, item 12. Next: spike 3 (threading).
- 2026-11-17: spike 3 done. A spawn process pool kept the UI live (max timer gap 21 ms) during a 21 s STEP read and mesh. The Signal from the done-callback thread is delivered on the Qt main thread. Cooperative cancel is useless inside OCCT calls (18.6 s late); killing the process cancels at once but breaks the executor, so task 2 recreates it (0.36 s). Serialise BREP before meshing (1.6 MB vs 38.9 MB). Use `isInParallel=True` (2x faster). Findings are in design doc section 6, item 13. All spikes done; next: task 1 (UI scaffold).
- 2026-11-17: task 1 (UI scaffold) done, needs GUI check: `rigidforge.ui` (MainWindow, five docks, View menu, log dock, `workspace.json` load on open and save on close, `rforge-gui`). `gui` extra (PySide6-Essentials, vtk, pyvista, pyvistaqt) and `pytest-qt`; nested ruff configs for ui/, viewport/ and tests/ui; the layering test also rejects headless imports of ui/viewport. Headless tests: 16 new (workspace round-trip, corrupt and newer files, unknown keys; dock areas, layout round-trip through `workspace.json`, reset, bad blobs). Smoke-launched on Wayland. All checks pass (339 passed, 1 skipped). Next: task 2 (background worker).
- 2026-11-17: user GUI check of task 1: works, looks plain, Wayland textinput warnings. Added `rigidforge.ui.style` (Fusion, palette-role stylesheet re-applied on light/dark change, 300/160 px default dock sizes, tabs on top, guidance text in empty panels, dark gradient viewport placeholder) and a logging rule silencing `qt.qpa.wayland.textinput` warnings. Checked by window grabs on Wayland in light and dark. All checks pass (340 passed, 1 skipped).
- 2026-11-17: user: the restyled look is a good enough base; continue. Task 2 (background worker) done, needs GUI check: `rigidforge.importers.tessellation` (per-face mesh with `face_id`, BREP bytes), `rigidforge.jobs` (picklable `load_step`/`tessellate_brep` and the progress channel), `rigidforge.ui.worker.WorkerService` (spawn pool; main-thread signals; cancel by killing the process and resubmitting the others; crash retry limit), File > Import STEP with status-bar progress and Cancel. Tests: tessellation (volume, winding, face mapping, BREP round trip), jobs in-process, the service under pytest-qt (main-thread delivery, progress, failure, cancel running and queued, crash, shutdown), window import and cancel. Wayland smoke run: 8 leg files in 0.7 s, max UI gap 25 ms. All checks pass (359 passed, 1 skipped). Next: task 3 (viewport).
- 2026-11-17: task 3 (viewport) done, needs GUI check: `rigidforge.viewport` (scene: PolyData with `face_id` and point normals; widget: `QtInteractor` with gradient, axes, hint text, one actor per leaf with shared per-product meshes and `user_matrix`, linear-to-sRGB STEP colours, `scene_bounds`, isometric `reset_camera`, camera state in `workspace.json`). Imports now appear in the viewport; View > Reset Camera (Home). Tests: 19 new (scene and widget headless; window import and camera round trip). Wayland grab of the XL330 looks right. All checks pass (378 passed, 1 skipped). Next: task 4 (project tree + selection model).
- 2026-11-17: user reported VTK's four `Failed to get <colour> buffer size (1282)` warnings at start-up. The viewport now uses a `QtInteractor` subclass that shows only VTK errors during `initializeGL` and restores the level afterwards (verified on Wayland: start-up quiet, later VTK warnings still print). All checks pass (379 passed, 1 skipped).
- 2026-11-17: task 4 (project tree + selection model) done, needs GUI check: `core.kinematics` (FK, robust to unfinished models), `ui.document.ProjectDocument` (model, geometry by sha256, imports as unassigned parts with asset copy or pending copy), `ui.selection.SelectionModel`, `ui.project_tree.ProjectTree` (links with parts, joints, unassigned; two-way selection; expansion kept), viewport keyed by part UUID with `sync`, orange highlight and click/Ctrl-click picking. `LoadedStep` carries `sha256`; `candidate_parts` takes a protocol. Tests: 16 new. Wayland grab shows tree and view selected together. All checks pass (394 passed, 1 skipped). Next: task 5 (face picking) or 6 (commands); both are unblocked.
- 2026-11-17: user asked when a multi-part STEP file becomes one entity; agreed plan recorded (tree grouping now, "Make link from selection" in task 6). Task 4 follow-up: unassigned parts grouped by file and STEP sub-assembly, instance names as row labels, selecting a file or sub-assembly node selects all its parts, selections from the view reveal collapsed rows, user expansion kept. Tests: 4 new. Wayland grab: one click on the XL330 file node selects all 16 parts. All checks pass (398 passed, 1 skipped).
- 2026-11-17: user: leave the selection highlight colour for task 13; noted on task 13 together with the black-part contrast item.
- 2026-11-17: task 5 (face picking) done, needs GUI check: `importers.faces` (per-face kind, area, centroid, normal/axis/radius/half-angle/minor radius/centre, computed in the worker, `transformed` to world), `Viewport.pick` and `clicked(Pick, ctrl)`, cyan face overlay with polygon offset, yellow axis or normal drawn in a top renderer layer sized to the scene, `MainWindow.picked_face` and a status bar description; a plane's origin is the clicked point. Wayland grabs: top face of the coxa frame with its normal, and a 2 mm side bore with its axis visible through the solid. Note for task 7: a short bore seen end-on is hard to click; snapping should also accept its edge circle. Tests: 10 new. All checks pass (406 passed, 1 skipped). Next: task 6 (command layer + undo, with Make link from selection).
- 2026-11-17: found two STEP copies (`assets/tibia-frame-…`, `assets/xl330-Body-…`) committed by mistake in 66d5afb: the user runs `rforge-gui .`, so the repo root is the project and `git add -A` swept them in. Untracked them in 327a69f (files kept on disk) and ignored `/assets/`; the loop now stages explicit paths only.
- 2026-11-17: task 6 (command layer + undo) done, needs GUI check: `core.edits` (links, parts, joints, fields; nothing moves in the world; `EditError`), `ui.commands.ModelCommand` (snapshot undo, merge keys), `ProjectDocument.execute`, `ui.actions.EditActions` (Edit menu, tree context menu with Move to Link, rename, delete, unassign), title `*` when dirty, undoable imports. Fixed a crash from querying a deleted `QUndoStack` in `cleanChanged`. Tests: 14 new (edits keep world transforms, refuse loops and second parents, roll back failed edits; undo/redo restore model equality; actions through the window). Wayland smoke run: servo and coxa frame made into links, undo/redo, title `*`. All checks pass (420 passed, 1 skipped). Next: task 7 (joint creation by snapping).
- 2026-11-17: user asked about empty links. Kept by design. Added validation warning `link_without_mass` (warning only: exporters take masses separately, frame-only links are fine) and greyed "name (empty)" labels with a tooltip in the tree. Tests: 4 new. Wayland grab shows `tool0 (empty)`. All checks pass (424 passed, 1 skipped).
- 2026-11-17: task 7 (joint creation by snapping) done, needs GUI check: `importers.faces.snap_target` (axial faces, and planes snapping to a perpendicular bore or boss within reach of the click, else the plane normal at the click), `core.transforms.frame_from_axis`, `ui.joint_dialog.JointDialog` (parent, type, name, flip, limits in deg or mm), Edit > Add Joint at Picked Face (Ctrl+J) as one undoable edit with a `SnapHint`, joint triads with motion axis drawn on top and thicker when selected. Tests: 11 new. Wayland grab: revolute joint on a coxa bore with its triad. All checks pass (431 passed, 1 skipped). Next: task 8 (property panel).
- 2026-11-17: user request during task 7 checks: link visibility. Added `ui.view_state.ViewState`, viewport `set_visible` (hidden parts not drawn or picked, camera fits visible), tree checkboxes with greyed parts under hidden links, Hide/Isolate/Show All actions, `Workspace.hidden`. Tests: 4 new, including a click reaching a part behind a hidden one. Wayland grab with the servo link hidden. All checks pass (435 passed, 1 skipped).
- 2026-11-17: user: no link dragging in the viewport; hiding is enough.
- 2026-11-17: user: replace Show All with Unhide. Alt+H now unhides the selected items (and a selected part's hidden link), or everything if none is hidden; Hide keeps the selection so H, Alt+H round-trips.
- 2026-11-18: user: revert the joint mate. Reverted the two-pick mate and delete-restores-child commits; behaviour is the one-pick joint of d311b88 again, with visibility and Unhide kept. Mating recorded as an open design item. All checks pass. Task 7 stays DONE (needs GUI check) for the one-pick flow; the loop moves on to task 8, but must not build any mating behaviour until the design is agreed.
- 2026-11-23: user: add a task after task 8 for the mating design. Added as task 8a (numbered so that tasks 9 to 13, which docs and logs refer to by number, keep their numbers); depends on 7 and 8; its design must be agreed with the user before any code.
- 2026-11-23: user: renumber. The mating design is task 9; the old tasks 9 to 13 are now 10 to 14 (physics/validation 10, joint sliders 11, save/open 12, export dialog 13, polish 14). Forward references in the design doc, checklists and docstrings were updated; earlier run-log entries keep the numbers that were current when written.
- 2026-11-23: paused before task 8: four untracked STEP files (`coxa-link`, `femur-link`, `tibia-link`, `test-leg-link`) in `tests/data/hexapod-leg/` that no task explains; inspected read-only (complete link assemblies with fasteners) and asked what they are for and whether to commit them. Nothing else changed.
- 2026-11-23: answer applied: committed the four link STEP files as fixtures and noted them in `doc/milestones.md`. Continuing with task 8.
- 2026-11-23: task 8 (property panel) done, needs GUI check: `ui.property_panel.PropertyPanel` in the Properties dock (part: name, mass source and value, override; link: name, override; joint: name, type, axis, origin in mm and RPY degrees, limits, dynamics; multi-part mass edits), display units with SI storage, merged undo per field, refused edits shown in the panel. Fixed a segfault (QScrollArea.setWidget deleting the editor mid-signal) by detaching the old form with deleteLater. Moved `rpy_from_rotation` to `core.transforms` and added `rotation_from_rpy`. Tests: 7 new. Wayland grab with `coxa-link.step`: density 318 kg/m³ set on a frame. All checks pass (442 passed, 1 skipped). Next: task 9 (mating design), which needs the design agreed with the user first.
- 2026-11-23: user: design the mating (task 9) later. Task 9 marked DEFERRED; the loop skips it and continues with tasks that do not depend on it (10, 11, 12, 13), and must not build any mating behaviour.
- 2026-11-23: user: the Properties source field was badly formatted and did not resize. Split into File and Instance rows, long names breakable, form sized to its height-for-width (QScrollArea ignores it), trailing stretch instead of top alignment (which cut wrapped rows). Test: 1 new (narrow panel, three-level path, full label height, no horizontal scrolling). Wayland grabs at a 240 px dock. All checks pass (443 passed, 1 skipped).
- 2026-11-23: user question about link vs file properties and the lost hierarchy. A link's parts are now grouped by file and sub-assembly in the tree (expansion remembered per link), the link form has a shared part-mass editor with an override note, and the status bar follows renames. Tests: 3 new. Wayland grab of `coxa-link.step` as one link. All checks pass (446 passed, 1 skipped).
- 2026-11-23: user report: a link from `test-leg-link.step` was named after a servo case part, and part rows beside a sub-assembly row looked mis-indented. New links are named by `edits.suggest_link_name` (shared sub-assembly, else file name, else first part). File and sub-assembly rows got tristate visibility checkboxes (hide/show all their parts), which aligns them with part rows. Tests: 2 new, 1 updated. Wayland grab of the test-leg link. Noted, not chased: one VTK warning at startup in that run, "vtkInteractorStyleTrackballCamera: no current renderer on the interactor style". All checks pass (448 passed, 1 skipped).
- 2026-11-23: user: the file row under a link is an extra level. A link whose parts all come from one file now omits it (the link row's tooltip names the file); links mixing files keep file rows; Unassigned parts unchanged. Tests: 1 new, 2 updated. Wayland grab of the test-leg link. All checks pass (449 passed, 1 skipped).
- 2026-11-23: one STEP file per link in the GUI: Make Link and Move to Link refuse to mix files (Log message); no file rows under links; core unchanged. Tests: 2 new, 1 replaced. All checks pass (450 passed, 1 skipped).
- 2026-11-24: user asked where the translation and rotation fields are (only joints have them, as the joint origin). User: make link and part position fields part of task 9. Added to task 9 in `doc/milestones.md`; task 9 stays DEFERRED.
- 2026-11-24: per-part `visual` and `collision` export flags (schema version 2 with migration from 1; golden fixture `project-v2`; v1 migrates and resaves as v2). Export section in the property panel for parts, several parts and links. Flags are honoured once mesh export exists (task 13, now noted there). Tests: 4 new, 2 golden tests reworked. Wayland grab: a steel screw with density 7850 and both meshes off. All checks pass (453 passed, 1 skipped).
- 2026-11-24: user started task 9 (`/milestone-step 9`); task 10 set back to TODO (no code had been written). Wrote the mating and positioning proposal into design doc section 8 and asked for agreement (Status BLOCKED). No code.
- 2026-11-24: user asked how each joint type and its axis are handled; explained (motion axis = parent feature axis, q = 0 at the mated pose, per-type limits and exports). User agreed and asked for an axis choice in the dialog and the properties. Recorded as points 5a and 5b of the proposal; the rest of the proposal still awaits agreement.
- 2026-11-24: user agreed to the whole task 9 proposal, with read-only assembly parts, and asked whether joint axes are visible (yes: triad plus white motion axis, drawn from the stored axis). Building task 9.
- 2026-11-24: task 9 (mating and placement) done, needs GUI check: schema version 3 (`Joint.child_anchor`, `Joint.child_snap_hint`, `Link.placement`; migration; golden v3), kinematics with anchors and placements, `edits.add_joint_frames` and anchor-based `add_joint`, `remove_joint` returning the child, `exporters.common.to_joint_frames` (URDF and MJCF checked against core kinematics in yourdfpy and MuJoCo), `core.mating` restored with `mate_frames` and the axis choice, snapping with plane normals and nearest-rim, Ctrl+J two-pick mate with live preview, property panel axis choice, origin and child anchor, link placement and read-only assembly-part placement. Removed the "Joint mating" open item from CLAUDE.md. Tests: 18 new or rewritten. Wayland trial: horn mated onto the servo, then deleted and returned. All checks pass (471 passed, 1 skipped). Next: task 10 (live physics/validation panel).
- 2026-11-24: user request: optional display of part origins. View > Show Part Origins (O) draws a triad per visible part at its own frame, thicker when selected, saved in workspace.json. Tests: 2 new. Wayland grab of coxa-link.step with 39 origins. All checks pass (473 passed, 1 skipped).
- 2026-11-24: user: the origins should be link origins, not part origins. Replaced: View > Show Link Origins (O) draws a triad per link frame, thicker when selected, none for hidden links; saved as `show_link_origins`. Tests: 2 rewritten. Wayland grab of the mated servo and horn. All checks pass (473 passed, 1 skipped).
- 2026-11-24: user request: rotate a wrongly oriented link while keeping its axes standard, plus translation. Added `edits.reorient_link_geometry` and the link form's Orient geometry section (±90° buttons, rotate/shift with Apply, Centre on link origin). Tests: 2 new. Wayland grab of the servo turned X +90° with its link triad unchanged. All checks pass (475 passed, 1 skipped).
- 2026-11-24: user asked why the orient fields did not follow the buttons, and what Centre does at the STEP origin. Revised: the fields show and set the geometry's rotation and shift relative to its CAD import (`link_geometry_offset`), with Reset to CAD (`edits.set_part_placements`, `cad_placements`); Centre and Reset are no-ops (no undo step) when there is nothing to do; Apply removed. Test rewritten. Wayland grab: roll 90 after X +90°. All checks pass (475 passed, 1 skipped).
- 2026-11-24: user request: hide joints with a checkbox like links. Joint rows are checkable; hidden joints are not drawn; Hide/Unhide include joints; Isolate keeps hidden joints hidden. Test: 1 new. Wayland grab with the horn joint unticked. All checks pass (476 passed, 1 skipped).
- 2026-11-24: user asked the motion axis colour (white) and for it to render on top of the joint origin. The axis is now its own actor in a third renderer layer above the triads. Test: 1 new. Wayland grab of the horn joint. All checks pass (477 passed, 1 skipped).
- 2026-11-24: added task 10 (joint origins, linked) and renumbered: physics/validation 11, joint sliders 12, save/open 13, export dialog 14, polish 15. Forward references updated; older log entries keep their numbers.
- 2026-11-24: task 10 (joint origins) done, needs GUI check: schema version 4 (`JointOrigin`, `Link.joint_origins`, `Joint.parent_origin`/`child_origin`/`child_origin_adjust`; migration; golden v4), `core.joint_origins` (frame, lookup, `refresh_linked_joints`), `edits.add_joint_origin`/`edit_joint_origin`/`remove_joint_origin`, `add_joint_frames` references, `bad_joint_origin_reference` warning; viewport spheres with triads and origin picking; tree groups; Add Joint Origin (face) and Between Faces modes; Ctrl+J with joint origins on either side; delete, rename; property form (offset, angle, flip, Reset to Snap); linked joint poses read-only; View > Show Joint Origins. Tests: 10 new. Wayland grab: two origins joined, servo origin selected. All checks pass (489 passed, 1 skipped). Next: task 11 (live physics/validation panel).
- 2026-11-24: user request: a link origin can be picked as a joint origin. With Show Link Origins on, link origins get pickable spheres; a click selects the link, and Ctrl+J uses it as a side with the identity frame (no stored reference). Tests: 2 new. Wayland grab: coxa link origin joined to the servo shaft joint origin. All checks pass (491 passed, 1 skipped).
- 2026-11-24: user request: orient joint origins the way link geometry is oriented, not Fusion's offset/angle/flip. `JointOrigin.adjust` (a pose relative to the snapped frame) replaces the three fields (schema 4 changed in place: no saved file can hold a joint origin yet); the property form's Orient section has ±90° buttons (in place, about the snapped axes), Rotation and Shift from snap, and Reset to Snap, sharing helpers with the link form. Tests updated. Wayland grab after Shift z 2 mm and X +90°. All checks pass (491 passed, 1 skipped).
- 2026-11-24: user report: a rotated joint origin reverted to its original orientation when used in a joint. Not reproducible in code (the joint uses the rotated frame); likely cause a near miss on the small sphere, which picked the face it was snapped from and snapped to the unrotated frame. Origin spheres are now picked in screen space with an 8 px margin. Test: 1 new. All checks pass (492 passed, 1 skipped). Awaiting the user's confirmation in the GUI.
- 2026-11-24: user request: logging to show the order of their actions (to diagnose the reverted rotation). Added the action log (`ui.action_log`, `core.model_diff`): edits with change summaries, undo/redo, selections, clicks with what they hit, Ctrl+J sides with frames, dialog choices, messages; written by `rforge-gui` to `~/.local/state/rigidforge/actions.log`. Tests: 4 new. All checks pass (496 passed, 1 skipped).
- 2026-11-24: the action log showed the cause of the reverted rotation: the user turned coxa-link_origin 180° (z up) and joined it to the test-leg-link link origin, and the two-origin rule (z opposed) flipped it back. User decision: with a link origin on either side the frames align (Flip opposes z); two joint origins still meet z opposed. Test: 1 new, 1 updated. All checks pass (497 passed, 1 skipped).
- 2026-11-24: user report: a hidden link's joint origins were still drawn. They are now hidden with their link (Hide and Isolate). Test: 1 new. All checks pass (498 passed, 1 skipped).
- 2026-11-24: user request: highlight a link origin clicked as a joint side. Joint and link origins picked in Ctrl+J are drawn 1.5× larger in the picked-face colour until the dialog closes or Esc. Test: 1 new. All checks pass (499 passed, 1 skipped).
- 2026-11-24: user request: task 15 gains a unified orient UI, the viewport axes in the upper right with +x pointing to the upper right, and a view cube for turning the camera. Doc-only change.
- 2026-11-24: user request: show snap locations while adding a joint origin (bore or shaft centre), and edges as the mouse moves. New headless `importers.snap_points` (face outlines from the display mesh, snap points per face); the viewport emits `hovered` on mouse moves in joint and joint origin modes and draws the outline and snap dots; a click uses the highlighted snap point. Tests: 6 new. Wayland grab: coxa frame top face outlined with its arc centres. All checks pass (505 passed, 1 skipped).
- 2026-11-24: task 11 (live physics/validation panel) done, needs GUI check: unit-density B-Rep mass properties per product in the import worker (`LoadedProduct.unit`/`unit_error`), cached in the document by `geometry_cache_key` (in memory; on disk with task 13); headless `physics.live` (`model_mass_properties` turning failures into issues with subjects, `equivalent_ellipsoid`); new codes `mass_properties_failed` and `geometry_not_loaded`; Physics dock (model total, selected link in its frame, selected part with provenance; g, mm, g·mm²); Validation dock (errors first, title counts, click selects the subject; quiet on an empty model); View > Show Mass Properties (M) with translucent inertia ellipsoids and CoM markers for the selected links or all, saved in `workspace.json`. Tests: 8 new. Wayland grab: coxa frame at PETG density, 5.684 g, with its ellipsoid. All checks pass (513 passed, 1 skipped). Next: task 12 (joint slider preview).
- 2026-11-24: user request: propagate a part's mass source and value to other parts with the same name. `edits.same_name_parts`; the property panel's mass editor applies to all namesakes in one undo step and says how many. Tests: 2 new. All checks pass (515 passed, 1 skipped).
- 2026-11-24: user request: task 15 gains a project material density library. Doc-only change.
- 2026-11-24: user request: task 15 gains viewing and using a part's material (from the model and the STEP file). Doc-only change.
- 2026-11-24: user request: show the mass a density gives, and the density a measured mass implies, in the property panel's mass section (read-only, from the cached volume; `ProjectDocument.part_volume`). Test: 1 new.
- 2026-11-24: user question: a 9 g measured mass on the servo's 16 parts gave each part 9 g (144 g total; the action log confirmed it). User decision: measured mass for several parts is their total, shared either by one density for all (default) or by scaling their own densities. Schema version 5 (`MeasuredGroup`, `RobotModel.mass_groups`; migration; golden v5); `physics.mass.group_densities` used by the live panel and the export pipeline; `bad_mass_group` validation; `edits.set_mass_group`/`leave_mass_groups`; property panel "Measured mass, all together" / "each part", share choice and an explanation with the numbers; member view with its share and Leave the group. Tests: 4 new, project goldens updated. Wayland grab: XL330 at 9 g, 615.6 kg/m³ for every part. All checks pass (522 passed, 1 skipped).
- 2026-11-24: task 12 (joint slider preview) done, needs GUI check: `ProjectDocument.joint_positions` and `world()` (all GUI forward kinematics now at the preview pose, so view, picking, snapping, origins and mass marks agree), `pose_changed`; Joints dock (`ui.joint_sliders`: slider and degrees/mm field per moving joint over its limits, Zero All), `LAYOUT_VERSION` 2; positions saved in `workspace.json` `joint_sliders`. Not an edit: no undo step, no dirty mark. Tests: 4 new. Wayland grab: coxa turned 45 degrees on its joint. All checks pass (526 passed, 1 skipped). Next: task 13 (save/open/recover).
- 2026-11-25: task 13 (save/open/recover) done, needs GUI check: File > New, Open Project, Save, Save As (`ui.project_files.ProjectFiles`; dialogs through `MainWindow.ask`/`choose_*`, replaced in tests); headless `core.recovery` (lock file `rforge.lock` with PID/host/user, stale after the process dies, read-only or open-anyway otherwise; recovery file `project.recovery.json` written by a 30 s autosave while dirty, offered on open as one undoable step, removed on save, discard or a clean close; outside-edit check against the hash read; `stale_sources` hint, no re-import). Opening loads geometry from `assets/` in worker processes; Save As copies assets from pending imports or the old directory (`core.project.copy_asset`); unused assets are removed on save except those the undo history still uses. The command line still opens a directory without `project.json` as a new project. Also: two items added to task 15 at the user's request (duplicate links and joints with rename; discuss the tree for repeated assemblies such as six legs). Not done: recovery for untitled projects (no directory to write it to), an on-disk unit-mass cache (recomputed in the worker on open). Tests: 22 new (10 headless, 12 GUI); `tests/ui/conftest.py` answers dialogs so none blocks a headless run. All checks pass (548 passed, 1 skipped). Next: task 14 (export dialog).
- 2026-11-25: task 14 (export dialog) done, needs GUI check. File > Export (Ctrl+E, `ui.export_dialog`): URDF and/or MJCF, meshes on/off, URDF visual meshes STL or COLLADA (COLLADA added at the user's request mid-task; MuJoCo reads no COLLADA, so MJCF and collisions stay STL), output folder; validation and live mass errors block it; runs `jobs.export_model` in the worker, then compiles the MJCF in MuJoCo and reports. Headless: `pipeline.link_meshes` (one file per part geometry, B-Rep tessellation, mirror baked, visual/collision flags), `exporters.mesh_files` (deterministic binary STL and COLLADA), sRGB colours via `core.colour` (moved from the viewport), unsaved imports readable through `asset_files`, CLI `--meshes` and `--urdf-meshes`. Before it, today's task 13 follow-ups were committed separately (46893f5) with the user's OK. Tests: 12 new (7 headless mesh/export, 1 CLI, 4 GUI). All checks pass (563 passed, 1 skipped). Not done: removing stale mesh files from an earlier export. Next: task 15 (polish).
- 2026-11-25: follow-up at the user's request: placed copies of one STEP product share one mesh file (key: file, scale, product, mirror), so `coxa-link.step`'s 39 parts export 14 meshes instead of 39.
- 2026-11-25: follow-up at the user's request: URDF visual meshes can be one COLLADA file per link (`dae_link`: each geometry once, one node per part with its placement and colour; one `<visual>` per link). MJCF and collisions unchanged (STL per part). pytest now filters pycollada's NumPy 2.5 deprecation warning.
- 2026-11-25: follow-up at the user's request: export mesh detail (fine, medium, coarse; medium the default) in the Export dialog, the CLI (`--mesh-detail`) and `export_project`, for faster simulator loading. About half the triangles at medium on the hexapod links; masses unchanged. Hidden-face ray casting filed as an enhancement issue.
- 2026-11-25: follow-up at the user's request: the default export folder is `export/` inside the project directory, and exported URDF and MJCF files are named after the project (`pipeline.export_name`).
- 2026-11-25: follow-up at the user's request: URDF visual meshes default to one COLLADA file per link (`dae_link`) in the dialog, the CLI and `export_project`.
- 2026-11-25: user request: task 15 (polish) split into numbered tasks 15 to 24, one per item, with dependencies; the viewport colour items from the GUI checks became task 16. Doc-only change.
- 2026-11-25: task 14 follow-ups committed (e8fa24b) at the user's request. Task 15 done: Import Failed dialog with plain-words reasons and an extension hint (`ui.text.import_failure`), one Some Geometry Is Missing dialog after a project's loads (`geometry_failures`), the tree's empty state, and the viewport hint for start, loading and missing geometry (`Viewport.set_hint`). Tests: 7 new. All checks pass (576 passed, 1 skipped). Next: task 16 (viewport colours).
- 2026-11-25: user request: the project tree's empty-state message removed; the tree shows its empty groups again, as before task 15.
- 2026-11-26: tree revert committed (c717e28) at the user's request. Task 16 done with the user's choices: face edges on every part (`scene.face_edge_lines`, seams dropped, light on dark parts and dark on light ones), a headlight, and selection as a cyan tint plus cyan edges and a camera-following silhouette (`vtkPolyDataSilhouette`); the picked face and hover outline moved to lime, selected origins stay orange (`SELECTED_MARKER_COLOUR`). Edge extraction takes about 50 ms for the coxa link. Tests: 5 new. All checks pass (581 passed, 1 skipped). Next: task 17 (unified orient UI).
- 2026-11-26: user request: Edit > Settings (Ctrl+,), kept per user in `QSettings`: viewport edges, edge width, headlight and its strength, selection style, colour and tint (`ViewOptions`, `Viewport.set_options`), recovery autosave interval, and export defaults for never-exported projects. Further preferences go there as they come up (CLAUDE.md). Tests: 7 new. All checks pass (588 passed, 1 skipped).
- 2026-11-26: user request after a review of fixed values: Settings gained the camera projection and rotate style, joint limit defaults, the default density and the background worker count, in three tabs. Tests: 6 new. All checks pass (594 passed, 1 skipped). Committed with the Settings dialog at the user's request.
- 2026-11-26: task 17 done: one frame editor (`_frame_editor`) for Orient geometry, joint origin Orient, placements, joint Origin and Child anchor and the read-only joint origin Frame; placements and joint frames gained turn buttons and Reset; turns and resets are their own undo steps. Tests: 3 new. All checks pass (597 passed, 1 skipped). Next: task 18 (viewport axes upper right).
- 2026-11-26: task 18 done: orientation axes in the upper right (`AXES_VIEWPORT`), default view from the -x, -y side so +x points to the upper right (`DEFAULT_VIEW`). Tests: 1 new, 1 updated. All checks pass (598 passed, 1 skipped). Next: task 19 (view cube).
- 2026-11-26: user report: VTK "Resetting view-up since view plane normal is parallel" warning. Cause reproduced: VTK's own r key reset the camera while the turntable looked almost straight down. Fix: VTK's and pyvista's viewport keys switched off (`_quiet_style`), R added as a Reset Camera key, turntable stops 5° short of vertical. Tests: 4 new. All checks pass (603 passed, 1 skipped). Committed at the user's request.
- 2026-11-26: task 19 done: view cube in the upper right (`viewport.view_cube`), 26 click regions with hover, `Viewport.look_from`, axes on the cube replace the separate orientation axes. Tests: 13 new. All checks pass (616 passed, 1 skipped). Next: task 20 (material density library).
- 2026-11-26: user: the cube was too big and ugly; restyled after Fusion 360's ViewCube and OpenCASCADE's AIS_ViewCube (Mayo): fixed 130 px corner, chamfered box with white sides and grey bevels as their own pick pieces, FreeType labels, translucent at rest, far-side labels hidden, axes padded off the corner. Tests: 2 new, 1 replaced. All checks pass (617 passed, 1 skipped). Committed at the user's request.
- 2026-11-26: user question: why a FRONT view still showed perspective in the screw holes. Added Fusion 360's "Perspective with Ortho Faces" as a third camera projection and the default: cube faces switch to orthographic until the next orbit, Home or edge/corner click. Old orthographic tick migrates. Tests: 5 new. All checks pass (622 passed, 1 skipped). Committed at the user's request.
- 2026-11-26: user request: File > Open Recent added to task 23 (doc-only change).
- 2026-11-26: task 20 done with the user's answers (linked materials, presets): schema 6 (`RobotModel.materials`, `Density.material`, migration adds presets with fixed ids, golden v6), library edits that refresh linked parts, `bad_material` validation, the Material picker in the mass editor and Edit > Materials. Tests: 11 new. All checks pass (635 passed, 1 skipped). Next: task 21 (view and use a part's material).
- 2026-11-26: task 21 done: STEP materials read through XCAF (SetMatMode; density g/mm³ in OCCT, ×1e6 to kg/m³, verified against the hexapod files' kg/m³ units; attribute walk because FindAttribute with a tree node segfaults in OCP), shown in the Properties panel and tree tooltip, with Use density / Use library / Add to library. Not persisted (derived from the asset). Tests: 5 new. All checks pass (640 passed, 1 skipped). Next: task 22 (duplicate links and joints; open before starting).
- 2026-11-26: user found mass and material confusing: Material is now a mass source beside Density (typed); the CAD material is a hint with one Use it button inside the Mass group; the separate Material group and the old Part.material row are gone. Then the user found the hint clipped: it now has its own row above the Use it button (a wrapped label beside a button in one row was cut short by the panel's height-for-width sizing). Then (user, brass insert): when the library material of the CAD name has a different density, the hint offers both "Use library Brass (8500)" and "Use 8490 kg/m³". Tests: 3 rewritten, 3 new. All checks pass (643 passed, 1 skipped). Committed at the user's request.
- 2026-11-26: user request: tasks 25 (Ctrl+C in the terminal stops the GUI) and 26 (faster project and STEP loading) added; numbered 25 and 26 at the user's choice. Also fixed task 20's status row, which still said TODO.
- 2026-11-26: task 22 done with the user's answers (plain copies; the incoming joint copied to the same parent, then re-pointed with a new Parent origin choice; no mirroring; enhancement issues sgstreet/RigidForge#3 and #4 filed): `core.duplicate` (copy with remapped ids and a rename rule, checked names), `set_joint_parent_origin`, Edit > Duplicate (Ctrl+D) with a preview dialog, and Parent origin in the joint's properties. Shared test model `rigidforge.testing.models.two_mount_leg`. Tests: 10 new. All checks pass (653 passed, 1 skipped). Next: task 23 (context menus and shortcuts).
- 2026-11-26: user report: selecting one link duplicated every link below it (the "Include the links below the selection" option was on by default). Then at the user's request the option came back, off by default ("Also copy the links below the selection"): by default only the selected links are copied. Tests: 2 new, 2 updated. All checks pass (655 passed, 1 skipped). Committed at the user's request.
- 2026-11-26: user request: task 27 (link groups in the project tree, organisational only; export mapping with sgstreet/RigidForge#3) added to the plan.
- 2026-11-26: task 23 done: a key for every menu action (no clashes, checked by a test; keys in tooltips), Help > Keyboard Shortcuts, right-click menus for the tree and the viewport (right click without drag; right drag still zooms) built from the same actions, File > Open Recent (QSettings, count in Settings). Tests: 8 new, 1 updated. All checks pass (663 passed, 1 skipped). Next: task 24 (GNOME look; open before starting).
- 2026-11-26: user report: a right click on a viewport face selected the face. Now it selects only the part (no face overlay or axis) and clears any picked face. Tests: 1 new. All checks pass (664 passed, 1 skipped). Uncommitted.
- 2026-11-26: user report: Alt+H opens the Help menu, toggles should share one key, and the right-click menus were not context aware. H now hides or shows the selection, Shift+H isolates or ends the isolation, Show All moved to Ctrl+Shift+H (a test rejects Alt+letter menu keys); a right click on an unselected tree row selects it first; the menus are short and specific to parts, links, joints, joint origins or empty space. Tests: 3 new, 3 updated. All checks pass (666 passed, 1 skipped). Uncommitted, with the right-click face fix.
- 2026-11-26: user report: the Joints heading had no Add Joint, and the Links heading offered Import STEP and no Hide All. Tree headings now have their own menus (add to the group, Hide All or Show All of it). Tests: 2 new. All checks pass (668 passed, 1 skipped). Uncommitted, with the earlier task 23 follow-ups.
- 2026-11-26: user: Isolate Selected had a checkbox. Now it has none and reads End Isolation while an isolation holds. Tests updated. All checks pass (668 passed, 1 skipped). Committed with the earlier task 23 follow-ups at the user's request.
- 2026-11-26: user request: the GNOME look moved to the end as task 27; Ctrl+C, faster loading and link groups renumbered 24, 25 and 26 (earlier log entries keep the old numbers). Doc-only change.
- 2026-11-26: task 24 done: Ctrl+C and SIGTERM close the GUI quietly (`SignalBridge`: wakeup fd and socket notifier; `quit_quietly`: recovery file, workspace, lock, workers; a second signal exits at once); workers ignore SIGINT. Tests: 4 new, one end to end with a real process group. All checks pass (672 passed, 1 skipped). Next: task 25 (faster loading).
- 2026-11-26: task 25 done: measured the stages (design doc); a signed geometry cache in cache/geometry (hexapod project open 2.08 s cold, 0.59 s warm), face edges computed in the worker, part actors added without pyvista's O(n^2) naming. Tests: 8 new, 1 updated. All checks pass (680 passed, 1 skipped). Next: task 26 (link groups).
- 2026-11-26: task 26 done: link groups (schema 7, `RobotModel.link_groups`, migration and golden project-v7, `bad_link_group` warnings), edits to group, move, ungroup, delete and rename, duplicated with a counted-up name; tree folders whose selection stands for their links in Duplicate, Hide, Isolate, highlight and mass; Edit > Group Links (Ctrl+G) and Ungroup (Ctrl+Shift+G); group properties with the shared mass editor. Exports unchanged. Tests: 19 new, 2 files updated. All checks pass (701 passed, 1 skipped). Next: task 27 (GNOME look), which needs your decision on how far to go.
- 2026-11-27: user request: after a layering review (for a possible web UI), a headless app layer was added as task 27 (move the document, undo, selection, mating, commands, files, workers and settings out of `ui/` into `rigidforge.app`); the GNOME look is now task 28. Doc-only change.
- 2026-11-27: task 27 done: new headless package `rigidforge.app` (document with a snapshot undo stack replacing QUndoStack, selection, visibility, scene data, joints, mating from MainWindow, edit command list and handlers, panel mass values, open/save/recovery flow through a host protocol, worker pool polled by the front end, settings over a store protocol with a JSON store, plus the Qt-free action log, text, workspace and theme modules); `ui/` now wraps them with Qt signals, actions, timers and dialogs. Same bans, layering test and pyright strict as the core. The plan change that added this task is in the same commit. Tests: 14 new headless tests in tests/app (and the two Qt-free test files moved there), 2 test edits for moved internals; behaviour unchanged. All checks pass (717 passed, 1 skipped). Next: task 28 (GNOME look), which needs your decision on how far to go.
- 2026-11-27: task 28 (GNOME look) has its open item "how far to go": asked under Pending question (recommended: a stylesheet and palette over Fusion, no new dependency). Status BLOCKED; nothing started.
- 2026-11-27: answer "stylesheet over Fusion" applied. Task 28 done: GNOME-like stylesheet over Fusion built from the desktop palette (the portal already gives accent, font, icons and GNOME button order), arrow SVGs for combo and spin boxes, question-box buttons placed by role, themed folder icon, Settings > Appearance > Look to switch back to plain Fusion. Tests: 3 new (test_style), 3 updated. All checks pass (720 passed, 1 skipped). Every M2 task is now done: next run checks the M2 done definition and asks about merging.
- 2026-11-28: user report: in the GNOME look the position and orientation fields were blank with a sliver at the left. Cause: Qt gives a styled spin box without arrow buttons a 1 px text field; fixed with explicit zero-width button subcontrols for `NoButtons` spin boxes. Test added. All checks pass (721 passed, 1 skipped). Uncommitted.
- 2026-11-28: user request: a display setting for joints showing only the white motion axis. Added Settings > Viewport > Joints (`ViewOptions.joint_glyph`: frame and motion axis, or motion axis only with a selected joint's frame). Test added. All checks pass (722 passed, 1 skipped).
- 2026-11-28: user question: why is the hexapod tibia tilted about 2°? Found: its geometry is oriented -3° about y (pitch), from three mouse-wheel ticks over the Orient geometry pitch field (action log, 2026-11-25 16:09:31); Reset to CAD fixes it. A wheel guard (number fields ignore the wheel until clicked into) was tried and removed at the user's request: do not add one again.
- 2026-11-28: M2 close-out. "Done =" checked clause by clause in one headless test through the main window (`tests/ui/test_m2_done.py`): two hexapod STEP files import in worker processes while the event loop runs; the tree and viewport hold every part; a part and a face select and show; a link per file and a revolute joint snapped to the servo spline and horn bore cylinders (axis along z); joint limits, density for every part and a measured mass edited in the property panel, with mass, CoM, inertia and validation following live; undo and redo; Save As, close, reopen with the same model and the camera restored; URDF and MJCF exported from the dialog in a worker, MuJoCo compiles the MJCF and yourdfpy loads the URDF. ruff, format, pyright and pytest pass (723 passed, 1 skipped). Not covered headless (the user's GUI check): the picture itself, real mouse picking, dock layout on screen. Beyond the definition: joint origins, joint sliders, recovery and locking, materials, duplicates, link groups, view cube, geometry cache, the headless app layer, the GNOME look. CLAUDE.md project state updated. Not merged or tagged: asked under Pending question.
- 2026-11-28: two user reports in the GNOME look. (1) After a light/dark switch the project tree's text vanished: shown parts kept light mode's black text colour; they now keep none, and the tree rebuilds on a palette change. (2) The joint slider handle was too thin: a 15 px slider clipped the 16 px handle; sliders are now at least 24 px tall with a 20 px handle. Tests: 2 new. All checks pass (725 passed, 1 skipped).
- 2026-11-28: user request: panels no longer float (on Wayland a floating panel could not be moved) and have no close button; a layout saved with a floating panel reopens docked. Test added. All checks pass (726 passed, 1 skipped).
- 2026-11-28: user request: panels can no longer be moved either (only resized), and tabbed panels lose their duplicate title bar (the tab names them). Test updated. All checks pass (726 passed, 1 skipped).
- 2026-11-28: user: merge `m2-gui` into `main` and tag `m2`. Done by fast-forward, tag `m2` annotated; not pushed.
- 2026-11-28: user: switch the loop to M3. Branch `m3-formats` created from `main` (751af00, tag `m2`); M3 status table added; the three "open before starting M3" items asked under Pending question (Isaac Sim 6.2.0 checked on the official release notes today). Status BLOCKED until answered.
- 2026-11-28: answers applied: Isaac Sim 6.3 targeted (not yet public; task 1 waits for its release), xacro and re-import proposals confirmed. Design doc, milestones and CLAUDE.md updated. Status READY.
- 2026-11-28: user: Isaac Sim is installed at `/home/stephen/Workspace/isaacsim` (VERSION 6.2.0-rc.14); recorded with how the `isaac` tests find it.
- 2026-11-28: M3 spike 1 done in the installed Isaac Sim 6.2.0-rc.14: Isaac's URDF importer shows the 6.x package layout (entry layer with a `Physics` variant set, `payloads/base.usda` with nested link Xforms under `Geometry`, `robot.usda`, `Physics/physics.usda` plus `physx.usda`/`mujoco.usda`, and geometries/instances/materials for meshes); a hand-written plain-`UsdPhysics` arm in that layout simulates in PhysX like Isaac's own import. Findings in design doc section 6, item 14. Next: spike 2 (re-import matching).
- 2026-11-28: M3 spike 2 done: path matching survives resize, move, reorder, removal and addition; renamed instances need the geometric fallback; swapped identical instances fool path matching (the change report must flag them); re-exports change the sha256 even when unchanged, so stale detection must compare content; XCAF keys are not identities. A real CAD case (coxa-frame edited between exports, +0.13 % volume) matches by name. Findings in design doc section 6, item 15. Next: spike 3 (xacro resolution).
- 2026-11-28: M3 spike 3 done on the xacro robots shipped with Isaac Sim (Panda, Kaya, Cobotta): `$(find)` needs ROS 2's ament index, so the importer supplies its own package lookup (patching `xacro.substitution_args._eval_find` in the worker); `package://` URLs resolve through the package list, then an upward search from the file (Kaya's `package://meshes/` is a folder, not a package); macro-only files must be rejected. xacro 2.1.1 is BSD-3 (PyYAML MIT). Findings in design doc section 6, item 16. All spikes done; next: task 2 (SDF exporter), since task 1 waits for Isaac Sim 6.3.
- 2026-11-28: user: Gazebo is installed. Found Gazebo Jetty (`gz-sim` 10.7.0, libsdformat 16.1.0) at `/usr/bin/gz`; `gz sdf -k` validates SDF 1.10 to 1.12 and rejects 1.13, so task 2 targets SDF 1.12 and its `gazebo` tests will run here. Recorded in design doc section 5.
- 2026-11-28: M3 task 2 done: `exporters/sdf.py` writes SDF 1.12 directly from the model (root fixed to world, poses relative to parent link and joint, quaternion poses, loops as ball or fixed joints, name clashes refused); pipeline, CLI (default all formats now include SDF), export job (checks with `gz sdf -k`) and export dialog (SDF box, Gazebo report). Tests: 8 new (6 exporter, 1 leg, 1 dialog), including Gazebo's `--inertial-stats` matching RigidForge's kinematics; 1 updated. The Gazebo install note from this morning is in the same commit. All checks pass (735 passed). Next: task 4 (collision workflow), since task 1 waits for Isaac Sim 6.3 and task 3 depends on it.
- 2026-11-28: task 4 (collision workflow) needs design decisions (per-part collision shape, defaults, migration, export, view): asked under Pending question. coacd 1.0.14 checked: MIT, runs on Python 3.13 and 3.14. Nothing built; status BLOCKED.
- 2026-11-28: answer "agree to all five" applied. M3 task 4 done: schema 8 (`Part.collision_shape` mesh/hull/pieces and `collision_threshold`; new parts hull, migrated parts mesh; golden project-v8), `physics.collision` (trimesh hull, seeded coacd pieces from the fine tessellation), `collision_cache` (signature-named `.npz`, index for out-of-date), export of one STL and one collision per hull or piece (copies share), Compute in the worker pool, panel controls on part, link and group forms, View > Show Collision Shapes (C). coacd 1.0.14 (MIT) added as a dependency. Tests: 7 new (2 app, 3 physics, 2 GUI), 3 updated. All checks pass. Next: task 5 (CAD re-import).
- 2026-11-28: user request after task 4 (confused by results for every shape): the collision state line now leads with what exports, and switching a part's shape or threshold deletes cached results no part uses any more. Tests updated. Committed as its own follow-up at the user's request.
- 2026-11-28: run stopped before task 5: the uncommitted task 4 follow-up is not explained by an IN PROGRESS task; asked whether to commit it first. Changes left as they are.
- 2026-11-28: M3 task 5 done: `core.reimport` (match by path, path suffix and name, then shape with nearest CoM; swap detection; change report; `apply_reimport` keeping IDs and settings and the user's link orientation), `app.reimport` (plan from loaded files, joint-frame warnings, apply as one undoable step), File > Re-import Source File (Ctrl+Shift+I) and Refresh From Source File (Ctrl+Alt+I) with a report dialog choosing keep, delete or remap for gone pieces. Snap hints are not re-resolved (noted). Tests: 8 new (6 app, 2 GUI). All checks pass. Next: task 6 (stale-source detection on open).
- 2026-11-28: M3 task 6 done: opening a project compares hash-changed source files with the project's copies by content (`jobs.compare_source_files`, B-Rep only, task 5 matching); unchanged re-exports are logged, real changes offer Re-import Now (queued, one report per file, after the geometry loads) or Later. Tests: 3 new, 1 updated. All checks pass. Next: task 7 (URDF/xacro import); tasks 1 and 3 wait for Isaac Sim 6.3.
- 2026-11-28: user: build task 3 against Isaac Sim 6.2 now. M3 task 3 done: `exporters/usd.py` writes spike 1's layered package (entry with Physics variants, base, geometries, physics, physx) with UsdPhysics bodies, masses as principal moments, X-axis joints turned onto the motion axis, drives from effort and `extensions.usd`, convex collision approximations and loops; usd-core 26.11 added; pipeline `check_usd`, export job, CLI and an Export dialog box. Tests: 5 new (3 stage, 1 Isaac Sim, 1 dialog), 1 updated; the Isaac test passes with `ISAAC_PATH` set. All checks pass. Task 1 still waits for 6.3. Next: task 7 (URDF/xacro import).
- 2026-11-28: user request: complete the USD export with Isaac 6.2's conventions. Added `robot.usda` (IsaacRobotAPI with link and joint lists, IsaacLinkAPI, IsaacJointAPI), `materials.usda` (UsdPreviewSurface per colour, bound through Looks), Newton velocity/damping/friction in physics.usda and PhysX max velocity and friction in physx.usda, drive damping from joint damping. Checked in Isaac Sim 6.2 (schemas recognised, 618 deg/s on the XL330 joints, materials loaded, leg simulates). Tests: 1 new, 3 updated. Committed as its own follow-up at the user's request.
- 2026-11-28: user: move task 7 (URDF/xacro import) to an enhancement issue and remove it from M3. Opened sgstreet/RigidForge#5 ("URDF and xacro import") with the confirmed rules and spike 3's findings; M3's done definition, task list and testing no longer include it. Next: task 8 (loop-closure constraints); task 1 waits for Isaac Sim 6.3.
- 2026-11-28: run stopped before task 8: the uncommitted USD follow-up and task 7 move are not explained by an IN PROGRESS task; asked whether to commit them first. Changes left as they are.
- 2026-11-28: M3 task 8 done: loops made from two joint origins on different links (`edits.add_loop_constraint`, Edit > Add Loop Constraint, Ctrl+Alt+L), Delete and Rename, a `loop_frames_apart` warning, a tree group, a property form (kind, links, gap) and a viewport line. MJCF, SDF and USD already wrote loops and URDF warns; tests on a four-bar linkage check MuJoCo keeps the loop closed and Gazebo accepts the SDF. Tests: 6 new. All checks pass. Every M3 task is done except task 1, which waits for the Isaac Sim 6.3 release (pin the version, recheck task 3's export).
- 2026-11-28: user correction: Isaac Sim target is 6.2, not 6.3. Task 1 rewritten (pin 6.2, record it in a constant and the USD metadata, confirm the 6.2.0 general release matches the installed rc.14) and unblocked; docs updated. Next: task 1, then the M3 close-out.
- 2026-11-28: M3 task 1 done: the user installed the 6.2.0 release at `/home/stephen/Workspace/isaac-sim` (the old `isaacsim` folder is gone); it is build 52805, the same as 6.2.0-rc.14, so spike 1's and task 3's checks hold. Pinned as `exporters.usd.ISAAC_SIM_VERSION` = 6.2.0 (with the build) and written into the USD entry layer's `customLayerData`; both `isaac` tests pass with `ISAAC_PATH=/home/stephen/Workspace/isaac-sim`. CLAUDE.md and the design doc updated (no open items left). Every M3 task is done: next run is the M3 close-out.
- 2026-11-28: M3 close-out. "Done =" checked in one headless test (`tests/test_m3_done.py`) on the gripper fixture: two links with a revolute joint, an inertial override, densities, and collision shapes (hulls, coacd pieces on the tip); SDF and USD (with URDF and MJCF) exported from the same model with meshes, MuJoCo compiles the MJCF, `Usd.Stage.Open` finds the articulation, Gazebo's `gz sdf -k` accepts the SDF, and the tip's pieces are computed; a changed CAD file (tip resized and moved, a finger removed) re-imported with a change report naming the tip and the gone finger; afterwards the joint frames, the override, the tip's ID, link, mass and collision settings are unchanged, its pieces read out of date, and the next export makes them again and passes the same checks. ruff, format, pyright and pytest pass (767 passed, 1 skipped); the Isaac Sim test passes on 6.2.0. Beyond the definition: loop constraints, Isaac's robot schema and materials, changed-source checks on open. Out of M3: URDF/xacro import (sgstreet/RigidForge#5). CLAUDE.md project state updated. Not merged or tagged: asked under Pending question.
- 2026-11-28: user: merge `m3-formats` into `main` and tag `m3`. Done by fast-forward, tag `m3` annotated; not pushed.
- 2026-11-28: user: start M4. Branch `m4-release` (from `main` at tag `m3`); task 7 (icons and splash screen, from the user's brand kit) added to the plan; M4 status table added; four open items asked under Pending question (package formats, clean machine, sample project, version). Status BLOCKED until answered.
- 2026-11-28: M4 answers applied (`.deb` and AppImage, a virt-manager VM, the hexapod leg sample, 0.5.0 tagged `v0.5.0`); plan, design doc and status table updated. Status READY; next: the packaging spike (task 1).
- 2026-11-28: M4 task 1 (packaging spike) done with Briefcase 0.4.7 on the system Python 3.14.4: the `.deb` (256 MB, 1.6 GB installed) and the AppImage (625 MB, built without Docker) both run with Qt on Wayland, OpenGL 4.6, USD and OCP. Needed: a changelog file; for the AppImage, the template commit before `host_arch` (a Briefcase/template mismatch) and `PXR_PLUGINPATH_NAME` set at start-up (linuxdeploy moves USD's library away from its plugInfo files). FUSE 2 needed or extract-and-run. Findings in design doc section 6, item 17. The M4 answers recorded earlier are in this commit. Next: task 2 (Briefcase config in pyproject.toml).
- 2026-11-28: M4 task 2 (Briefcase config, build and run scripts) done: `[tool.briefcase]` in `pyproject.toml`, `scripts/package.sh`, `python -m rigidforge`, workers started with the real interpreter inside a bundle (`worker_python`), USD plugin path in an AppImage, `tests/test_packaging.py`. `.deb` 303 MB and AppImage 586 MB (Docker, manylinux_2_34, template pinned by a local clone, pip path linked) both pass a headless export with all checks and open a project in the GUI. Found: SIGTERM to the AppImage does not reach the app (task 3). `author_email` was a placeholder to confirm before release. Needs GUI check (checklist added).
- 2026-11-28: user confirmed `author_email = "sgstreet@users.noreply.github.com"` for the packages (already set in `[tool.briefcase]`); no change to `pyproject.toml`.
- 2026-11-28: M4 task 3 (bundling gaps, licence notices) done: `rigidforge.app.notices` and `rforge licences` build the third-party notices from the bundle's own metadata (55 components with licence texts in both packages; shipped LGPL-3.0/GPL-3.0, OCCT LGPL-2.1 and exception, OCP Apache-2.0 and PyOpenGL texts for the four wheels without one; AppImage `usr/lib` listed); the AppImage launcher `exec`s Python, so SIGTERM now closes it cleanly. Both packages rebuilt and checked. Next: task 4 (clean-machine VM), which needs the user's VM.
- 2026-11-28: M4 task 4 started (VM `ubuntu26.04`, found at 10.0.0.35 by its MAC); `scripts/vm-test.sh` and `scripts/package_smoke.py` written (AppImage exports match the source tree byte for byte here). Paused: the VM has no SSH server. Work left uncommitted, task IN PROGRESS.
- 2026-11-28: M4 task 4 (clean-machine test) done in the `ubuntu26.04` VM over SSH: `apt install` of the `.deb` pulled in its missing libraries; installed `.deb` and AppImage both export a source-built project byte for byte as the source tree (23 files), checks and notices (55) pass, and the GUI opens, loads geometry and closes cleanly on SIGTERM in the VM's Wayland session. The AppImage runs with FUSE 3 only. Packages rebuilt (the earlier ones predated the task 3 notices fix). Needs the GUI checklist in the VM.
- 2026-11-28: user: the AppImage's highlight is blue, not the desktop's orange (and its font differs). Cause: linuxdeploy bundled AlmaLinux 9's GLib, which broke Qt's GTK3 theme plugin once QtDBus was imported. Fixed by excluding the GLib family from linuxdeploy (`LINUXDEPLOY_EXCLUDED_LIBRARIES` in the build image); AppImage rebuilt and checked here and in the VM (orange, Ubuntu Sans 11). Uncommitted, awaiting the user.
- 2026-11-28: user: add a setting for the compact font. Edit > Settings > Appearance > Interface font: Desktop font (default) or Custom (family and size, starting at Sans Serif 9 pt). Uncommitted, with the GLib fix; needs GUI check (checklist added).
- 2026-11-28: M4 task 5 done: migration tests for every version and step (goldens and migrations complete, each step alone, extension keys through the chain, recovery files of every version); untitled projects autosave to `~/.config/RigidForge/recovery/` and are offered at the next start; a 5000-part benchmark (`scripts/benchmark.py`) found quadratic id lookups and slow undo snapshots, fixed (a GUI edit 10.2 s to about 1.5 s, tree rebuild 1.9 s to 0.1 s). Needs GUI check (checklist added).
- 2026-11-29: user: add a Flatpak task and a UI bug fix task. Added as tasks 8 (Flatpak, reversing the 2026-11-28 "no Flatpak") and 9 (UI bug fixes, list from the user); task 6 (the release) now comes after both.
- 2026-11-29: M4 task 7 (icons and splash screen) done: brand assets in `ui/brand/` (icon PNGs 16 to 512 px, logo SVGs), window icon, Briefcase `icon` (hicolor PNGs in the `.deb`), the Wayland app ID set before Qt starts and only with an installed desktop entry (checked in the VM: no portal warning), a splash screen with status lines (Settings can turn it off; a start-up question closes it first), and Help > About with the version and the third-party licences. This commit also carries the plan changes for tasks 8 and 9. Needs GUI check (checklist added).
- 2026-11-29: user: an AppImage that integrates itself into the desktop (menu entry and icons) is enhancement issue sgstreet/RigidForge#6, not part of M4.
- 2026-11-29: next is task 8 (Flatpak; task 6 waits on 8 and 9). Paused: runtime, app ID and sandbox permissions are the user's choice (the plan's open items). Nothing started; the uncommitted lines are the issue #6 notes and the task 7 hash.
- 2026-11-29: M4 task 8 (Flatpak) done: freedesktop 26.08 runtime, app ID as the `.deb`, Wayland with X11 fallback, GPU, home folder, no network or sound; built with Flathub's org.flatpak.Builder (installed for the user, through a wrapper without rofiles-fuse); export byte-identical to the source tree here and in the clean VM (Flatpak from apt, runtime from Flathub); GUI starts workers, loads geometry, gets the desktop's accent and app ID, closes cleanly on SIGTERM to the app. Needs GUI check (checklist added).
- 2026-11-29: next is task 9 (UI bug fixes; task 6 waits on it). Paused: the user's list of GUI problems is needed. Nothing started; the uncommitted line is task 8's commit hash.
- 2026-11-29: M4 task 9 (UI bug fixes, the user's five items) done: View menu panel toggles removed; line under the menu bar; one heading weight for panel titles, the selected tab and tree headings; empty-space clicks no longer pick a part (the picker's tolerance accepted far-off triangles; exact picks now, checked against a ray cast on the hexapod leg); normal arrow only while making a joint or joint origin. Needs GUI check (checklist added). Next: task 6 (release).
- 2026-11-29: task 9 follow-up (user): a round face's axis line also shows only while making a joint or joint origin.
- 2026-11-29: user request: a configurable splash screen time (Settings > Appearance, default 5 s); the window appears when the splash closes.
- 2026-11-29: user added to task 6: a user-friendly README with the logo, CI, and a copy of CLAUDE.md in `doc/` with CLAUDE.md refactored for maintenance and feature work.
- 2026-11-29: task 9 follow-up (user): a link origin used as a joint side becomes a linked joint origin at the link frame, so it shows with the joint origins.
- 2026-11-29: user request: a taken joint origin name gets `:2` instead of `_2` (joint origins only; exported names keep `_2`).
- 2026-11-29: M4 task 6 done: hexapod leg sample shipped (Help > Open Sample Project copies it to ~/RigidForge), version 0.5.0, README with logo, user guide, release notes, CI (dry run green in ubuntu:24.04 after adding libraries and Xvfb), release workflow (a v* tag drafts the release; its .deb route checked in Docker here), CLAUDE.md archived and refactored. The clean-VM test found saved files were owner-only (atomic writes); fixed. All three 0.5.0 packages export the shipped sample identically to the source tree in the VM. Release not done: it needs the user's go-ahead.
- 2026-11-29: M4 close-out: done definition met headless (all three packages in the clean VM); release, merge and tags need the user's go-ahead. Paused with that question.
- 2026-11-29: user: proceed with the release. `m4-release` merged into `main` (fast-forward), tagged `m4` and `v0.5.0`, pushed; M4 is closed. Next milestone: none planned yet.
