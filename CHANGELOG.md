# Changelog

## 0.7.0 (2026-12-09)

Four modelling aids: mass settings that follow repeated parts, jointing empty links from the project tree, joint lengths in the view, and copying from the Physics tab. See the [user guide](https://github.com/sgstreet/RigidForge/blob/main/doc/user-guide.md).

### Install

- **`.deb`** for Ubuntu 26.04: `sudo apt install ./rigidforge_0.7.0-1.ubuntu-resolute_amd64.deb`.
- **AppImage**: `chmod +x RigidForge-0.7.0-x86_64.AppImage` and run it. It needs FUSE (`sudo apt install libfuse2t64`), or `APPIMAGE_EXTRACT_AND_RUN=1`. Add it to the menu with Gear Lever or AppImageLauncher, which can also update it.
- **Flatpak**: `flatpak install --user RigidForge-0.7.0-x86_64.flatpak` (the first time, install Flatpak and add Flathub for its runtime, as described for 0.5.0 below).

### Changes

- **Mass settings follow repeated parts** ([#15](https://github.com/sgstreet/RigidForge/issues/15)): parts put in a link take the mass source and inertial override of parts with the same name and geometry, such as the same servo in every leg, in the same undo step. Edit > Settings > Modelling turns it off.
- **Jointing an empty link** ([#16](https://github.com/sgstreet/RigidForge/issues/16)): while making a joint, click a link or joint origin in the project tree to pick it as a side, and empty links' origins are drawn even with link origins hidden. **Edit > Add Joint Origin at Link Frame** (Ctrl+Alt+O, or a link's right-click menu) adds a joint origin at a link's frame.
- **Joint lengths** ([#17](https://github.com/sgstreet/RigidForge/issues/17)): **View > Show Joint Lengths** (L) draws a line from each link's parent joint to each child joint, labelled with its length in mm, following the joint sliders.
- **Copy from the Physics tab** ([#18](https://github.com/sgstreet/RigidForge/issues/18)): right-click a value for **Copy Value** or **Copy All**; Copy All gives tab-separated lines that paste into a spreadsheet.

## 0.6.1 (2026-12-01)

Documentation: screenshots and a step-by-step tutorial. No change to the app. See the [user guide](https://github.com/sgstreet/RigidForge/blob/main/doc/user-guide.md).

### Install

- **`.deb`** for Ubuntu 26.04: `sudo apt install ./rigidforge_0.6.1-1.ubuntu-resolute_amd64.deb`.
- **AppImage**: `chmod +x RigidForge-0.6.1-x86_64.AppImage` and run it. It needs FUSE (`sudo apt install libfuse2t64`), or `APPIMAGE_EXTRACT_AND_RUN=1`. Add it to the menu with Gear Lever or AppImageLauncher, which can also update it.
- **Flatpak**: `flatpak install --user RigidForge-0.6.1-x86_64.flatpak` (the first time, install Flatpak and add Flathub for its runtime, as described for 0.5.0 below).

### Changes

- **Screenshots and a tutorial** ([#10](https://github.com/sgstreet/RigidForge/issues/10)): the README and the user guide show the window, the joint dialog, the joint sliders, mass properties, collision shapes, the export dialog and the re-import report. The new [tutorial](https://github.com/sgstreet/RigidForge/blob/main/doc/tutorial.md) builds the hexapod leg from its CAD (four STEP files), with a picture at each step, and ends with it in MuJoCo.

## 0.6.0 (2026-12-01)

Projects become single `.rforge` files, and the AppImage now updates itself and integrates with the desktop. See the [user guide](https://github.com/sgstreet/RigidForge/blob/main/doc/user-guide.md).

### Install

- **`.deb`** for Ubuntu 26.04: `sudo apt install ./rigidforge_0.6.0-1.ubuntu-resolute_amd64.deb`.
- **AppImage**: `chmod +x RigidForge-0.6.0-x86_64.AppImage` and run it. It needs FUSE (`sudo apt install libfuse2t64`), or `APPIMAGE_EXTRACT_AND_RUN=1`. Add it to the menu with Gear Lever or AppImageLauncher, which can also update it from now on.
- **Flatpak**: `flatpak install --user RigidForge-0.6.0-x86_64.flatpak` (the first time, install Flatpak and add Flathub for its runtime, as described for 0.5.0 below).

### Changes

- **A project is now a single `.rforge` file** ([#9](https://github.com/sgstreet/RigidForge/issues/9)). It holds the model and the CAD copies, and opens in RigidForge on a double-click once the `.deb` or the Flatpak is installed. Your view, crash recovery and caches go in `~/.local/state/rigidforge` and `~/.cache/rigidforge`, and the default export folder is `name-export/` beside the file.
- Project folders still open and save as folders, for version control. **File > Open Project** opens either kind (a file, or the project folder itself), and **File > Save As** offers both, starting from the project's own name. A folder is never given `.rforge`, even if you type it; folders saved by 0.5.0 (`name.rforge/`) still open, and Save keeps their name.
- New projects and the sample's copy go to `~/Documents` when it exists.
- Closing a project opened read-only with unsaved changes offers **Save As**, not Save.
- Command line: `rforge build` writes a single file (`--folder` for a folder), and `rforge pack` and `rforge unpack` convert between the two.
- The sample project is a single file, copied to `~/Documents` (or your home folder).
- After **Compute** on collision shapes, the log says the hulls and pieces are kept in the project's cache, not saved in the project, which is why computing them does not ask you to save.
- All file dialogs are now RigidForge's own, so they look the same everywhere. The Flatpak can also reach drives under `/media`, `/run/media` and `/mnt`.
- After **Save As**, File > Export defaults to the new project's export folder, not the old project's.
- **AppImage updates** (sgstreet/RigidForge#7): the AppImage carries update information, and each release has a `.zsync` file beside it, so Gear Lever, AppImageUpdate or AppImageLauncher can update it in place, downloading only the blocks that changed. 0.5.0 has no update information: replace it by hand once.
- **AppImage desktop integration:** with Gear Lever (or another tool that adds the AppImage to the applications menu), the dock shows RigidForge's icon, and `.rforge` files get their type and icon and open in RigidForge. Removing the AppImage removes the file type again the next time any RigidForge starts, and **Help > Remove .rforge File Type** removes it at once.

## 0.5.0 (2026-11-29)

The first release: a desktop app for Linux that builds robot models from STEP assemblies and exports URDF, MJCF, SDF and USD. See the [user guide](https://github.com/sgstreet/RigidForge/blob/main/doc/user-guide.md).

### Install

- **`.deb`** for Ubuntu 26.04: `sudo apt install ./rigidforge_0.5.0-1.ubuntu-resolute_amd64.deb`.
- **AppImage**: `chmod +x RigidForge-0.5.0-x86_64.AppImage` and run it. It needs FUSE (`sudo apt install libfuse2t64`), or `APPIMAGE_EXTRACT_AND_RUN=1`. It adds no menu entry by itself (sgstreet/RigidForge#6).
- **Flatpak**: `flatpak install --user RigidForge-0.5.0-x86_64.flatpak`. The first time, install Flatpak and add Flathub, where its runtime (freedesktop 26.08) comes from:
  `sudo apt install flatpak` and `flatpak remote-add --user --if-not-exists flathub https://flathub.org/repo/flathub.flatpakrepo`. It can read and write your home folder, and keeps its settings in `~/.var/app/io.github.sgstreet.rigidforge`.

### What it does

- **Import** STEP assemblies with their structure, names and colours, converted to metres and kilograms; meshes (STL, OBJ, DAE, 3MF) from the command line.
- **Links** from picked parts, link groups in the tree, duplicate links with their joints.
- **Joints** made by picking faces, joint origins or link origins on the model, with a live preview: face to face, coaxial or frame to frame; fixed, revolute, continuous and prismatic; joint sliders to pose the robot. Loop constraints for closed chains (kept by MJCF, SDF and USD).
- **Mass properties** from a material library, a density, a measured mass (for one part or several weighed together) or a datasheet override; live mass, centre of mass and inertia, with inertia ellipsoids in the viewport.
- **Collision shapes** per part: a convex hull, convex pieces (approximate convex decomposition) or the mesh.
- **Validation** before export: one root, no loops in the tree, unique names, valid inertia, closed meshes.
- **Export** to URDF (ROS), MJCF (MuJoCo), SDF (Gazebo) and USD (Isaac Sim 6.2), each written directly from the model, with meshes at a chosen detail.
- **CAD re-import** keeps links, joints and settings when a STEP file changes, with a report of what moved.
- **Projects** as folders (`*.rforge`) with the CAD copied in, atomic saves, crash recovery (also for never-saved projects), and a lock against opening a project twice.
- A **sample project** (Help > Open Sample Project): a hexapod leg with three Dynamixel XL330 servos.

### Known limits

- Linux only (Ubuntu 26.04 tested). Windows and macOS are planned.
- The `rforge` command line comes only with a source checkout.
- URDF/xacro import is not in this release (sgstreet/RigidForge#5).

## Milestones before the first release

- M3: SDF and USD (Isaac Sim 6.2) export, collision shapes (convex hull and coacd pieces), CAD re-import with a change report, loop-closure constraints.
- M2: the Qt GUI over a headless app layer.
- M1: the headless core, STEP to URDF and MJCF, the `rforge` command line.
