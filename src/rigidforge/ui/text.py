"""Human-readable text for the UI. Model values are SI; the UI shows millimetres and degrees."""

import math

from rigidforge.importers.faces import FaceInfo, SurfaceKind
from rigidforge.importers.step import CadMaterial

MM = 1000.0


def mm(value: float) -> str:
    return f"{value * MM:.3g} mm" if abs(value * MM) < 1000 else f"{value * MM:.4g} mm"


def point_mm(p: tuple[float, float, float]) -> str:
    return "(" + ", ".join(f"{v * MM:.2f}" for v in p) + ") mm"


def direction(d: tuple[float, float, float]) -> str:
    return "(" + ", ".join(f"{v:.3f}" for v in d) + ")"


def describe_face(info: FaceInfo) -> str:
    """For example ``"cylinder r 3.5 mm, axis (0.000, 0.000, 1.000) through (...) mm"``."""
    area = f"area {info.area * MM * MM:.4g} mm²"
    if info.kind == SurfaceKind.PLANE and info.direction is not None:
        return f"plane, normal {direction(info.direction)}, {area}"
    if info.kind in (SurfaceKind.CYLINDER, SurfaceKind.CONE, SurfaceKind.TORUS):
        assert info.direction is not None and info.origin is not None
        head = f"{info.kind.value} r {mm(info.radius or 0.0)}"
        if info.kind == SurfaceKind.CONE and info.half_angle is not None:
            head += f", half-angle {math.degrees(info.half_angle):.3g}°"
        if info.kind == SurfaceKind.TORUS and info.minor_radius is not None:
            head += f", minor r {mm(info.minor_radius)}"
        return f"{head}, axis {direction(info.direction)} through {point_mm(info.origin)}"
    if info.kind == SurfaceKind.SPHERE and info.origin is not None:
        return f"sphere r {mm(info.radius or 0.0)}, centre {point_mm(info.origin)}"
    return f"{info.detail or 'other'} surface, {area}"


# -- import errors (M2 task 15) ----------------------------------------

STEP_SUFFIXES = (".step", ".stp")

_UNIT_HELP = (
    "does not say clearly which length unit it uses, so its sizes cannot be trusted. "
    "Export it again from your CAD tool with the unit set to millimetres or metres."
)


def _reason(name: str, kind: str, detail: str) -> str:
    low = detail.lower()
    if kind == "WorkerCrashed":
        return (
            f"The import stopped unexpectedly while reading {name}. The file may be damaged, "
            "or too large for the memory available."
        )
    if kind in ("FileNotFoundError", "IsADirectoryError", "PermissionError", "OSError"):
        return f"{name} could not be opened. Check that it still exists and that you can read it."
    if kind != "StepImportError":
        return f"Something went wrong while importing {name}."
    if low.startswith("no such file"):
        return f"{name} could not be opened. Check that it still exists and that you can read it."
    if "could not read step file" in low:
        return f"{name} is not a STEP file that RigidForge can read."
    if "length unit" in low:
        return f"{name} {_UNIT_HELP}"
    if "contains no shapes" in low:
        return f"{name} contains no geometry to import."
    if "is not rigid" in low:
        return (
            f"{name} places a part with a scale, shear or mirror. RigidForge imports rigid "
            "placements only; mirror the part in RigidForge instead."
        )
    return f"RigidForge could not import the geometry in {name}."


def import_failure(path: str, message: str) -> str:
    """The text of the Import Failed dialog for a worker's failure ``message``
    (``"<ExceptionType>: <detail>"``): what went wrong in plain words, a hint when the file
    is not named as a STEP file, and the technical details."""
    kind, _, detail = message.partition(": ")
    if not detail:
        kind, detail = "", message
    name = path.rsplit("/", 1)[-1]
    lines = [_reason(name, kind, detail)]
    suffix = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if suffix not in STEP_SUFFIXES:
        named = f"this file ends in {suffix}" if suffix else "this file has no extension"
        lines.append(f"RigidForge imports STEP files (.step or .stp); {named}.")
    shown = detail.replace(f"{path}: ", "").replace(path, name)
    lines.append(f"Details: {shown}")
    return "\n\n".join(lines)


def geometry_failures(failures: list[tuple[str, str]]) -> str:
    """The text shown after opening a project when some of its source files would not
    load: ``failures`` is ``(asset, worker message)`` pairs."""
    head = (
        "The geometry of this file could not be loaded:"
        if len(failures) == 1
        else f"The geometry of {len(failures)} files could not be loaded:"
    )
    rows = [f"• {asset}: {message.partition(': ')[2] or message}" for asset, message in failures]
    tail = (
        "Their parts stay in the project but are not drawn, and their mass properties are "
        "missing until the files load. Check the files in the project's assets folder."
    )
    return "\n\n".join([head, "\n".join(rows), tail])


def cad_material_text(material: CadMaterial) -> str:
    """``PET Plastic, 1541 kg/m³`` (or the name alone when the file gives no density)."""
    if material.density is None:
        return f"{material.name} (no density)"
    return f"{material.name}, {material.density:g} kg/m³"
