# RigidForge user guide

RigidForge turns CAD assemblies (STEP) into robot models for simulators. You group parts into rigid **links**, connect the links with **joints** picked straight on the 3D model, check masses and inertia, and export **URDF**, **MJCF** (MuJoCo), **SDF** (Gazebo) and **USD** (Isaac Sim). Each format is written directly from the same model; none is converted from another.

This guide covers version 0.6.1 on Linux. To build a robot from CAD with every step shown, follow the [tutorial](tutorial.md).

## Install

Pick one package from the [release page](https://github.com/sgstreet/RigidForge/releases). All three contain the same app.

| Package | Install | Notes |
| --- | --- | --- |
| `.deb` (Ubuntu 26.04) | `sudo apt install ./rigidforge_0.6.1-1.ubuntu-resolute_amd64.deb` | Adds RigidForge to the Activities overview, with its icon. |
| AppImage | `chmod +x RigidForge-0.6.1-x86_64.AppImage`, then run it | Needs FUSE (`sudo apt install libfuse2t64`), or run it with `APPIMAGE_EXTRACT_AND_RUN=1`. It does not add a menu entry by itself: use [Gear Lever](https://flathub.org/apps/it.mijorus.gearlever) or AppImageLauncher for that, and the dock then shows RigidForge's icon. Once it is in the menu, it registers the `.rforge` file type for you when it starts; after you remove it, the next RigidForge start removes the file type again, and **Help > Remove .rforge File Type** removes it at once. Updates in place (see below). |
| Flatpak | `flatpak install --user RigidForge-0.6.1-x86_64.flatpak` | First time only: `sudo apt install flatpak` and `flatpak remote-add --user --if-not-exists flathub https://flathub.org/repo/flathub.flatpakrepo` (the runtime, freedesktop 26.08, comes from Flathub). Run with `flatpak run io.github.sgstreet.rigidforge`. |

**Updating the AppImage.** From the release after 0.5.0, the AppImage knows where its updates come from (the latest GitHub release) and each release has a `.zsync` file beside it, so an update downloads only the blocks that changed. Use [Gear Lever](https://flathub.org/apps/it.mijorus.gearlever), AppImageLauncher, or AppImageUpdate's command line: `appimageupdatetool RigidForge-<version>-x86_64.AppImage` writes the new version beside the old one. RigidForge 0.5.0 has no update information: replace it by hand once.

The Flatpak can read and write your home folder and drives mounted under `/media`, `/run/media` or `/mnt`; other places outside your home folder are out of its reach. It keeps its own settings and recovery files in `~/.var/app/io.github.sgstreet.rigidforge`, separate from the `.deb`'s.

## A first look: the sample project

Choose **Help > Open Sample Project**. RigidForge copies a hexapod leg to `hexapod-leg.rforge` in your Documents folder (your home folder if you have none) and opens the copy, so you can change it freely. If a copy is already there, it asks whether to open that copy or make a new one; it never overwrites your copy.

![The main window with the sample open](images/main-window.png)

The leg has four links (a base and the coxa, femur and tibia), three Dynamixel XL330 servos and three revolute joints. Try:

- clicking parts in the viewport or the **Project** tree;
- the **Joints** tab: move the sliders to pose the leg;
- the **Physics** tab: each link's mass, centre of mass and inertia;
- **View > Show Mass Properties** (M): centres of mass and inertia ellipsoids;
- **View > Show Joint Lengths** (L): a line from each link's parent joint to each of its child joints, labelled with its length (the coxa, femur and tibia lengths);
- **File > Export** (Ctrl+E): write all four formats.

![The Joints tab posing the leg](images/joint-sliders.png)

## The window

- **Project tree** (left): **Links** (with their parts and joint origins, optionally in link groups), **Joints**, and **Unassigned parts** grouped by file and sub-assembly. The tick box beside an item shows or hides it in the viewport only; hiding never changes the model or the export.
- **Viewport** (centre): left drag rotates, middle drag pans, the wheel or a right drag zooms, and a right click opens a menu for what is under the cursor. Click the view cube to look from a side, edge or corner. Home or R resets the camera.
- **Properties, Physics, Joints** (right): edit the selection, see its mass properties, and pose the joints.
- **Validation, Log** (bottom): problems that would make a bad export (with a count on the tab), and what the app did.

**Help > Keyboard Shortcuts** (Ctrl+?) lists every menu action with its keys, and the mouse controls.

## Building a robot

### 1. Start a project and import CAD

**File > New Project** (Ctrl+N), then **File > Import STEP** (Ctrl+I). A STEP assembly keeps its structure, names and colours. The parts are converted to metres and kilograms when they come in. Save with **File > Save** (Ctrl+S): a project is a single file ending in `.rforge` (see [Project files](#project-files)).

### 2. Make links

A link is one rigid body. Select parts (in the tree or with Ctrl+click in the viewport) and choose **Edit > Make Link from Selection** (Ctrl+L). **Add Link** (Ctrl+Shift+L) makes an empty one. Move parts to another link with **Move to Link** (right-click menu), or take them out with **Unassign Parts** (Ctrl+U). **Group Links** (Ctrl+G) puts links in a folder in the tree; groups only organise the tree and are not exported.

### 3. Give the parts mass

Select a part or a link and choose its mass source in **Properties**:

- **Material**: a density from the project's material library (**Edit > Materials**, Ctrl+Shift+M; it starts with PLA, PETG, ABS, Nylon PA12, Aluminium 6061, Steel, Stainless steel 304, Brass and Carbon fibre (CFRP)). Change a material's density and every part that uses it follows.
- **Density**: a density of its own.
- **Measured mass, all together**: several parts weighed as one; the mass is shared between them.
- **Measured mass, each part**: each part weighs the given mass.
- **Massless**.

**Override mass properties** sets a known mass, centre of mass and inertia directly, for example from a datasheet.

Repeated parts need their mass set once. When parts go into a link (**Make Link from Selection** or **Move to Link**), each part with no mass setting takes the mass source and override of parts with the same name and the same geometry that have one, for example the same servo in every leg; the status bar says how many. Undo takes back the link and the copied settings together. Parts in a measured group, parts that already have a setting, and parts whose matches disagree are left alone. Turn it off in **Edit > Settings > Modelling**. The **Physics** tab shows the results; the inertia is always about the centre of mass. Right-click a value there for **Copy Value** (a row's several values, such as the CoM's x, y and z, are separated by tabs) or **Copy All**, which copies everything the tab shows as `label<Tab>value` lines under each heading, ready to paste into a spreadsheet. Values are copied as shown, in g, mm and g·mm².

![The Physics tab, with a link's centre of mass and inertia ellipsoid in the view](images/physics-mass.png)

### 4. Joint origins (optional)

A joint origin is a named frame on a link that joints can be built from, like Fusion 360's joint origins. **Edit > Add Joint Origin** (Ctrl+Shift+J), then click a face: it snaps to the face's centre, a hole's axis or a shaft's axis. **Add Joint Origin Between Faces** (Ctrl+Alt+J) places one midway between two parallel faces. Turn and shift it in **Properties**; joints built on it follow. **View > Show Joint Origins** (J) shows them.

### 5. Add joints

**Edit > Add Joint** (Ctrl+J), then click the parent side and the child side. Each side can be a face (flat faces meet face to face, round ones line up on their axis), a joint origin, or a link origin (**View > Show Link Origins**, O). A link origin you pick becomes a joint origin at the link's frame, so it shows with the other joint origins. A side can also be picked in the project tree: click a link (it stands for its link origin) or a joint origin. While you make a joint, the origins of empty links (those with no parts, such as a tool or sensor frame) are drawn even with O off, since their origin is all there is to pick. **Add Joint Origin at Link Frame** (Ctrl+Alt+O, or right-click a link) puts a joint origin at each selected link's frame without making a joint. A dialog previews the result and sets the type (fixed, revolute, continuous or prismatic), the axis, the limits, and a flip, turn or offset. Esc cancels.

![The Add Joint dialog, with the joint previewed in the view](images/tutorial-joint-dialog.png)

**View > Show Joint Lengths** (L) draws a line between the frames of each link's parent joint and each of its child joints, labelled with the straight-line distance in millimetres, to check link lengths against CAD or to use in kinematics. The lines follow the joint sliders; a link with no parent joint (the root) or no child joints (a leaf) has none.

Each link has at most one parent joint: the model is a tree. To close a loop (a four-bar linkage, for example), select two joint origins on different links and choose **Add Loop Constraint** (Ctrl+Alt+L). MJCF, SDF and USD keep loop constraints; URDF cannot.

### 6. Collision shapes

Each part has a collision shape in **Properties**: a **convex hull** (the default for new parts), **convex pieces** (an approximate convex decomposition with a threshold), or the **mesh** itself. Hulls and pieces are computed when you export, or when you press **Compute**. **View > Show Collision Shapes** (C) draws them see-through. Computed hulls and pieces are derived data, so they are not saved in the project and computing them does not ask you to save: they are kept in a cache (`~/.cache/rigidforge/projects/`, or `cache/` inside a project folder) and come back when you reopen the project. Only the shape you choose and its threshold are saved; on another machine, or after the cache is cleared, they are computed again.

![Collision hulls drawn over the leg](images/collision-shapes.png)

### 7. Check and export

The **Validation** tab lists errors (which stop an export) and warnings. Select a row to select the item it is about. Then **File > Export** (Ctrl+E): tick the formats, choose whether to write meshes and how fine, and the folder (by default `export/` inside the project).

![The Export dialog](images/export-dialog.png)

| Format | For | Notes |
| --- | --- | --- |
| URDF | ROS, many tools | Visual meshes as one COLLADA file per link (with part colours), one per part, or STL. No loop constraints. |
| MJCF | MuJoCo | |
| SDF | Gazebo | `gz sdf -k` checks it when Gazebo is installed. |
| USD | Isaac Sim 6.2 | A layered stage: geometry, materials and physics in separate files. |

### Changed CAD

If a STEP file changes, select its parts and choose **File > Re-import Source File** (Ctrl+Shift+I) to pick the new file, or **Refresh From Source File** (Ctrl+Alt+I) to re-read it from where it was imported. Links, joints and settings are kept; a report lists the parts that moved, changed, were removed or were added.

![The re-import report for a tibia file whose foot moved 10 mm](images/reimport-report.png)

## Project files

A project is one file, `name.rforge`, holding the model (links, joints, parts, masses, materials) and copies of the CAD files it was imported from. Copy it, mail it or put it on a shared drive like any other document. With the `.deb` or the Flatpak installed, double-clicking it in the file manager opens it in RigidForge. **File > Open Project** (Ctrl+O) opens one, and **File > Open Recent** lists the latest.

What RigidForge makes for itself stays out of the file:

- **The default export folder**, `name-export/`, sits beside the file.
- **Your view of the project** (camera, hidden items, panels, the joint pose), **crash recovery** and the **lock** live in `~/.local/state/rigidforge/projects/`, one folder per project; its `path.txt` says which.
- **Caches and extracted CAD copies** live in `~/.cache/rigidforge/` and are safe to delete while RigidForge is closed.

Moving or renaming a project file starts it with a fresh view and cache; nothing in the project is lost.

Saving is atomic: the new file is written beside the old one and replaces it in one step, so a crash never leaves a half-written project, and the previous save is kept as one backup (`project.rforge.bak` in the project's state folder). While a project is open, RigidForge autosaves unsaved changes (every 30 s by default) and offers to recover them after a crash. Unsaved changes to a project that was never saved are kept too, and offered at the next start. A project open in another RigidForge on the same computer is detected; you can open it read-only. Changes to a read-only project cannot be saved to it: closing it offers **Save As**, to keep them as a new project.

### Project folders, for version control

A single file is awkward in git, so a project can also be a folder, `name/`. In **File > Save As**, choose the file type **RigidForge project folder** to write one; **File > Open Project** opens either kind: choose the `.rforge` file, or the project folder itself. The `.rforge` suffix marks a single file only, so a folder is never named with it, even if you type it; switching the file type adds or drops it on the name. A folder keeps everything inside it:

- `project.json`: the model, as sorted, indented JSON that diffs well. Keep it in version control, with `assets/`.
- `assets/`: copies of the imported CAD files, named by content.
- `cache/`, `workspace.json` (your view), `rforge.lock`, `project.recovery.json` and `export/`: made by the app. Leave them out of version control.

From a source checkout, `rforge pack` and `rforge unpack` convert between the two (see [Command line](#command-line)). Projects saved by RigidForge 0.5.0 are folders named `name.rforge/`; they still open, and **Save** keeps that name; **Save As** to a folder names the new one without the suffix.

## Settings

**Edit > Settings** (Ctrl+,) holds your preferences, stored in `~/.config/RigidForge/rigidforge.ini` and never in a project:

- **Viewport**: face edges, the headlight, how the selection shows and its colour, perspective or orthographic view, and the rotate style.
- **Modelling**: default joint limits, effort and velocity, the density of a part switched to Density, and whether parts put in a link copy the mass settings of matching parts.
- **Projects and export**: autosave interval, export defaults, the number of background workers, and how many recent projects to list.
- **Appearance**: the GNOME-like or plain Fusion look, the interface font, and the splash screen (on or off, and how long it stays up).

## Command line

The `rforge` command works without a window. It comes with a source checkout (see the README's "Building from source"), run as `uv run rforge`; the packages install only the app.

```bash
uv run rforge build robot.step --out out              # import, save out/robot.rforge, export
uv run rforge build robot.step --out out --folder     # the same, saving a project folder
uv run rforge validate out/robot.rforge
uv run rforge export out/robot.rforge --out export --meshes   # all four formats
uv run rforge export out/robot.rforge --out export --format usd
uv run rforge unpack out/robot.rforge robot-git       # a file into a folder (robot-git/)
uv run rforge pack robot-git.rforge robot-shared      # a folder into a file (robot-shared.rforge)
uv run rforge licences                                # third-party licence notices
```

Run `uv run rforge <command> --help` for every option.

## Troubleshooting

- **The AppImage does not start**: install FUSE (`sudo apt install libfuse2t64`), or run it with `APPIMAGE_EXTRACT_AND_RUN=1`.
- **The Flatpak says the runtime is missing**: add the Flathub remote (see [Install](#install)) and install again.
- **What happened?**: every action is logged in `~/.local/state/rigidforge/actions.log` (for the Flatpak, under `~/.var/app/io.github.sgstreet.rigidforge/`). Include it when you report a problem at <https://github.com/sgstreet/RigidForge/issues>.
- **Licences**: Help > About RigidForge > Third-Party Licences.
