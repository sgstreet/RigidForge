"""The user's application settings, kept between sessions (Edit > Settings; headless
since M2 task 27).

``Settings`` holds them; ``load_settings`` and ``save_settings`` read and write them through
a ``SettingsStore``: ``QSettings`` in the Qt GUI (an INI file in the user's config
directory, ``~/.config/RigidForge/rigidforge.ini`` on Linux; ``ui/settings.py``), or
a ``JsonSettingsStore`` for front ends without Qt. They belong to the user, not to a
project: nothing here goes to ``project.json`` or ``workspace.json``.

Unknown or bad stored values fall back to the defaults, so a hand-edited or older file
never stops the app from starting. A store may hand back strings for every value (an INI
file does), so each reader accepts those too.
"""

import contextlib
import json
import os
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Protocol, cast

from rigidforge.app.joints import JointDefaults
from rigidforge.app.mass_view import DEFAULT_DENSITY
from rigidforge.app.theme import (
    JOINT_GLYPHS,
    PROJECTIONS,
    ROTATE_STYLES,
    SELECTION_STYLES,
    Rgb,
    ViewOptions,
)
from rigidforge.core.project import atomic_write_bytes

MESH_FORMATS = {
    "stl": "STL, one file per part",
    "dae": "COLLADA, one file per part (with colours)",
    "dae_link": "COLLADA, one file per link (with colours)",
}
"""URDF visual mesh choices for export."""
MESH_DETAIL_LABELS = {
    "fine": "Fine (as in the viewport)",
    "medium": "Medium (about half the triangles)",
    "coarse": "Coarse (about a quarter)",
}
"""Labels for ``pipeline.MESH_DETAILS``; fewer triangles load faster in simulators."""


class SettingsStore(Protocol):
    """Key-value storage for settings, as ``QSettings`` offers it."""

    def value(self, key: str, /) -> object: ...
    def setValue(self, key: str, value: object, /) -> None: ...
    def remove(self, key: str, /) -> None: ...
    def sync(self) -> None: ...


