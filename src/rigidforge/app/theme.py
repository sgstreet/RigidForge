"""Viewport colours and view options, shared by every front end (no Qt or VTK import)."""

from dataclasses import dataclass
from typing import Literal

VIEWPORT_TOP = "#5b6b7f"
"""Background gradient, top colour."""
VIEWPORT_BOTTOM = "#1f252d"
"""Background gradient, bottom colour."""
DEFAULT_PART_COLOUR = (0.72, 0.75, 0.79)
"""sRGB 0..1, for parts whose file gives no colour."""
HINT_TEXT_COLOUR = (1.0, 1.0, 1.0)
SELECTED_COLOUR = (0.1, 0.85, 1.0)
"""sRGB 0..1, the outline (silhouette and face edges) of selected parts, which are also
tinted toward it (``selected_tint``). Cyan stays distinct from red, orange and black parts."""
SELECTED_TINT = 0.45
"""How far a selected part's colour moves toward ``SELECTED_COLOUR`` (0 none, 1 all)."""
SELECTED_MARKER_COLOUR = (1.0, 0.62, 0.11)
"""sRGB 0..1, selected joint and link origins (spheres and triads), orange so they stand out
from the teal joint origin spheres."""
FACE_COLOUR = (0.55, 1.0, 0.3)
"""sRGB 0..1, overlay on the picked face (lime, distinct from the selection cyan)."""
AXIS_COLOUR = (1.0, 0.95, 0.35)
"""sRGB 0..1, axis line or normal arrow of the picked face."""
JOINT_AXIS_COLOUR = (1.0, 1.0, 1.0)
"""sRGB 0..1, the motion axis of a joint."""
JOINT_ORIGIN_COLOUR = (0.2, 0.78, 0.72)
"""sRGB 0..1, joint origin spheres (selected ones use SELECTED_MARKER_COLOUR)."""
LINK_ORIGIN_COLOUR = (0.88, 0.88, 0.92)
"""sRGB 0..1, the sphere at a link's origin (shown with View > Show Link Origins)."""
HOVER_EDGE_COLOUR = FACE_COLOUR
"""sRGB 0..1, the outline of the face under the cursor while placing a joint origin or joint."""
SNAP_POINT_COLOUR = (1.0, 1.0, 1.0)
"""sRGB 0..1, snap point dots on the face under the cursor."""
SNAP_ACTIVE_COLOUR = AXIS_COLOUR
"""sRGB 0..1, the snap point a click would use."""
MASS_COM_COLOUR = (0.95, 0.3, 0.85)
COLLISION_COLOUR = (1.0, 0.55, 0.1)
LOOP_COLOUR = (0.95, 0.35, 0.95)
"""Loop constraints (M3 task 8): a line between the two frames."""
"""Collision hulls and pieces (View > Show Collision Shapes, M3 task 4), drawn see-through."""
COLLISION_OPACITY = 0.35
"""sRGB 0..1, a link's centre of mass marker (View > Show Mass Properties)."""
MASS_ELLIPSOID_COLOUR = (0.95, 0.45, 0.88)
"""sRGB 0..1, a link's inertia ellipsoid (translucent)."""
JOINT_LENGTH_COLOUR = (0.45, 0.7, 1.0)
"""sRGB 0..1, the lines between joint frames and their length labels (View > Show Joint
Lengths, issue 17)."""
EDGE_WIDTH = 1.0
"""Pixels, the face edges drawn on every part."""
SILHOUETTE_WIDTH = 3.0
"""Pixels, the outline of a selected part."""
HEADLIGHT_INTENSITY = 0.3
"""A light at the camera on top of VTK's light kit, so dark surfaces facing the viewer get
a highlight (M2 task 16)."""
_DARK_LUMINANCE = 0.3
_DARK_EDGE = (0.55, 0.57, 0.6)
_LIGHT_EDGE_SCALE = 0.35

type Rgb = tuple[float, float, float]


def _luminance(colour: Rgb) -> float:
    r, g, b = colour
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def edge_colour(colour: Rgb) -> Rgb:
    """The colour of a part's face edges: a light grey on dark parts (black servo cases and
    screws read against the dark background), a darker shade of the part's colour otherwise."""
    if _luminance(colour) < _DARK_LUMINANCE:
        return _DARK_EDGE
    r, g, b = colour
    return (r * _LIGHT_EDGE_SCALE, g * _LIGHT_EDGE_SCALE, b * _LIGHT_EDGE_SCALE)


def selected_tint(colour: Rgb, target: Rgb = SELECTED_COLOUR, amount: float = SELECTED_TINT) -> Rgb:
    """A selected part's surface colour: its own colour moved ``amount`` toward ``target``."""
    t = amount
    r, g, b = colour
    sr, sg, sb = target
    return (r + t * (sr - r), g + t * (sg - g), b + t * (sb - b))


type SelectionStyle = Literal["tint_outline", "outline", "solid"]
type RotateStyle = Literal["trackball", "turntable"]
type Projection = Literal["perspective", "orthographic", "ortho_faces"]
type JointGlyph = Literal["frame_axis", "axis"]
JOINT_GLYPHS: tuple[JointGlyph, ...] = ("frame_axis", "axis")
PROJECTIONS: tuple[Projection, ...] = ("ortho_faces", "perspective", "orthographic")
ROTATE_STYLES: tuple[RotateStyle, ...] = ("trackball", "turntable")
SELECTION_STYLES: tuple[SelectionStyle, ...] = ("tint_outline", "outline", "solid")


@dataclass(frozen=True)
class ViewOptions:
    """The viewport's user settings (Edit > Settings; ``rigidforge.app.settings``)."""

    show_edges: bool = True
    """Draw every part's face edges (a selected part's edges show either way, except with
    the solid style)."""
    edge_width: float = EDGE_WIDTH
    headlight: bool = True
    headlight_intensity: float = HEADLIGHT_INTENSITY
    selection_style: SelectionStyle = "tint_outline"
    """``tint_outline``: tint plus outline; ``outline``: the part's own colour with an
    outline; ``solid``: the selection colour replaces the part's (before M2 task 16)."""
    selection_colour: Rgb = SELECTED_COLOUR
    tint: float = SELECTED_TINT
    """With ``tint_outline``: how far the colour moves toward ``selection_colour``."""
    projection: Projection = "ortho_faces"
    """``perspective``; ``orthographic`` (no perspective, also while orbiting); or
    ``ortho_faces``, as Fusion 360's "Perspective with Ortho Faces": perspective, but
    clicking a view cube face switches to orthographic until the next orbit. It applies to
    every project's saved camera."""
    rotate_style: RotateStyle = "trackball"
    """``trackball``: drag tumbles freely; ``turntable``: drag orbits about the vertical,
    keeping it upright (VTK's terrain style)."""
    joint_glyph: JointGlyph = "frame_axis"
    """``frame_axis``: each joint's frame triad plus its white motion axis; ``axis``: only
    the white motion axis, and the triad of a selected joint (user request, 2026-11-28)."""
