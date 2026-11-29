"""Application look: Fusion with the desktop's palette, plus a stylesheet (M2 task 28).

Two looks (Edit > Settings > Appearance, ``rigidforge.app.settings.LOOK_LABELS``):

- ``"gnome"`` (the default): GNOME/Adwaita-like controls over Fusion: rounded, borderless
  buttons and fields on a faint tint of the text colour, the accent colour for the default
  button, focus rings, selected tabs, sliders and progress, rounded menu items and thin
  scroll bars.
- ``"fusion"``: plain Fusion with only the panel tweaks every look has.

The desktop already supplies the rest through the XDG desktop portal theme (probed on
Ubuntu 26.04 with GNOME, 2026-11-27): the accent colour as the palette's highlight (Yaru
orange #e95420), the interface font (Ubuntu Sans 11), the icon theme (Yaru), the GNOME dialog
button order (``QDialogButtonBox.GnomeLayout``) and light/dark mode. So the stylesheet takes
every colour from the palette, as text colour at a given opacity (as libadwaita does), and is
rebuilt when the desktop switches light/dark mode. Qt has no GTK header bar, so the window
keeps the desktop's title bar.

The viewport's own colours live in ``rigidforge.app.theme``.
"""

from pathlib import Path

from PySide6.QtCore import QLoggingCategory
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PySide6.QtWidgets import QApplication

LOGGING_RULES = (
    # Qt's Wayland text-input-v3 code warns on every focus change when no text field has
    # focus (harmless; seen on GNOME 50). QT_LOGGING_RULES in the environment still wins.
    "qt.qpa.wayland.textinput.warning=false"
)

LOOK_PROPERTY = "rigidforge_look"
"""The look applied to the application (a dynamic property on the ``QApplication``)."""

HEADING_WEIGHT = QFont.Weight.DemiBold
"""Panel titles ("Project"), the selected panel tab and the project tree's headings share
the interface font at this weight (600 in the stylesheet; M4 task 9)."""

PANELS = """
QMainWindow::separator {
    background: palette(window);
    width: 4px;
    height: 4px;
}
QMainWindow::separator:hover {
    background: palette(highlight);
}
QDockWidget {
    font-weight: 600;
}
QDockWidget::title {
    background: palette(window);
    padding: 5px 8px;
    text-align: left;
}
QDockWidget > QWidget {
    background: palette(base);
    border: 1px solid palette(mid);
    font-weight: normal;
}
QLabel#empty_state {
    color: palette(placeholder-text);
    padding: 16px;
}
QPlainTextEdit#log_view {
    border: none;
    font-family: monospace;
}
QTabBar::tab:selected {
    font-weight: 600;
}
QMenuBar {
    border-bottom: 1px solid palette(mid);
}
QStatusBar {
    border-top: 1px solid palette(mid);
}
"""
"""Panel tweaks used by every look."""

STYLESHEET = PANELS
"""The plain Fusion look's stylesheet (kept under its old name)."""

