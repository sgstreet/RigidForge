"""The material library's presets (M2 task 20).

New projects made in the GUI, and projects migrated from schema 5, start with these. Each
preset has a fixed id (a UUID5 of its name), so migrating the same file twice gives the
same project. Densities are of the solid material: a 3D-printed part with partial infill
weighs less, so set its own value (or measure it).
"""

from uuid import UUID, uuid5

from rigidforge.core.model import Material

__all__ = ["PRESETS", "preset_id", "preset_materials"]

_NAMESPACE = UUID("8f4c2d0e-6a7b-4c3d-9e1f-2a5b7c9d0e1f")
_PRINTED = "Solid; a 3D print with partial infill is lighter"

PRESETS: tuple[tuple[str, float, str], ...] = (
    ("PLA", 1240.0, _PRINTED),
    ("PETG", 1270.0, _PRINTED),
    ("ABS", 1040.0, _PRINTED),
    ("Nylon PA12", 1010.0, _PRINTED),
    ("Aluminium 6061", 2700.0, ""),
    ("Steel", 7850.0, ""),
    ("Stainless steel 304", 8000.0, ""),
    ("Brass", 8500.0, ""),
    (
        "Carbon fibre (CFRP)",
        1600.0,
        "Solid laminate; a tube's density over its outer volume is lower",
    ),
)
"""(name, density in kg/m³, note)."""


def preset_id(name: str) -> UUID:
    return uuid5(_NAMESPACE, name)


def preset_materials() -> list[Material]:
    """Fresh copies of the presets, in a fixed order."""
    return [
        Material(id=preset_id(name), name=name, density=density, note=note)
        for name, density, note in PRESETS
    ]
