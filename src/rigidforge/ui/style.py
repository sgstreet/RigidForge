"""Application look: Fusion style, the system light/dark palette, and a small stylesheet.

Colours come from palette roles, so the same stylesheet works in light and dark mode
(Fusion follows the desktop colour scheme through the xdg-desktop-portal theme on GNOME).
The viewport background colours are shared with the 3D view (task 3), so the placeholder
and the real viewport look the same.
"""

from PySide6.QtCore import QLoggingCategory
from PySide6.QtWidgets import QApplication

VIEWPORT_TOP = "#5b6b7f"
"""Viewport background gradient, top colour."""
VIEWPORT_BOTTOM = "#1f252d"
"""Viewport background gradient, bottom colour."""

LOGGING_RULES = (
    # Qt's Wayland text-input-v3 code warns on every focus change when no text field has
    # focus (harmless; seen on GNOME 50). QT_LOGGING_RULES in the environment still wins.
    "qt.qpa.wayland.textinput.warning=false"
)

STYLESHEET = f"""
QMainWindow::separator {{
    background: palette(window);
    width: 4px;
    height: 4px;
}}
QMainWindow::separator:hover {{
    background: palette(highlight);
}}
QDockWidget {{
    font-weight: 600;
}}
QDockWidget::title {{
    background: palette(window);
    padding: 5px 8px;
    text-align: left;
}}
QDockWidget > QWidget {{
    background: palette(base);
    border: 1px solid palette(mid);
    font-weight: normal;
}}
QLabel#empty_state {{
    color: palette(placeholder-text);
    padding: 16px;
}}
QFrame#viewport_placeholder {{
    background: qlineargradient(x1: 0, y1: 0, x2: 0, y2: 1,
                                stop: 0 {VIEWPORT_TOP}, stop: 1 {VIEWPORT_BOTTOM});
}}
QFrame#viewport_placeholder QLabel {{
    color: rgba(255, 255, 255, 150);
    background: transparent;
}}
QPlainTextEdit#log_view {{
    border: none;
    font-family: monospace;
}}
QStatusBar {{
    border-top: 1px solid palette(mid);
}}
"""


def install_logging_rules() -> None:
    """Call before creating the QApplication so the rules apply to platform plugin start-up."""
    QLoggingCategory.setFilterRules(LOGGING_RULES)


def apply_style(app: QApplication) -> None:
    """Fusion plus the stylesheet, re-applied when the desktop switches light/dark mode.

    ``palette(...)`` in a stylesheet is resolved when the sheet is set, so a colour scheme
    change needs the sheet set again after Fusion has picked up the new palette.
    """
    app.setStyle("Fusion")
    app.setStyleSheet(STYLESHEET)
    app.styleHints().colorSchemeChanged.connect(lambda _scheme: _reapply(app))


def _reapply(app: QApplication) -> None:
    app.setStyleSheet("")
    app.setStyleSheet(STYLESHEET)
