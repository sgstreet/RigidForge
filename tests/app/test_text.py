"""UI text formatting (M2 task 5)."""

import math

from rigidforge.app.text import describe_face, mm
from rigidforge.importers.faces import FaceInfo, SurfaceKind


def test_describe_faces() -> None:
    cylinder = FaceInfo(
        3, SurfaceKind.CYLINDER, 1e-4, (0, 0, 0), (0.01, 0.0, 0.0), (0, 0, 1), 0.0035
    )
    assert describe_face(cylinder) == (
        "cylinder r 3.5 mm, axis (0.000, 0.000, 1.000) through (10.00, 0.00, 0.00) mm"
    )
    plane = FaceInfo(0, SurfaceKind.PLANE, 2e-4, (0, 0, 0), (0, 0, 0), (0, -1, 0))
    assert describe_face(plane) == "plane, normal (0.000, -1.000, 0.000), area 200 mm²"
    cone = FaceInfo(
        1, SurfaceKind.CONE, 1e-4, (0, 0, 0), (0, 0, 0), (0, 0, 1), 0.002, None, math.radians(45)
    )
    assert "half-angle 45°" in describe_face(cone)
    other = FaceInfo(2, SurfaceKind.OTHER, 1e-6, (0, 0, 0), detail="BSplineSurface")
    assert describe_face(other) == "BSplineSurface surface, area 1 mm²"
    assert mm(0.0435) == "43.5 mm"


# -- import failures and empty states (M2 task 15) ---------------------------------------


def test_import_failure_explains_common_step_errors() -> None:
    from rigidforge.app.text import import_failure

    path = "/cad/leg.step"
    unreadable = import_failure(path, f"StepImportError: could not read STEP file: {path}")
    assert unreadable.startswith("leg.step is not a STEP file that RigidForge can read.")
    assert "/cad/" not in unreadable  # the path is shortened to the file name
    assert "ends in" not in unreadable  # named as STEP, so no extension hint
    unit = import_failure(path, f"StepImportError: {path}: the file declares no length unit")
    assert "length unit" in unit and "millimetres or metres" in unit
    assert "Details: the file declares no length unit" in unit
    assert "no geometry" in import_failure(path, "StepImportError: x: the file contains no shapes")
    assert "mirror the part in RigidForge" in import_failure(
        path, "StepImportError: x: instance a/b is not rigid"
    )
    crashed = import_failure(path, "WorkerCrashed: the worker process died")
    assert "stopped unexpectedly" in crashed
    assert "could not be opened" in import_failure(path, f"StepImportError: no such file: {path}")
    assert "Something went wrong" in import_failure(path, "ValueError: boom")
    assert "Details: boom" in import_failure(path, "boom")  # no exception type


def test_import_failure_hints_at_the_extension() -> None:
    from rigidforge.app.text import import_failure

    text = import_failure("/m/part.STL", "StepImportError: could not read STEP file: /m/part.STL")
    assert "RigidForge imports STEP files (.step or .stp); this file ends in .stl." in text
    assert "has no extension" in import_failure("/m/part", "StepImportError: could not read")
    assert "ends in" not in import_failure("/m/part.STP", "StepImportError: could not read")


def test_geometry_failures_lists_each_file() -> None:
    from rigidforge.app.text import geometry_failures

    one = geometry_failures([("leg-1a2b.step", "StepImportError: could not read STEP file")])
    assert one.startswith("The geometry of this file could not be loaded:")
    assert "• leg-1a2b.step: could not read STEP file" in one
    two = geometry_failures([("a.step", "x: y"), ("b.step", "WorkerCrashed: died")])
    assert "of 2 files" in two and "• b.step: died" in two


def test_cad_material_text() -> None:
    from rigidforge.app.text import cad_material_text
    from rigidforge.importers.step import CadMaterial

    assert cad_material_text(CadMaterial("PET Plastic", 1541.0)) == "PET Plastic, 1541 kg/m³"
    assert cad_material_text(CadMaterial("Mystery", None)) == "Mystery (no density)"
