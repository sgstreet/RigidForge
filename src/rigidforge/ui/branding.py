"""The app's icon, splash screen and logo (M4 task 7).

The images in ``ui/brand/`` are copies from the user's brand kit (kept outside the repo,
``~/Documents/rigid-forge-brand``; the user's own work, shipped under the project's licence):
the icon as PNGs from 16 to 512 px (32 px and below draw a simplified joint) and the
horizontal logo as SVG, for dark and light backgrounds, with and without a solid
background. Briefcase installs the same PNGs as the desktop entry's icon
(``[tool.briefcase.app.rigidforge] icon``).

- **Window and taskbar icon:** ``app_icon`` (every PNG size). On Wayland the compositor
  takes the icon from the ``.desktop`` file whose name matches the app ID, so
  ``set_desktop_file_name`` (before the ``QApplication`` exists) sets it to the bundle ID,
  the name of the entry the packages install.
- **Splash screen:** ``show_splash`` while the window builds and a project opens; it shows
  status lines and closes when the window appears (``close_splash``). Edit > Settings can
  turn it off. One splash at a time, kept here, so a question at start-up
  (``MainWindow.ask``) can close it first instead of hiding behind it.
"""

import os
from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QSplashScreen, QWidget

BRAND = Path(__file__).parent / "brand"
ICON_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
DESKTOP_FILE = "io.github.sgstreet.rigidforge"
"""The bundle ID (``[tool.briefcase] bundle`` + app name): the ``.desktop`` file's name."""
DARK_STEEL = "#17202B"
OFF_WHITE = "#F1F4F7"
SPLASH_WIDTH = 560
"""The splash's width in device-independent pixels."""

_splash: QSplashScreen | None = None


def app_icon() -> QIcon:
    icon = QIcon()
    for size in ICON_SIZES:
        icon.addFile(str(BRAND / f"rigidforge-icon-{size}.png"), QSize(size, size))
    return icon


def installed_desktop_entry() -> Path | None:
    """The installed ``.desktop`` file for the app ID, if any (the ``.deb`` installs one in
    ``/usr/share/applications``; the source tree and an AppImage have none)."""
    home = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    dirs = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    for folder in [home, *dirs.split(":")]:
        entry = Path(folder) / "applications" / f"{DESKTOP_FILE}.desktop"
        if folder and entry.is_file():
            return entry
    return None


def set_desktop_file_name() -> bool:
    """Name the desktop entry the compositor matches the window to (its Wayland app ID),
    when one is installed. Call it before the ``QApplication`` exists: Qt registers the app
    ID with the desktop portal while it starts, a later change fails ("Connection already
    associated with an application ID"), and an ID without an installed entry fails too
    ("App info not found"). Returns whether it was set."""
    if installed_desktop_entry() is None:
        return False
    QGuiApplication.setDesktopFileName(DESKTOP_FILE)
    return True


def set_identity(app: QApplication) -> None:
    """The window icon."""
    app.setWindowIcon(app_icon())


def is_dark(app: QApplication) -> bool:
    if app.styleHints().colorScheme() == Qt.ColorScheme.Dark:
        return True
    return app.palette().window().color().lightness() < 128


def logo_path(dark: bool, background: bool) -> Path:
    """The horizontal logo for a dark or light background, with its own solid background
    or transparent."""
    name = f"rigidforge-logo-horizontal-on-{'dark' if dark else 'light'}"
    return BRAND / f"{name}{'-bg' if background else ''}.svg"


def logo_pixmap(width: int, dark: bool, background: bool, ratio: float = 1.0) -> QPixmap:
    """The logo rendered ``width`` device-independent pixels wide, sharp at ``ratio``."""
    renderer = QSvgRenderer(str(logo_path(dark, background)))
    size = renderer.defaultSize()
    height = round(width * size.height() / max(size.width(), 1))
    image = QImage(round(width * ratio), round(height * ratio), QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF(0, 0, image.width(), image.height()))
    painter.end()
    pixmap = QPixmap.fromImage(image)
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def show_splash(app: QApplication) -> QSplashScreen:
    """Show the splash: the logo on its own background, dark or light as the desktop."""
    global _splash
    close_splash()
    dark = is_dark(app)
    screen = app.primaryScreen()
    ratio = screen.devicePixelRatio() if screen is not None else 1.0
    splash = QSplashScreen(logo_pixmap(SPLASH_WIDTH, dark, background=True, ratio=ratio))
    splash.setObjectName("splash")
    _splash = splash
    splash.show()
    splash_message("Starting")
    return splash


def current_splash() -> QSplashScreen | None:
    return _splash


def splash_message(text: str) -> None:
    """A status line at the splash's foot (nothing when there is no splash)."""
    if _splash is None:
        return
    app = QApplication.instance()
    dark = is_dark(app) if isinstance(app, QApplication) else True
    _splash.showMessage(
        f"{text}…",
        Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter,
        QColor(OFF_WHITE if dark else DARK_STEEL),
    )
    if app is not None:
        app.processEvents()


def close_splash(window: QWidget | None = None) -> None:
    """Close the splash, when ``window`` appears if given (``QSplashScreen.finish``)."""
    global _splash
    splash, _splash = _splash, None
    if splash is None:
        return
    if window is not None:
        splash.finish(window)
    else:
        splash.close()
    splash.deleteLater()