class JsonSettingsStore:
    """A ``SettingsStore`` in a JSON file, for front ends without Qt. ``sync`` writes it
    (atomically); a missing or unreadable file reads as empty."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._values: dict[str, object] = {}
        with contextlib.suppress(OSError, ValueError):
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                self._values = cast(dict[str, object], loaded)

    def value(self, key: str, /) -> object:
        return self._values.get(key)

    def setValue(self, key: str, value: object, /) -> None:
        self._values[key] = list(cast(Any, value)) if isinstance(value, tuple) else value

    def remove(self, key: str, /) -> None:
        self._values.pop(key, None)

    def sync(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(self._values, indent=2, sort_keys=True) + "\n"
        atomic_write_bytes(self.path, text.encode("utf-8"))


ORGANISATION = "RigidForge"
APPLICATION = "rigidforge"
AUTOSAVE_SECONDS = 30
"""The default recovery autosave interval."""
MAX_AUTOSAVE_SECONDS = 600

MAX_WORKERS = max(os.cpu_count() or 1, 1)
RECENT_COUNT = 10
MAX_RECENT = 30
RECENT_KEY = "recent/projects"
PROJECTION_LABELS = {
    "ortho_faces": "Perspective, orthographic on cube faces",
    "perspective": "Perspective",
    "orthographic": "Orthographic",
}
ROTATE_STYLE_LABELS = {
    "trackball": "Trackball (tumble freely)",
    "turntable": "Turntable (keep the vertical upright)",
}
LOOK_LABELS = {
    "gnome": "GNOME-like (rounded, flat, desktop accent)",
    "fusion": "Plain Qt (Fusion)",
}
"""The application look (M2 task 28); both follow the desktop's light/dark mode, accent
colour, font and icon theme."""
FONT_LABELS = {
    "desktop": "Desktop font",
    "custom": "Custom",
}
"""The interface font (2026-11-28, at the user's request): the desktop's own (through the XDG
desktop portal), or a family and size of the user's choosing."""
CUSTOM_FONT_FAMILY = "Sans Serif"
CUSTOM_FONT_SIZE = 9.0
"""Where a custom font starts: Qt's own default, compact beside GNOME's 11 pt (the font the
AppImage showed while it could not read the desktop's settings, which the user liked)."""
FONT_SIZE_RANGE = (6.0, 32.0)
SPLASH_SECONDS = 5.0
"""How long the splash screen stays up at least (user request, 2026-11-29)."""
SPLASH_RANGE = (0.0, 30.0)
JOINT_GLYPH_LABELS = {
    "frame_axis": "Frame and motion axis",
    "axis": "Motion axis only (frame when selected)",
}
SELECTION_STYLE_LABELS = {
    "tint_outline": "Tint and outline",
    "outline": "Outline only",
    "solid": "Solid colour",
}


@dataclass(frozen=True)
class Settings:
    view: ViewOptions = field(default_factory=ViewOptions)
    autosave_seconds: int = AUTOSAVE_SECONDS
    """How often unsaved edits go to the recovery file (0: never)."""
    export_mesh_detail: str = "medium"
    """The Export dialog's mesh detail for a project that has not exported yet."""
    export_urdf_visual_format: str = "dae_link"
    """The Export dialog's URDF visual meshes for a project that has not exported yet."""
    joints: JointDefaults = field(default_factory=JointDefaults)
    """Limits for a new joint, or one whose type changes."""
    density: float = DEFAULT_DENSITY
    """kg/m³ for a part switched to Density."""
    copy_matching_mass: bool = True
    """Parts put in a link take the mass settings of matching parts (same name and
    geometry) that have them (issue 15)."""
    workers: int = 0
    """Background worker processes (0: automatic, ``default_worker_count``)."""
    recent_count: int = RECENT_COUNT
    """How many projects File > Open Recent keeps (M2 task 23)."""
    look: str = "gnome"
    """The application look, a key of ``LOOK_LABELS`` (M2 task 28)."""
    font: str = "desktop"
    """The interface font, a key of ``FONT_LABELS``."""
    font_family: str = CUSTOM_FONT_FAMILY
    """The custom font's family (used when ``font`` is ``"custom"``)."""
    font_size: float = CUSTOM_FONT_SIZE
    """The custom font's size in points (used when ``font`` is ``"custom"``)."""
    splash: bool = True
    """Show the splash screen while the window builds (M4 task 7)."""
    splash_seconds: float = SPLASH_SECONDS
    """The least time the splash stays up; the window appears when it closes."""


def _bool(value: object, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.lower() in ("true", "false"):
        return value.lower() == "true"
    return default


def _float(value: object, default: float, low: float, high: float) -> float:
    try:
        number = float(cast(Any, value))
    except (TypeError, ValueError):
        return default
    return number if low <= number <= high else default


def _colour(value: object, default: Rgb) -> Rgb:
    """A ``#rrggbb`` (or ``#rgb``) colour as sRGB 0..1, as ``QColor`` reads it."""
    text = value.strip() if isinstance(value, str) else ""
    if len(text) == 4 and text.startswith("#"):
        text = "#" + "".join(ch * 2 for ch in text[1:])
    if len(text) != 7 or not text.startswith("#"):
        return default
    try:
        r, g, b = (int(text[i : i + 2], 16) for i in (1, 3, 5))
    except ValueError:
        return default
    return (r / 255, g / 255, b / 255)


def colour_name(colour: Rgb) -> str:
    """``#rrggbb`` for an sRGB 0..1 colour (rounded as ``QColor.fromRgbF(...).name()``)."""

    def byte(c: float) -> int:
        wide = int(min(max(c, 0.0), 1.0) * 65535 + 0.5)  # QColor keeps 16 bits a channel
        return (wide - (wide >> 8) + 0x80) >> 8  # and rounds them to 8 (qt_div_257)

    return "#" + "".join(f"{byte(c):02x}" for c in colour)


def _choice(value: object, choices: object, default: str) -> str:
    return value if isinstance(value, str) and value in cast(Any, choices) else default


def load_settings(store: SettingsStore) -> Settings:
    d = Settings()
    v = d.view
    view = ViewOptions(
        show_edges=_bool(store.value("view/show_edges"), v.show_edges),
        edge_width=_float(store.value("view/edge_width"), v.edge_width, 0.5, 5.0),
        headlight=_bool(store.value("view/headlight"), v.headlight),
        headlight_intensity=_float(
            store.value("view/headlight_intensity"), v.headlight_intensity, 0.0, 1.0
        ),
        selection_style=cast(
            Any, _choice(store.value("view/selection_style"), SELECTION_STYLES, "tint_outline")
        ),
        selection_colour=_colour(store.value("view/selection_colour"), v.selection_colour),
        tint=_float(store.value("view/tint"), v.tint, 0.0, 1.0),
        projection=cast(Any, _projection(store, v.projection)),
        rotate_style=cast(
            Any, _choice(store.value("view/rotate_style"), ROTATE_STYLES, v.rotate_style)
        ),
        joint_glyph=cast(
            Any, _choice(store.value("view/joint_glyph"), JOINT_GLYPHS, v.joint_glyph)
        ),
    )
    j = d.joints
    revolute = _range(store, "joints/revolute", j.revolute_deg, 360.0)
    prismatic = _range(store, "joints/prismatic", j.prismatic_mm, 10_000.0)
    joints = JointDefaults(
        revolute_deg=revolute,
        prismatic_mm=prismatic,
        effort=_float(store.value("joints/effort"), j.effort, 0.0, 1e6),
        velocity=_float(store.value("joints/velocity"), j.velocity, 0.0, 1e6),
    )
    autosave = _float(store.value("autosave_seconds"), d.autosave_seconds, 0, MAX_AUTOSAVE_SECONDS)
    return Settings(
        view=view,
        autosave_seconds=int(autosave),
        export_mesh_detail=_choice(
            store.value("export/mesh_detail"), MESH_DETAIL_LABELS, d.export_mesh_detail
        ),
        export_urdf_visual_format=_choice(
            store.value("export/urdf_visual_format"), MESH_FORMATS, d.export_urdf_visual_format
        ),
        joints=joints,
        density=_float(store.value("density"), d.density, 1.0, 30_000.0),
        copy_matching_mass=_bool(store.value("copy_matching_mass"), d.copy_matching_mass),
        workers=int(_float(store.value("workers"), d.workers, 0, MAX_WORKERS)),
        recent_count=int(_float(store.value("recent_count"), d.recent_count, 1, MAX_RECENT)),
        look=_choice(store.value("look"), LOOK_LABELS, d.look),
        font=_choice(store.value("font"), FONT_LABELS, d.font),
        font_family=_family(store.value("font_family"), d.font_family),
        font_size=_float(store.value("font_size"), d.font_size, *FONT_SIZE_RANGE),
        splash=_bool(store.value("splash"), d.splash),
        splash_seconds=_float(store.value("splash_seconds"), d.splash_seconds, *SPLASH_RANGE),
    )


def _family(value: object, default: str) -> str:
    text = value.strip() if isinstance(value, str) else ""
    return text if 0 < len(text) <= 200 else default


def _projection(store: SettingsStore, default: str) -> str:
    """The stored projection; settings from before 2026-11-26 had only an orthographic
    tick (``view/parallel_projection``), which still means orthographic."""
    stored = store.value("view/projection")
    if isinstance(stored, str) and stored in PROJECTIONS:
        return stored
    if _bool(store.value("view/parallel_projection"), False):
        return "orthographic"
    return default


def _range(
    store: SettingsStore, key: str, default: tuple[float, float], limit: float
) -> tuple[float, float]:
    lower = _float(store.value(f"{key}_lower"), default[0], -limit, limit)
    upper = _float(store.value(f"{key}_upper"), default[1], -limit, limit)
    return (lower, upper) if lower <= upper else default


def save_settings(settings: Settings, store: SettingsStore) -> None:
    for f in fields(ViewOptions):
        value = getattr(settings.view, f.name)
        store.setValue(
            f"view/{f.name}", colour_name(value) if f.name == "selection_colour" else value
        )
    store.setValue("autosave_seconds", settings.autosave_seconds)
    store.setValue("export/mesh_detail", settings.export_mesh_detail)
    store.setValue("export/urdf_visual_format", settings.export_urdf_visual_format)
    joints = settings.joints
    for name, (lower, upper) in (
        ("revolute", joints.revolute_deg),
        ("prismatic", joints.prismatic_mm),
    ):
        store.setValue(f"joints/{name}_lower", lower)
        store.setValue(f"joints/{name}_upper", upper)
    store.setValue("joints/effort", joints.effort)
    store.setValue("joints/velocity", joints.velocity)
    store.setValue("density", settings.density)
    store.setValue("copy_matching_mass", settings.copy_matching_mass)
    store.setValue("workers", settings.workers)
    store.setValue("recent_count", settings.recent_count)
    store.setValue("look", settings.look)
    store.setValue("font", settings.font)
    store.setValue("font_family", settings.font_family)
    store.setValue("font_size", settings.font_size)
    store.setValue("splash", settings.splash)
    store.setValue("splash_seconds", settings.splash_seconds)
    store.sync()


# -- recent projects (File > Open Recent, M2 task 23) ----------------------------------------


def recent_projects(store: SettingsStore) -> list[Path]:
    """Projects most recently opened or saved, newest first (they may no longer exist)."""
    value = store.value(RECENT_KEY)
    items: list[Any] = (
        [value]
        if isinstance(value, str)
        else cast(list[Any], value)
        if isinstance(value, list)
        else []
    )
    return [Path(str(item)) for item in items if str(item)]


def add_recent(path: Path, limit: int, store: SettingsStore) -> list[Path]:
    """Put ``path`` first in the list, dropping an older entry for it and anything past
    ``limit``. Returns the new list."""
    path = path.resolve()
    paths = [path, *(p for p in recent_projects(store) if p != path)][: max(limit, 1)]
    store.setValue(RECENT_KEY, [str(p) for p in paths])
    store.sync()
    return paths


def remove_recent(path: Path, store: SettingsStore) -> None:
    store.setValue(RECENT_KEY, [str(p) for p in recent_projects(store) if p != path])
    store.sync()


def clear_recent(store: SettingsStore) -> None:
    store.remove(RECENT_KEY)
    store.sync()