GNOME_TEMPLATE = """
QPushButton, QToolButton, QComboBox {
    background: {tint10};
    border: 2px solid transparent;
    border-radius: 6px;
    padding: 3px 12px;
    min-height: 20px;
}
QToolButton {
    padding: 3px 6px;
}
QPushButton:hover, QToolButton:hover, QComboBox:hover {
    background: {tint15};
}
QPushButton:pressed, QToolButton:pressed, QPushButton:checked, QToolButton:checked,
QComboBox:on {
    background: {tint30};
}
QPushButton:default {
    background: {accent};
    color: {accent_text};
}
QPushButton:default:hover {
    background: {accent_hover};
}
QPushButton:default:pressed {
    background: {accent_pressed};
}
QPushButton:disabled, QToolButton:disabled, QComboBox:disabled {
    background: {tint5};
    color: {dim};
}
QPushButton:focus, QToolButton:focus, QComboBox:focus {
    border-color: {focus};
}
QComboBox::drop-down {
    border: none;
    width: 22px;
}
QComboBox::down-arrow {
    image: url("{arrow_down}");
    width: 12px;
    height: 12px;
}
QLineEdit, QAbstractSpinBox {
    background: {tint8};
    border: 2px solid transparent;
    border-radius: 6px;
    padding: 2px 6px;
    min-height: 20px;
    selection-background-color: {accent};
    selection-color: {accent_text};
}
QLineEdit:focus, QAbstractSpinBox:focus {
    border-color: {focus};
}
QLineEdit:disabled, QAbstractSpinBox:disabled {
    background: {tint5};
    color: {dim};
}
QAbstractSpinBox {
    padding-left: 4px;
    padding-right: 16px;
}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {
    border: none;
    background: transparent;
    width: 16px;
}
QAbstractSpinBox[buttonSymbols="NoButtons"] {
    padding-right: 4px;
}
QAbstractSpinBox[buttonSymbols="NoButtons"]::up-button,
QAbstractSpinBox[buttonSymbols="NoButtons"]::down-button {
    subcontrol-origin: border;
    width: 0;
}
QAbstractSpinBox::up-arrow {
    image: url("{arrow_up}");
    width: 10px;
    height: 10px;
}
QAbstractSpinBox::down-arrow {
    image: url("{arrow_down}");
    width: 10px;
    height: 10px;
}
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {
    background: {tint10};
    border-radius: 4px;
}
QMenuBar {
    background: palette(window);
    padding: 2px;
    border-bottom: 1px solid {tint15};
}
QMenuBar::item {
    padding: 4px 10px;
    border-radius: 6px;
    background: transparent;
}
QMenuBar::item:selected, QMenuBar::item:pressed {
    background: {tint10};
}
QMenu {
    background: palette(base);
    border: 1px solid {tint15};
    padding: 6px;
}
QMenu::item {
    padding: 5px 24px 5px 12px;
    border-radius: 6px;
    background: transparent;
}
QMenu::item:selected {
    background: {tint10};
    color: palette(text);
}
QMenu::item:disabled {
    color: {dim};
}
QMenu::separator {
    height: 1px;
    background: {tint15};
    margin: 6px 4px;
}
QTabWidget::pane {
    border: 1px solid {tint15};
    border-radius: 12px;
    top: -1px;
}
QTabBar::tab {
    background: transparent;
    border: none;
    border-bottom: 3px solid transparent;
    padding: 6px 14px;
    margin: 0 2px;
}
QTabBar::tab:hover {
    background: {tint8};
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
}
QTabBar::tab:selected {
    border-bottom-color: {accent};
    font-weight: 600;
}
QGroupBox {
    border: 1px solid {tint15};
    border-radius: 12px;
    margin-top: 1.6em;
    padding: 2px;
    font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0 2px;
}
QGroupBox > QWidget {
    font-weight: normal;
}
QHeaderView::section {
    background: palette(base);
    border: none;
    border-bottom: 1px solid {tint15};
    padding: 4px 8px;
}
QAbstractItemView {
    selection-background-color: {accent};
    selection-color: {accent_text};
}
QAbstractItemView::item {
    padding: 2px 0;
}
QSlider:horizontal {
    min-height: 24px;
}
QSlider::groove:horizontal {
    height: 4px;
    border-radius: 2px;
    background: {tint15};
}
QSlider::sub-page:horizontal {
    height: 4px;
    border-radius: 2px;
    background: {accent};
}
QSlider::handle:horizontal {
    width: 20px;
    height: 20px;
    margin: -8px 0;
    border-radius: 10px;
    background: {handle};
    border: 1px solid {tint30};
}
QSlider::handle:horizontal:hover {
    border-color: {accent};
}
QProgressBar {
    background: {tint15};
    border: none;
    border-radius: 4px;
    text-align: center;
    max-height: 8px;
    color: transparent;
}
QProgressBar::chunk {
    background: {accent};
    border-radius: 4px;
}
QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 0;
}
QScrollBar:horizontal {
    background: transparent;
    height: 10px;
    margin: 0;
}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {
    background: {tint30};
    border-radius: 3px;
    margin: 2px;
    min-height: 24px;
    min-width: 24px;
}
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {
    background: {tint50};
}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {
    width: 0;
    height: 0;
    background: transparent;
}
QToolTip {
    padding: 4px 6px;
}
QDockWidget > QWidget {
    border: 1px solid {tint15};
}
QStatusBar {
    border-top: 1px solid {tint15};
}
"""
"""The GNOME look's controls, filled in from the palette by ``gnome_stylesheet``."""


