"""The tutorial (``doc/tutorial.md``) step by step through the main window (issue #10).

    uv run python scripts/tutorial_leg.py OUT_DIR

builds the hexapod leg from the four link STEP files the way the tutorial tells a reader to,
saves it to ``OUT_DIR/hexapod-leg-tutorial.rforge`` and exports all four formats to
``OUT_DIR/export``. ``tests/ui/test_tutorial.py`` runs the same steps and checks that the
result matches the shipped sample, so the tutorial's values stay right; ``scripts/screenshots.py``
runs them to take the tutorial's pictures. Each step is a function named after the tutorial's
section, and every edit goes through the widgets or the actions a reader uses.

The window must not be offscreen for the pictures, but the steps themselves work anywhere.
"""

from __future__ import annotations

import math
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID

from PySide6.QtWidgets import QApplication, QComboBox, QDoubleSpinBox, QGroupBox

from rigidforge.core.model import JointType
from rigidforge.ui.joint_dialog import JointDialog
from rigidforge.ui.main_window import MainWindow
from rigidforge.viewport.widget import OriginPick, Pick

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests" / "data" / "hexapod-leg"

LINK_FILES = {
    "base": "test-leg-link",
    "coxa": "coxa-link",
    "femur": "femur-link",
    "tibia": "tibia-link",
}
"""Each link of the leg and the STEP file it comes from: a frame pair, the horns of the
joint before it, and the servo for the joint after it (the base: the test stand and the
coxa servo)."""

JOINTS = (("base", "coxa"), ("coxa", "femur"), ("femur", "tibia"))
"""Parent and child link of each joint; the joint is named after the child."""

LIMITS_DEG = {"coxa": (-90.0, 90.0), "femur": (-90.0, 90.0), "tibia": (-90.0, 150.0)}
EFFORT = 0.52
"""N·m: the XL330-M288's stall torque at 5 V."""
VELOCITY = 10.79
"""rad/s: its no-load speed at 5 V (103 rev/min)."""

PRINTED = ("PETG 25 % infill", 317.5)
"""The frames and the foot: PETG (1270 kg/m³) printed at 25 % infill."""
PRINTED_PARTS = ("test-fixture-frame", "coxa-frame", "femur-frame", "tibia-frame", "foot")
SERVO_ASSEMBLIES = ("coxa-servo:1", "xl330-servo:1")
"""The tree node of each servo's 16 parts (the base's is named differently)."""
DRIVE_HORN = "XL330_DC15_A01_HORN"
"""Massless too: the servo's datasheet mass includes its drive horn."""
MATERIAL_PARTS = {
    "Steel": (
        "XL330_DC15_A01_IDLE_CAP",
        "XL330_BTS2_M2_6X8",
        "94387A512-M2-4-JIS-Steel-PHS",
        "94387A514-M2-6-JIS-Steel-PHS",
        "94387A515-M2-8-JIS-Steel-PHS",
    ),
    "Stainless steel 304": (
        "92095A106-M2-20-18-8-Stainless-Button-Hex",
        "91828A111-18-8 SS-Hex-Nut",
    ),
    "Brass": ("94459A110-M2-Insert-Brass",),
}
IDLE_HORN = ("XL330l_DC15_A01_HORN_IDLE2", 1200.0)
"""The idle horn: engineering plastic, a typed density."""
SHAFT = ("tiba-shaft", 1.137)
"""The carbon-fibre shaft, weighed (g)."""

SERVO_CASE = "XL330_DC15_A01_CASE_M"
SERVO_OVERRIDE = {
    "mass": 18.0,
    "com": (-9.240, 0.291, 1.378),
    "ixx": 1271.14,
    "iyy": 2555.53,
    "izz": 2271.26,
    "ixy": 20.25,
    "ixz": -229.80,
    "iyz": 11.08,
}
"""The XL330-M288 datasheet values (ROBOTIS) in the servo case's frame: g, mm and g·mm².
``rigidforge.testing.hexapod_leg.servo_override`` derives them for the sample."""
SERVO_SOURCE = "ROBOTIS XL330-M288 datasheet"

