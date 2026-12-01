<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="src/rigidforge/ui/brand/rigidforge-logo-horizontal-on-dark.svg">
    <img src="src/rigidforge/ui/brand/rigidforge-logo-horizontal-on-light.svg" alt="RigidForge" width="420">
  </picture>
</p>

<p align="center">
  <strong>Robot models from CAD, for every simulator.</strong><br>
  <a href="https://github.com/sgstreet/RigidForge/actions/workflows/ci.yml"><img src="https://github.com/sgstreet/RigidForge/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-MPL--2.0-blue" alt="Licence: MPL-2.0"></a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="doc/images/main-window-dark.png">
    <img src="doc/images/main-window.png" alt="The RigidForge window with the hexapod leg sample open: the project tree, the 3D view, the Properties panel and the Validation tab" width="900">
  </picture>
</p>

RigidForge is a desktop app that turns a STEP assembly into a simulation-ready robot. Group the parts into rigid links, connect the links with joints by clicking on the 3D model, check the masses and inertia, and export the same robot to:

| Format | Simulator |
| --- | --- |
| **URDF** | ROS and most robotics tools |
| **MJCF** | MuJoCo |
| **SDF** | Gazebo |
| **USD** | NVIDIA Isaac Sim 6.2 |

Each format is written directly from one model, so none of them inherits another's limits.

## Features

- **Keeps your CAD as it is.** STEP assemblies come in with their structure, names and colours, converted to metres and kilograms.
- **Joints by picking.** Click a face, a hole, a shaft or a named joint origin on each side, and preview the joint before you make it. Pose the robot with joint sliders.
- **Real mass properties.** Use a material, a density, what you weighed (one part or several together), or a datasheet value. Mass, centre of mass and inertia update live, with inertia ellipsoids in the view.
- **Collision shapes** per part: a convex hull, convex pieces or the mesh.
- **Checks before export:** one root, no loops in the tree, unique names, valid inertia, closed meshes. Loop constraints for closed chains are exported to MJCF, SDF and USD.
- **CAD changes are easy:** re-import a changed STEP file and keep your links, joints and settings, with a report of what moved.
- **Safe projects:** a project is one `.rforge` file that opens on a double-click (or a folder, for version control), with atomic saves, crash recovery and undo for every edit.

## Install

RigidForge 0.6.0 runs on Linux (tested on Ubuntu 26.04 with Wayland). Download a package from the [releases page](https://github.com/sgstreet/RigidForge/releases):

- **`.deb`** (Ubuntu 26.04):

  ```bash
  sudo apt install ./rigidforge_0.6.0-1.ubuntu-resolute_amd64.deb
  ```

- **AppImage** (needs FUSE: `sudo apt install libfuse2t64`):

  ```bash
  chmod +x RigidForge-0.6.0-x86_64.AppImage
  ./RigidForge-0.6.0-x86_64.AppImage
  ```

  Later releases update in place with Gear Lever, AppImageLauncher or AppImageUpdate (`appimageupdatetool`), downloading only what changed ([user guide](doc/user-guide.md#install)).

- **Flatpak** (the first time, install Flatpak and add Flathub for its runtime):

  ```bash
  sudo apt install flatpak
  flatpak remote-add --user --if-not-exists flathub https://flathub.org/repo/flathub.flatpakrepo
  flatpak install --user RigidForge-0.6.0-x86_64.flatpak
  flatpak run io.github.sgstreet.rigidforge
  ```

## Your first robot

1. Start RigidForge and choose **Help > Open Sample Project**. You get your own copy of a hexapod leg (three Dynamixel XL330 servos, three joints) in your Documents folder.
2. Move the sliders in the **Joints** tab to pose the leg, and look at each link's mass in the **Physics** tab.
3. Choose **File > Export** and write all four formats.

To build your own: **File > Import STEP**, select parts and **Make Link from Selection** (Ctrl+L), give them a material, then **Add Joint** (Ctrl+J) and click the parent and child sides. The [tutorial](doc/tutorial.md) builds that hexapod leg from its CAD, step by step with pictures, and ends with it falling under gravity in MuJoCo; the [user guide](doc/user-guide.md) describes every panel.

## Building from source

You need [uv](https://docs.astral.sh/uv/) and Linux with Wayland or X11.

```bash
git clone https://github.com/sgstreet/RigidForge.git
cd RigidForge
uv sync                                   # Python 3.13 and every dependency
uv run rforge-gui                         # the app
uv run rforge --help                      # the command line: build, export, validate
uv run pytest                             # the tests
```

`scripts/package.sh deb|appimage|flatpak` builds the packages (see [CLAUDE.md](CLAUDE.md) for what each needs).

## Documentation

- [Tutorial: build the hexapod leg](doc/tutorial.md)
- [User guide](doc/user-guide.md)
- [Changelog](CHANGELOG.md)
- [Design document](doc/rigid-forge-software-stack.md): architecture, file format and the reasons behind each choice

## Licence

RigidForge is licensed under the [Mozilla Public License 2.0](LICENSE). It uses Qt and Qt for Python (LGPL 3.0), Open CASCADE Technology (LGPL 2.1 with its exception), OpenUSD (Tomorrow Open Source Technology licence), MuJoCo (Apache 2.0) and other open-source components; **Help > About RigidForge > Third-Party Licences** lists them all. The hexapod leg sample includes CAD of the ROBOTIS Dynamixel XL330.