def _rgba(colour: QColor, alpha: float) -> str:
    return f"rgba({colour.red()}, {colour.green()}, {colour.blue()}, {alpha:g})"


def _mix(colour: QColor, toward: QColor, amount: float) -> str:
    """``colour`` moved ``amount`` (0..1) of the way to ``toward``, as ``#rrggbb``."""
    parts = (
        round(a + (b - a) * amount)
        for a, b in (
            (colour.red(), toward.red()),
            (colour.green(), toward.green()),
            (colour.blue(), toward.blue()),
        )
    )
    return "#" + "".join(f"{p:02x}" for p in parts)


ARROWS = Path(__file__).parent / "arrows"
"""Arrow images for combo boxes and spin boxes (a styled box loses Fusion's own arrows)."""


def _arrow(direction: str, dark: bool) -> str:
    return (ARROWS / f"{direction}-{'dark' if dark else 'light'}.svg").as_posix()


def gnome_stylesheet(palette: QPalette) -> str:
    """The GNOME look's stylesheet for ``palette`` (light or dark)."""
    text = palette.color(QPalette.ColorRole.WindowText)
    accent = palette.color(QPalette.ColorRole.Highlight)
    accent_text = palette.color(QPalette.ColorRole.HighlightedText)
    dark = palette.color(QPalette.ColorRole.Window).lightness() < 128
    white, black = QColor(255, 255, 255), QColor(0, 0, 0)
    values = {
        "accent": accent.name(),
        "accent_text": accent_text.name(),
        "accent_hover": _mix(accent, white if dark else black, 0.1),
        "accent_pressed": _mix(accent, black, 0.2),
        "focus": _rgba(accent, 0.5),
        "handle": _mix(palette.color(QPalette.ColorRole.Window), white, 0.2 if dark else 1.0),
        "dim": _rgba(text, 0.5),
        "arrow_up": _arrow("up", dark),
        "arrow_down": _arrow("down", dark),
    }
    for percent in (5, 8, 10, 15, 30, 50):
        values[f"tint{percent}"] = _rgba(text, percent / 100)
    sheet = GNOME_TEMPLATE
    for key, value in values.items():
        sheet = sheet.replace("{" + key + "}", value)
    return PANELS + sheet


def stylesheet(look: str, palette: QPalette) -> str:
    return gnome_stylesheet(palette) if look == "gnome" else PANELS


def install_logging_rules() -> None:
    """Call before creating the QApplication so the rules apply to platform plugin start-up."""
    QLoggingCategory.setFilterRules(LOGGING_RULES)


def apply_style(app: QApplication, look: str = "gnome") -> None:
    """Fusion plus the look's stylesheet, rebuilt when the desktop switches light/dark mode.

    The stylesheet's colours come from the palette when it is built, so a colour scheme
    change needs it built again after Fusion has picked up the new palette.
    """
    app.setStyle("Fusion")
    set_look(app, look, force=True)
    app.styleHints().colorSchemeChanged.connect(lambda _scheme: _reapply(app))


def set_look(app: QApplication, look: str, force: bool = False) -> None:
    """Switch the application look (a no-op when it is already ``look``)."""
    if not force and app.property(LOOK_PROPERTY) == look:
        return
    app.setProperty(LOOK_PROPERTY, look)
    app.setStyleSheet("")
    app.setStyleSheet(stylesheet(look, app.palette()))


def _reapply(app: QApplication) -> None:
    look = app.property(LOOK_PROPERTY)
    set_look(app, look if isinstance(look, str) else "gnome", force=True)


def interface_font(font: str, family: str, size: float) -> QFont:
    """The interface font for the ``font`` setting: the desktop's (from the platform theme,
    through the XDG desktop portal), or ``family`` at ``size`` points."""
    if font != "custom":
        return QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont)
    chosen = QFont(family)
    chosen.setPointSizeF(size)
    return chosen


def set_font(app: QApplication, font: str, family: str, size: float) -> None:
    """Switch the interface font, then rebuild the stylesheet so styled widgets take it."""
    chosen = interface_font(font, family, size)
    if app.font() == chosen:
        return
    app.setFont(chosen)
    _reapply(app)