SERVO_VIEW = {"base": (0, 0, 1), "coxa": (0, -1, 0), "femur": (0, -1, 0)}
"""The view cube region each parent link's servo case top looks to: Top, Front, Front."""
HORN_VIEW = {"coxa": (0, 0, 1), "femur": (0, 1, 0), "tibia": (0, 1, 0)}
"""The same for each child link's horn inner face: Top, Back, Back."""

HORN_FACE = 20
"""The drive horn's inner flat face, which sits on the servo case."""
CASE_TOP_FACE = 1
"""The servo case's flat top around the output spline (``XL330_DC15_A01_CASE_F``)."""

Wait = Callable[[Callable[[], bool]], None]
Shot = Callable[[str], None]


def wait_until(condition: Callable[[], bool], timeout: float = 300.0) -> None:
    """Run the event loop until ``condition`` holds (imports and exports run in workers)."""
    started = time.monotonic()
    while not condition():
        if time.monotonic() - started > timeout:
            raise TimeoutError("the window did not finish in time")
        QApplication.processEvents()
        time.sleep(0.01)


@dataclass
class Tutorial:
    """The window and what the steps made, by name."""

    window: MainWindow
    data: Path = DATA
    project: Path | None = None
    """Where step 1 saves the project (a path without the ``.rforge`` suffix), or ``None``."""
    wait: Wait = wait_until
    shot: Shot = lambda _name: None
    """Called at each picture the tutorial shows, with its name (``scripts/screenshots.py``)."""
    links: dict[str, UUID] = field(default_factory=dict[str, UUID])
    origins: dict[str, UUID] = field(default_factory=dict[str, UUID])
    joints: dict[str, UUID] = field(default_factory=dict[str, UUID])

    # -- helpers -------------------------------------------------------------------------

    def parts_named(self, name: str) -> list[UUID]:
        return [p.id for p in self.window.document.model.parts if p.name == name]

    def part_in(self, link: str, name: str) -> UUID:
        doc = self.window.document
        return next(p.id for p in doc.parts_of_link(self.links[link]) if p.name == name)

    def field[T](self, key: str, kind: type[T]) -> T:
        widget = self.window.properties.fields[key]
        assert isinstance(widget, kind), (key, widget)
        return widget

    def set_source(self, part_ids: list[UUID], label: str) -> None:
        """Select parts and choose a mass source in Properties."""
        self.window.selection.set(set(part_ids))
        self.field("mass_source", QComboBox).setCurrentText(label)

    def face_pick(self, part_id: UUID, face: int) -> Pick:
        info = self.window.document.faces_world(part_id)[face]
        return Pick(part_id, info.index, info.centroid)

    # -- 1. import ------------------------------------------------------------------------

    def import_files(self) -> None:
        window = self.window
        for stem in LINK_FILES.values():
            window.import_step(self.data / f"{stem}.step")
        self.wait(lambda: len({p.source.asset for p in window.document.model.parts}) == 4)
        self.wait(lambda: not window.worker.active_jobs())
        self.shot("imported")
        if self.project is not None:  # Ctrl+S: computed collision shapes are kept beside it
            assert window.files.save_as(self.project)

    # -- 2. links -------------------------------------------------------------------------

    def make_links(self) -> None:
        window = self.window
        for name, stem in LINK_FILES.items():
            parts = {
                p.id for p in window.document.model.parts if p.source.asset.startswith(f"{stem}-")
            }
            window.selection.set(parts)
            link = window.edit_actions.do_make_link()
            assert link is not None
            window.edit_actions.do_rename(name)
            self.links[name] = link
        self.shot("links")

    # -- 3. mass --------------------------------------------------------------------------

    def give_mass(self) -> None:
        window = self.window
        doc = window.document
        dialog = window.open_materials()
        material = dialog.add()
        name, density = PRINTED
        dialog._apply("Rename material", material, name=name)  # pyright: ignore[reportPrivateUsage]
        dialog._apply("Set density", material, density=density)  # pyright: ignore[reportPrivateUsage]
        dialog.table.setCurrentCell(dialog.table.rowCount() - 1, 0)  # ends Add's name editor
        dialog.resize(700, 540)
        self.shot("materials")
        dialog.close()

        self.set_source([i for n in PRINTED_PARTS for i in self.parts_named(n)], "Material")
        self.choose_material(f"{name} ({density:g} kg/m³)")
        for material_name, names in MATERIAL_PARTS.items():
            self.set_source([i for n in names for i in self.parts_named(n)], "Material")
            self.choose_material(material_name, prefix=True)
        servos = [
            p.id
            for p in doc.model.parts
            if p.source.assembly_path and p.source.assembly_path[0] in SERVO_ASSEMBLIES
        ]
        self.set_source(servos + self.parts_named(DRIVE_HORN), "Massless")
        idle, idle_density = IDLE_HORN
        self.set_source(self.parts_named(idle), "Density (typed)")
        self.field("density", QDoubleSpinBox).setValue(idle_density)
        shaft, grams = SHAFT
        self.set_source(self.parts_named(shaft), "Measured mass")
        self.field("measured_mass", QDoubleSpinBox).setValue(grams)

        cases = self.parts_named(SERVO_CASE)
        for index, case in enumerate(cases):
            window.selection.set({case})
            self.field("override", QGroupBox).setChecked(True)
            values = SERVO_OVERRIDE
            self.field("override.mass", QDoubleSpinBox).setValue(values["mass"])  # type: ignore[arg-type]
            for axis, value in zip("xyz", values["com"], strict=True):  # type: ignore[arg-type]
                self.field(f"override.com.{axis}", QDoubleSpinBox).setValue(value)
            for key in ("ixx", "iyy", "izz", "ixy", "ixz", "iyz"):
                self.field(f"override.{key}", QDoubleSpinBox).setValue(values[key])  # type: ignore[arg-type]
            source = self.window.properties.fields["override.source"]
            source.setText(SERVO_SOURCE)  # type: ignore[attr-defined]
            source.editingFinished.emit()  # type: ignore[attr-defined]
            if index == len(cases) - 1:
                window.properties.ensureWidgetVisible(self.field("override", QGroupBox))
                self.shot("override")
        window.selection.set({self.links["femur"]})
        window.docks["physics"].raise_()
        self.shot("physics")
        window.docks["properties"].raise_()
        assert doc.model.parts  # every part now has a mass source

    def choose_material(self, text: str, prefix: bool = False) -> None:
        combo = self.field("material", QComboBox)
        for index in range(combo.count()):
            item = combo.itemText(index)
            if item == text or (prefix and item.startswith(f"{text} (")):
                combo.setCurrentIndex(index)
                return
        raise LookupError(
            f"no material {text!r} in {[combo.itemText(i) for i in range(combo.count())]}"
        )

    # -- 4. joint origins and joints ------------------------------------------------------

    def add_joint_origins(self) -> None:
        """On each joint's parent, one on the servo case's flat top (it snaps to the output
        spline's axis); on its child, one on the drive horn's flat inner face (it snaps to
        the bore). Each is placed with only its own link showing, the frame halves hidden
        and the camera on the side the face looks to."""
        window = self.window
        for parent, child in JOINTS:
            for link, part, face, view, name in (
                (
                    parent,
                    "XL330_DC15_A01_CASE_F",
                    CASE_TOP_FACE,
                    SERVO_VIEW[parent],
                    f"{child}_servo",
                ),
                (child, "XL330_DC15_A01_HORN", HORN_FACE, HORN_VIEW[child], f"{child}_horn"),
            ):
                self.isolate(link, hide=lambda n: n.endswith("-frame"))
                window.viewport.reset_camera()
                window.viewport.look_from(view)
                window.start_joint_origin("face")
                window._on_viewport_clicked(  # pyright: ignore[reportPrivateUsage]
                    self.face_pick(self.part_in(link, part), face), False
                )
                (origin,) = window.selection.ids
                window.edit_actions.do_rename(name)
                self.origins[name] = origin
                self.shot(f"origin_{name}")
                self.end_isolation()
        window.joint_origins_action.setChecked(True)
        self.shot("joint_origins")

    def isolate(self, link: str, hide: Callable[[str], bool]) -> None:
        """Show only ``link`` (Shift+H), minus its parts whose names ``hide`` picks (H)."""
        window = self.window
        window.selection.set({self.links[link]})
        window.isolate_selected()
        parts = window.document.parts_of_link(self.links[link])
        window.selection.set({p.id for p in parts if hide(p.name)})
        window.hide_selected()
        window.selection.set(set())

    def end_isolation(self) -> None:
        """Shift+H again, then Show All (Ctrl+Shift+H)."""
        self.window.toggle_isolate()
        self.window.unhide_action.trigger()

    def add_joints(self) -> None:
        """Ctrl+J, the parent's servo origin, the child's horn origin, then the dialog."""
        window = self.window

        def fill(dialog: JointDialog) -> int:
            """Stands in for the modal dialog's ``exec``: fill it in, show it to ``shot``,
            and press OK."""
            child = dialog.name_edit.text().removesuffix("_joint")
            lower, upper = LIMITS_DEG[child]
            dialog.show()
            dialog.type_box.setCurrentIndex(dialog.type_box.findData(JointType.REVOLUTE))
            dialog.lower_spin.setValue(lower)
            dialog.upper_spin.setValue(upper)
            dialog.effort.setValue(EFFORT)
            dialog.velocity.setValue(VELOCITY)
            QApplication.processEvents()
            self.shot(f"joint_dialog_{child}")
            dialog.hide()
            return int(JointDialog.DialogCode.Accepted)

        original = JointDialog.exec
        JointDialog.exec = fill  # type: ignore[method-assign,assignment]
        try:
            for _parent, child in JOINTS:
                window.start_joint()
                window._on_viewport_clicked(OriginPick(self.origins[f"{child}_servo"]), False)  # pyright: ignore[reportPrivateUsage]
                window._on_viewport_clicked(OriginPick(self.origins[f"{child}_horn"]), False)  # pyright: ignore[reportPrivateUsage]
                joint = next(j for j in window.document.model.joints if j.name == f"{child}_joint")
                self.joints[child] = joint.id
        finally:
            JointDialog.exec = original  # type: ignore[method-assign]
        window.selection.set(set())
        self.shot("joints")

    # -- 5. pose and check ----------------------------------------------------------------

    def pose(self, degrees: dict[str, float] | None = None) -> None:
        """Move the joint sliders (the Joints tab)."""
        angles = degrees or {"coxa": 20.0, "femur": -30.0, "tibia": 60.0}
        window = self.window
        window.docks["joints"].raise_()
        window.document.set_joint_positions(
            {self.joints[k]: math.radians(v) for k, v in angles.items()}
        )
        self.shot("pose")
        window.document.set_joint_positions({})
        window.docks["properties"].raise_()

    # -- 6. collision shapes and export ---------------------------------------------------

    def collision_shapes(self) -> None:
        """Compute every part's convex hull (the default shape) and show them."""
        window = self.window
        window.selection.set(set())
        window.collisions.compute([p.id for p in window.document.model.parts])
        self.wait(lambda: window.collisions.job is None)
        window.collision_action.setChecked(True)
        self.shot("collision")
        window.collision_action.setChecked(False)

    def export(self, out: Path) -> None:
        from rigidforge.ui.export_dialog import ExportSettings

        window = self.window
        window.choose_export_settings = (  # type: ignore[method-assign]
            lambda settings, issues, blocked: ExportSettings(
                out, ("urdf", "mjcf", "sdf", "usd"), True, "dae_link", "medium"
            )
        )
        window.exporter.open_dialog()
        self.wait(lambda: window.exporter.job is None)

    def build(self) -> None:
        """Steps 1 to 6 of the tutorial up to the export."""
        self.import_files()
        self.make_links()
        self.give_mass()
        self.add_joint_origins()
        self.add_joints()
        self.collision_shapes()


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: python scripts/tutorial_leg.py OUT_DIR")
    out = Path(sys.argv[1]).resolve()
    app = QApplication([])
    MainWindow.ask = lambda self, title, text, choices: choices[-1]  # type: ignore[method-assign]
    window = MainWindow()
    window.show()
    tutorial = Tutorial(window, project=out / "hexapod-leg-tutorial")
    tutorial.build()
    tutorial.export(out / "export")
    window.close()
    del app


if __name__ == "__main__":
    main()
