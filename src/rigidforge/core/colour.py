"""Colour conversion shared by the viewport and the exporters (headless)."""


def linear_to_srgb(rgb: tuple[float, float, float]) -> tuple[float, float, float]:
    """STEP colours are linear RGB; displays, VTK, URDF, MJCF and COLLADA viewers expect
    sRGB values. Each channel is clamped to 0..1 first."""

    def channel(c: float) -> float:
        c = min(max(c, 0.0), 1.0)
        return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055

    r, g, b = rgb
    return channel(r), channel(g), channel(b)


def srgb_to_linear(rgb: tuple[float, float, float]) -> tuple[float, float, float]:
    """The inverse of ``linear_to_srgb``: USD shading (UsdPreviewSurface, displayColor) takes
    linear colours. Each channel is clamped to 0..1 first."""

    def channel(c: float) -> float:
        c = min(max(c, 0.0), 1.0)
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return channel(r), channel(g), channel(b)
