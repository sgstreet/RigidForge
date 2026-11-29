"""The GNOME-like look (M2 task 28): a stylesheet over Fusion, built from the palette."""

import re

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QDoubleSpinBox,
    QHBoxLayout,
    QMessageBox,
    QSlider,
    QWidget,
)
from pytestqt.qtbot import QtBot

from rigidforge.ui.main_window import ask_roles
from rigidforge.ui.style import (
    ARROWS,
    LOOK_PROPERTY,
    PANELS,
    gnome_stylesheet,
    set_look,
    stylesheet,
)

pytestmark = pytest.mark.gui


def _palette(window: str, text: str, accent: str) -> QPalette:
    palette = QPalette(QColor(window))
    palette.setColor(QPalette.ColorRole.Window, QColor(window))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(text))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(accent))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    return palette


def test_the_gnome_sheet_is_filled_from_the_palette(qtbot: QtBot) -> None:
    light = gnome_stylesheet(_palette("#fafafa", "#000000", "#e95420"))
    dark = gnome_stylesheet(_palette("#242424", "#ffffff", "#3584e4"))
    for sheet in (light, dark):
        assert sheet.startswith(PANELS)
        assert not re.search(r"\{[a-z_0-9]+\}", sheet)  # every placeholder filled
        for image in re.findall(r'url\("([^"]+)"\)', sheet):
            assert (ARROWS / image.rsplit("/", 1)[-1]).is_file()
    assert "#e95420" in light and "rgba(0, 0, 0, 0.1)" in light and "down-light.svg" in light
    assert "#3584e4" in dark and "rgba(255, 255, 255, 0.1)" in dark and "down-dark.svg" in dark
    palette = _palette("#fafafa", "#000000", "#e95420")
    assert stylesheet("fusion", palette) == PANELS
    assert stylesheet("gnome", palette) == gnome_stylesheet(palette)


def test_set_look_switches_the_application_sheet(qtbot: QtBot) -> None:
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    before = app.property(LOOK_PROPERTY)
    try:
        set_look(app, "fusion")
        assert app.styleSheet() == PANELS and app.property(LOOK_PROPERTY) == "fusion"
        set_look(app, "gnome")
        assert app.styleSheet() == gnome_stylesheet(app.palette())
    finally:
        set_look(app, before if isinstance(before, str) else "gnome")


def test_question_buttons_get_roles_for_the_desktop_order() -> None:
    role = QMessageBox.ButtonRole
    assert ask_roles(1) == [role.AcceptRole]
    assert ask_roles(2) == [role.AcceptRole, role.RejectRole]
    assert ask_roles(3) == [role.AcceptRole, role.DestructiveRole, role.RejectRole]


def test_spin_boxes_keep_room_for_their_text(qtbot: QtBot) -> None:
    """A styled spin box without arrow buttons (the position and orientation fields) once
    got a 1 px text field, so its value looked blank (user report, 2026-11-28)."""
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    before = app.property(LOOK_PROPERTY)
    try:
        set_look(app, "gnome")
        row = QWidget()
        qtbot.addWidget(row)
        layout = QHBoxLayout(row)
        plain, arrows = QDoubleSpinBox(), QDoubleSpinBox()
        plain.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        for spin in (plain, arrows):
            spin.setMinimumWidth(48)
            spin.setValue(-12.345)
            layout.addWidget(spin)
        row.resize(240, 50)
        row.show()
        qtbot.waitExposed(row)
        width = plain.lineEdit().fontMetrics().horizontalAdvance("-12.35")
        assert plain.lineEdit().width() >= width
        assert arrows.lineEdit().width() >= width
    finally:
        set_look(app, before if isinstance(before, str) else "gnome")


def test_slider_rows_are_tall_enough_for_the_handle(qtbot: QtBot) -> None:
    """The joint sliders' round handle (20 px, from a 4 px groove with -8 px margins) was
    clipped to a thin sliver in a 15 px tall slider (user report, 2026-11-28)."""
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    before = app.property(LOOK_PROPERTY)
    try:
        set_look(app, "gnome")
        slider = QSlider(Qt.Orientation.Horizontal)
        qtbot.addWidget(slider)
        slider.show()
        qtbot.waitExposed(slider)
        assert slider.height() >= 20
    finally:
        set_look(app, before if isinstance(before, str) else "gnome")


def test_headings_and_the_menu_bar_line_in_both_looks(qtbot: QtBot) -> None:
    """M4 task 9, items 2 and 3: a line under the menu bar, and panel titles, the selected
    tab and the tree's headings at one weight (the tree's part is in the tree tests)."""
    from rigidforge.ui.style import HEADING_WEIGHT

    assert HEADING_WEIGHT.value == 600
    palette = _palette("#fafafa", "#000000", "#e95420")
    for look in ("gnome", "fusion"):
        sheet = stylesheet(look, palette)
        assert re.search(r"QMenuBar \{[^}]*border-bottom: 1px solid", sheet)
        assert re.search(r"QTabBar::tab:selected \{[^}]*font-weight: 600", sheet)
        assert re.search(r"QDockWidget \{[^}]*font-weight: 600", sheet)
