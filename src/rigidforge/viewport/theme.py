"""Viewport colours, shared with the UI stylesheet (no Qt or VTK import)."""

VIEWPORT_TOP = "#5b6b7f"
"""Background gradient, top colour."""
VIEWPORT_BOTTOM = "#1f252d"
"""Background gradient, bottom colour."""
DEFAULT_PART_COLOUR = (0.72, 0.75, 0.79)
"""sRGB 0..1, for parts whose file gives no colour."""
HINT_TEXT_COLOUR = (1.0, 1.0, 1.0)
SELECTED_COLOUR = (1.0, 0.62, 0.11)
"""sRGB 0..1, for selected parts."""
FACE_COLOUR = (0.25, 0.85, 1.0)
"""sRGB 0..1, overlay on the picked face."""
AXIS_COLOUR = (1.0, 0.95, 0.35)
"""sRGB 0..1, axis line or normal arrow of the picked face."""
JOINT_AXIS_COLOUR = (1.0, 1.0, 1.0)
"""sRGB 0..1, the motion axis of a joint."""
JOINT_ORIGIN_COLOUR = (0.2, 0.78, 0.72)
"""sRGB 0..1, joint origin spheres (selected ones use SELECTED_COLOUR)."""
LINK_ORIGIN_COLOUR = (0.88, 0.88, 0.92)
"""sRGB 0..1, the sphere at a link's origin (shown with View > Show Link Origins)."""
HOVER_EDGE_COLOUR = (0.45, 0.72, 1.0)
"""sRGB 0..1, the outline of the face under the cursor while placing a joint origin or joint."""
SNAP_POINT_COLOUR = (1.0, 1.0, 1.0)
"""sRGB 0..1, snap point dots on the face under the cursor."""
SNAP_ACTIVE_COLOUR = AXIS_COLOUR
"""sRGB 0..1, the snap point a click would use."""
MASS_COM_COLOUR = (0.95, 0.3, 0.85)
"""sRGB 0..1, a link's centre of mass marker (View > Show Mass Properties)."""
MASS_ELLIPSOID_COLOUR = (0.95, 0.45, 0.88)
"""sRGB 0..1, a link's inertia ellipsoid (translucent)."""
