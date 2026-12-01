"""Icon, splash screen and About box (M4 task 7), headless (pixels are not checked)."""

import os
import time
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from rigidforge import __version__
from rigidforge.ui import branding
from rigidforge.ui.main_window import MainWindow
from rigidforge.ui.settings import Settings, SettingsDialog

pytestmark = pytest.mark.gui


def _app() -> QApplication:
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    return app


def test_the_icon_has_every_size_and_names_the_desktop_entry(qtbot: QtBot) -> None:
    icon = branding.app_icon()
    sizes = {s.width() for s in icon.availableSizes()}
    assert sizes == set(branding.ICON_SIZES)
    assert not icon.pixmap(QSize(32, 32)).isNull()
    branding.set_identity(_app())
    assert not _app().windowIcon().isNull()


def test_the_app_id_is_set_only_with_an_installed_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = QGuiApplication.desktopFileName()
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_DATA_DIRS", str(tmp_path / "system"))
    monkeypatch.delenv("APPIMAGE", raising=False)
    assert not branding.set_desktop_file_name()  # no entry: the portal would refuse the ID
    entry = tmp_path / "system" / "applications" / "io.github.sgstreet.rigidforge.desktop"
    entry.parent.mkdir(parents=True)
    entry.write_text("[Desktop Entry]\n")
    try:
        assert branding.set_desktop_file_name()
        assert QGuiApplication.desktopFileName() == "io.github.sgstreet.rigidforge"
        entry.unlink()  # an AppImage with Gear Lever's entry (PR #12)
        appimage = tmp_path / "AppImages" / "rigidforge.appimage"
        gear = tmp_path / "home" / "applications" / "rigidforge.desktop"
        gear.parent.mkdir(parents=True)
        gear.write_text(f"[Desktop Entry]\nExec=env DESKTOPINTEGRATION=1 {appimage} %F\n")
        monkeypatch.setenv("APPIMAGE", str(appimage))
        assert branding.set_desktop_file_name()
        assert QGuiApplication.desktopFileName() == "rigidforge"
    finally:
        QGuiApplication.setDesktopFileName(before)


def test_logos_for_dark_and_light(qtbot: QtBot) -> None:
    for dark in (True, False):
        for background in (True, False):
            assert branding.logo_path(dark, background).is_file()
            pixmap = branding.logo_pixmap(300, dark, background, ratio=2.0)
            assert pixmap.width() == 600 and pixmap.deviceIndependentSize().width() == 300


def test_the_splash_shows_messages_and_closes(qtbot: QtBot) -> None:
    splash = branding.show_splash(_app())
    assert branding.current_splash() is splash and splash.isVisible()
    branding.splash_message("Opening robot.rforge")
    assert splash.message() == "Opening robot.rforge…"
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    branding.close_splash(window)
    assert branding.current_splash() is None
    branding.splash_message("ignored")  # no splash: nothing happens
    branding.close_splash()


def test_about_shows_the_version_and_the_licences(qtbot: QtBot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    action = window.findChild(type(window.export_action), "action_about")
    assert action is not None
    about = window.show_about()
    qtbot.addWidget(about)
    assert about.version.text() == f"Version {__version__}"
    assert about.logo.pixmap() is not None and not about.logo.pixmap().isNull()
    licences = about.show_licences()
    assert licences.text.toPlainText().startswith("RigidForge third-party notices")
    assert about.show_licences() is licences  # one licences window


def test_the_splash_can_be_turned_off_or_timed(qtbot: QtBot) -> None:
    dialog = SettingsDialog(Settings())
    qtbot.addWidget(dialog)
    assert dialog.splash.isChecked() and dialog.splash_seconds.value() == 5.0
    dialog.splash_seconds.setValue(1.5)
    assert dialog.settings() == Settings(splash_seconds=1.5)
    dialog.splash.setChecked(False)
    assert not dialog.splash_seconds.isEnabled()
    assert dialog.settings() == Settings(splash=False, splash_seconds=1.5)


def test_the_window_appears_when_the_splash_time_is_up(qtbot: QtBot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    splash = branding.show_splash(_app())
    splash.shown_at = time.monotonic()  # timed from here, however slow the set-up was
    wait = branding.finish_splash(window, 0.5)
    assert 0.0 < wait <= 0.5 and not window.isVisible()  # built behind the splash
    assert branding.current_splash() is not None
    qtbot.waitUntil(window.isVisible, timeout=3000)
    assert branding.current_splash() is None


def test_a_click_on_the_splash_or_no_splash_shows_the_window_at_once(qtbot: QtBot) -> None:
    splash = branding.show_splash(_app())
    window = MainWindow()
    qtbot.addWidget(window)
    assert branding.finish_splash(window, 30.0) > 0.0
    qtbot.mouseClick(splash, Qt.MouseButton.LeftButton)
    assert window.isVisible() and branding.current_splash() is None
    other = MainWindow()
    qtbot.addWidget(other)
    assert branding.finish_splash(other, 30.0) == 0.0 and other.isVisible()  # no splash


def test_help_removes_the_file_type(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Help > Remove .rforge File Type (PR #12), shown only while there is one to remove."""
    from rigidforge.app.desktop import MIME_FILE, file_type_registered

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "home"))
    window = MainWindow()
    qtbot.addWidget(window)
    action = window.findChild(QAction, "action_remove_file_type")
    assert isinstance(action, QAction) and not action.isVisible()
    mime = tmp_path / "home" / "mime" / "packages" / MIME_FILE
    mime.parent.mkdir(parents=True)
    mime.write_text("<mime-info/>")
    assert file_type_registered(dict(os.environ))
    assert window.remove_file_type() and not mime.exists()
    assert not window.remove_file_type()  # nothing left
    assert "Removed the .rforge file type" in window.log_view.toPlainText()
    window.close()


def test_help_tells_when_the_file_type_cannot_be_removed(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review of PR #12: a file the user cannot delete is reported, not raised from the
    menu's slot."""
    from rigidforge.app import desktop

    def refuse(env: object) -> bool:
        raise PermissionError("read-only folder")

    monkeypatch.setattr(desktop, "remove_file_type", refuse)
    window = MainWindow()
    asked: list[str] = []
    window.ask = lambda title, text, choices: (asked.append(text), choices[-1])[1]  # type: ignore[method-assign]
    qtbot.addWidget(window)
    assert not window.remove_file_type()
    assert "read-only folder" in asked[0]
    assert "Could not remove the .rforge file type" in window.log_view.toPlainText()
    window.close()
