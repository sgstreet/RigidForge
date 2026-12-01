"""Take the screenshots in ``doc/images`` (issue #10), so they can be redone when the UI changes.

    uv run python scripts/screenshots.py                  # every picture
    uv run python scripts/screenshots.py main-window pose # just these
    uv run python scripts/screenshots.py --list

Run it in a desktop session (Wayland or X11): the viewport needs OpenGL and the pictures
should have the desktop's fonts and look. It opens windows for about a minute. It never
touches your settings, projects or caches: they go to a temporary folder. ``--out`` picks
another folder for the pictures.

Two sets: the sample project (``Help > Open Sample Project``) for the README and the user
guide, and the tutorial's own model, built by ``scripts/tutorial_leg.py`` step by step,
which takes a picture at each step. The pictures are PNG, at most ``--width`` pixels wide
(1200), in the light look; the main window also in the dark one for the README.

The pictures are not tested: look at them after a run (a window the compositor placed
oddly, an empty viewport, a dialog on the wrong tab).
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
IMAGES = ROOT / "doc" / "images"

SAMPLE_SHOTS = (
    "main-window",
    "joint-sliders",
    "physics-mass",
    "collision-shapes",
    "export-dialog",
)
TUTORIAL_SHOTS = (
    "tutorial-import",
    "tutorial-links",
    "tutorial-materials",
    "tutorial-override",
    "tutorial-origin-servo",
    "tutorial-origin-horn",
    "tutorial-joint-dialog",
    "tutorial-joints",
    "tutorial-pose",
    "tutorial-physics",
    "tutorial-collision",
    "tutorial-export",
    "reimport-report",
)
ALL_SHOTS = SAMPLE_SHOTS + TUTORIAL_SHOTS

WINDOW_SIZE = (1200, 780)


def isolate(dark: bool = False) -> Path:
    """Point every per-user folder at a temporary one, before RigidForge reads any.

    The desktop portal theme (what ``rforge-gui`` uses) ignores the application's colour
    scheme, so the dark pictures are taken with Qt's GTK3 theme, which obeys it."""
    home = Path(tempfile.mkdtemp(prefix="rigidforge-shots-"))
    for variable, folder in (
        ("XDG_CONFIG_HOME", "config"),
        ("XDG_STATE_HOME", "state"),
        ("XDG_CACHE_HOME", "cache"),
        ("XDG_DATA_HOME", "data"),
    ):
        os.environ[variable] = str(home / folder)
    os.environ["QT_QPA_PLATFORMTHEME"] = "gtk3" if dark else "xdgdesktopportal"
    return home


