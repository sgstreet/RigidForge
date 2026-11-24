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