def load_tutorial() -> Any:
    spec = importlib.util.spec_from_file_location(
        "tutorial_leg", ROOT / "scripts" / "tutorial_leg.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class Studio:
    """The application, a window, and the ways to take its picture."""

    def __init__(
        self, out: Path, width: int, wanted: set[str], home: Path, dark: bool = False
    ) -> None:
        from PySide6.QtCore import QSettings, Qt
        from PySide6.QtWidgets import QApplication

        from rigidforge.ui.branding import set_identity
        from rigidforge.ui.main_window import APP_NAME, MainWindow
        from rigidforge.ui.style import apply_style, install_logging_rules

        self.out, self.width, self.wanted, self.home = out, width, wanted, home
        self.suffix = "-dark" if dark else ""
        self.Qt = Qt
        QSettings.setPath(
            QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(home / "config")
        )
        install_logging_rules()
        self.app = QApplication.instance() or QApplication([sys.argv[0]])
        apply_style(self.app)
        self.app.setApplicationName(APP_NAME)
        set_identity(self.app)
        if dark:
            self.app.styleHints().setColorScheme(Qt.ColorScheme.Dark)
            self.settle(1.0)
        MainWindow.ask = lambda _self, _title, _text, choices: choices[-1]  # type: ignore[method-assign,assignment]
        self.window_class = MainWindow
        self.written: list[Path] = []

    # -- the event loop ---------------------------------------------------------------

    def settle(self, seconds: float = 0.4) -> None:
        """Let Qt and VTK paint: events for a moment, and a render of the viewport."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.01)

    def wait(self, condition: Callable[[], bool], timeout: float = 300.0) -> None:
        started = time.monotonic()
        while not condition():
            if time.monotonic() - started > timeout:
                raise TimeoutError("timed out")
            self.app.processEvents()
            time.sleep(0.01)

    # -- windows ----------------------------------------------------------------------

    def new_window(self) -> Any:
        window = self.window_class()
        window.resize(*WINDOW_SIZE)
        window.resizeDocks([window.docks["validation"]], [100], self.Qt.Orientation.Vertical)
        window.show()
        window.raise_()
        self.settle(0.8)
        return window

    @staticmethod
    def fold(tree: Any) -> None:
        tree.collapseAll()
        model = tree.model()
        for row in range(model.rowCount()):
            tree.expand(model.index(row, 0))

    def frame(
        self, window: Any, view: tuple[int, int, int] = (0, -1, 1), zoom: float = 0.9
    ) -> None:
        """Fit the whole scene, look at it from ``view`` (a view cube region) and zoom in."""
        window.viewport.reset_camera()
        window.viewport.look_from(view)
        window.viewport.plotter.camera.zoom(zoom)

    def render(self, window: Any) -> None:
        """Fold the project tree to its links and joints (a tree of hundreds of parts says
        nothing in a picture), then render and let the window paint."""
        self.fold(window.tree)
        window.viewport.plotter.render()
        self.settle(0.5)

    # -- pictures ---------------------------------------------------------------------

    def want(self, name: str) -> bool:
        return name in self.wanted

    def save(self, image: Any, name: str) -> Path:
        from PySide6.QtCore import Qt

        if image.width() > self.width * image.devicePixelRatio():
            image = image.scaledToWidth(self.width, Qt.TransformationMode.SmoothTransformation)
        self.out.mkdir(parents=True, exist_ok=True)
        path = self.out / f"{name}{self.suffix}.png"
        if not image.save(str(path)):
            raise OSError(f"could not write {path}")
        self.written.append(path)
        print(f"wrote {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}")
        return path

    def grab(self, widget: Any) -> Any:
        self.render(widget) if hasattr(widget, "viewport") else self.settle(0.3)
        return widget.grab().toImage()

    def shoot(self, widget: Any, name: str, *, over: Any | None = None) -> None:
        """Save ``widget``'s picture as ``name``.png. With ``over`` (a window), the widget (a
        dialog) is painted in the middle of that window's picture instead, as it would
        look on screen: a compositor does not tell a window where it is."""
        from PySide6.QtGui import QPainter

        if not self.want(name):
            return
        image = self.grab(widget)
        if over is not None:
            base = self.grab(over)
            painter = QPainter(base)
            x = base.width() - image.width() - 24  # at the right: the preview stays in view
            y = (base.height() - image.height()) // 3
            painter.drawImage(int(x), int(y), image)
            painter.end()
            image = base
        self.save(image, name)


def sample_pictures(studio: Studio) -> None:
    """The sample project: README and user guide pictures."""
    if not any(studio.want(n) for n in SAMPLE_SHOTS):
        return
    window = studio.new_window()
    folder = studio.home / "Documents"
    folder.mkdir(parents=True, exist_ok=True)
    path = window.open_sample(folder)
    assert path is not None
    doc = window.document
    studio.wait(
        lambda: len(doc.model.parts) > 0 and len(window.viewport.parts) == len(doc.model.parts)
    )
    studio.wait(lambda: not window.worker.active_jobs())
    ids = {name: link.id for link in doc.model.links for name in (link.name,)}

    # the whole window: the tree folded to its links and joints, a joint selected
    studio.frame(window)
    femur_joint = next(j for j in doc.model.joints if j.name == "femur_pitch")
    window.selection.set({femur_joint.id})
    studio.render(window)
    studio.shoot(window, "main-window")

    # the Joints tab's sliders pose the leg
    window.selection.set(set())
    window.docks["joints"].raise_()
    positions = {j.id: v for j, v in zip(doc.model.joints, (0.45, -0.5, 0.9), strict=True)}
    doc.set_joint_positions(positions)
    studio.render(window)
    studio.shoot(window, "joint-sliders")
    doc.set_joint_positions({})

    # the Physics tab with centres of mass and inertia ellipsoids
    window.mass_action.setChecked(True)
    window.selection.set({ids["coxa"]})
    window.docks["physics"].raise_()
    studio.render(window)
    studio.shoot(window, "physics-mass")
    window.mass_action.setChecked(False)

    # collision hulls, computed in a worker
    if studio.want("collision-shapes"):
        window.selection.set(set())
        window.collisions.compute([p.id for p in doc.model.parts])
        studio.wait(lambda: window.collisions.job is None)
        window.collision_action.setChecked(True)
        frame = next(p for p in doc.model.parts if p.name == "femur_frame_drive")
        window.selection.set({frame.id})
        window.docks["properties"].raise_()
        studio.render(window)
        studio.shoot(window, "collision-shapes")
        window.collision_action.setChecked(False)

    # the export dialog
    if studio.want("export-dialog"):
        export_dialog(studio, window, "export-dialog")

    window.close()


def export_dialog(studio: Studio, window: Any, name: str) -> None:
    """File > Export with all four formats ticked, and a folder name that does not give away
    where the pictures were taken."""
    from rigidforge.ui.export_dialog import ExportDialog, ExportSettings

    issues, blocked = window.exporter.issues()
    settings = ExportSettings(
        Path("~/Documents/hexapod-leg-export"), ("urdf", "mjcf", "sdf", "usd")
    )
    dialog = ExportDialog(settings, issues, blocked, window)
    dialog.show()
    studio.settle(0.5)
    studio.shoot(dialog, name)
    dialog.close()


def reimport_report(studio: Studio, window: Any, link: Any) -> None:
    """Re-import a changed copy of a source file (the foot moved 10 mm along the leg) and
    picture the report it shows."""
    from rigidforge.ui.reimport import ReimportDialog

    text = (ROOT / "tests" / "data" / "hexapod-leg" / "tibia-link.step").read_text()
    moved = text.replace("CARTESIAN_POINT('',(75.,0.,", "CARTESIAN_POINT('',(85.,0.,")
    if moved == text:
        raise ValueError("the foot's placement is not in tibia-link.step any more")
    changed = studio.home / "tibia-link-v2.step"
    changed.write_text(moved)
    shown: list[Any] = []

    def report(plan: Any) -> None:
        dialog = ReimportDialog(plan, window)
        dialog.show()
        studio.settle(0.5)
        studio.shoot(dialog, "reimport-report")
        dialog.close()
        shown.append(plan)
        return None

    window.choose_reimport_file = lambda start: changed  # type: ignore[method-assign]
    window.choose_reimport = report  # type: ignore[method-assign]
    window.selection.set({link})
    window.reimport_action.trigger()
    studio.wait(lambda: window.reimporter.job is None)
    if not shown:
        print("reimport-report: no report was shown (nothing changed?)")


def tutorial_pictures(studio: Studio) -> None:
    """The tutorial's own model, with a picture at each step."""
    if not any(studio.want(n) for n in TUTORIAL_SHOTS):
        return
    script = load_tutorial()
    window = studio.new_window()

    def shot(name: str) -> None:
        picture = {
            "imported": "tutorial-import",
            "links": "tutorial-links",
            "materials": "tutorial-materials",
            "override": "tutorial-override",
            "origin_coxa_servo": "tutorial-origin-servo",
            "origin_coxa_horn": "tutorial-origin-horn",
            "joint_dialog_coxa": "tutorial-joint-dialog",
            "joints": "tutorial-joints",
            "pose": "tutorial-pose",
            "collision": "tutorial-collision",
        }.get(name)
        if picture is None or not studio.want(picture):
            return
        if picture == "tutorial-materials":
            dialog = window.materials_dialog
            assert dialog is not None
            dialog.show()
            studio.settle(0.4)
            studio.shoot(dialog, picture)
            return
        if picture == "tutorial-joint-dialog":
            studio.frame(window)
            dialog = next(
                w for w in studio.app.topLevelWidgets() if w.objectName() == "joint_dialog"
            )
            studio.settle(0.4)
            studio.shoot(dialog, picture, over=window)
            return
        if picture in ("tutorial-override", "tutorial-origin-servo", "tutorial-origin-horn"):
            studio.render(window)  # the camera and the scroll position are the step's own
        else:
            studio.frame(window)
            studio.render(window)
        studio.shoot(window, picture)

    project = studio.home / "Documents" / "hexapod-leg-tutorial"
    project.parent.mkdir(parents=True, exist_ok=True)
    tutorial = script.Tutorial(window, project=project, wait=studio.wait, shot=shot)
    tutorial.build()
    studio.render(window)
    tutorial.pose()
    window.mass_action.setChecked(True)
    window.selection.set({tutorial.links["femur"]})
    window.docks["physics"].raise_()
    studio.render(window)
    studio.shoot(window, "tutorial-physics")
    window.mass_action.setChecked(False)
    if studio.want("tutorial-export"):
        export_dialog(studio, window, "tutorial-export")
    if studio.want("reimport-report"):
        reimport_report(studio, window, tutorial.links["tibia"])
    window.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Take the documentation's screenshots.")
    parser.add_argument("names", nargs="*", help="pictures to take (default: all)")
    parser.add_argument("--out", type=Path, default=IMAGES, help="folder for the PNG files")
    parser.add_argument("--width", type=int, default=1200, help="widest picture in pixels")
    parser.add_argument("--list", action="store_true", help="list the picture names and exit")
    parser.add_argument(
        "--dark", action="store_true", help="only the main window, in the dark look"
    )
    args = parser.parse_args()
    known = set(ALL_SHOTS) | {"main-window-dark"}
    if args.list:
        print("\n".join([*ALL_SHOTS, "main-window-dark"]))
        return 0
    unknown = [n for n in args.names if n not in known]
    if unknown:
        parser.error(f"unknown picture(s): {', '.join(unknown)} (see --list)")
    if args.dark:  # a second process: the colour scheme can only be set before the theme loads
        home = isolate(dark=True)
        try:
            sample_pictures(Studio(args.out, args.width, {"main-window"}, home, dark=True))
        finally:
            shutil.rmtree(home, ignore_errors=True)
        return 0
    light = {n for n in args.names if n != "main-window-dark"} if args.names else set(ALL_SHOTS)
    home = isolate()
    try:
        studio = Studio(args.out, args.width, light, home)
        sample_pictures(studio)
        tutorial_pictures(studio)
    finally:
        shutil.rmtree(home, ignore_errors=True)
    print(f"{len(studio.written)} pictures in {args.out}")
    if not args.names or "main-window-dark" in args.names:
        command = [sys.executable, str(Path(__file__).resolve()), "--dark", "--out", str(args.out)]
        command += ["--width", str(args.width)]
        return subprocess.run(command, check=False).returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())
