"""Showing right-click menus that do not outlive their use."""

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QMenu


def popup(menu: QMenu, pos: QPoint) -> None:
    """Show ``menu`` at ``pos`` (global coordinates) and delete it once it closes.

    Menus are built afresh for each right click and parented to a long-lived widget, so
    without this every right click would keep one alive until the window closes (PR 19
    review). Deleting it later, from the event loop, lets a chosen action run first.
    """
    menu.aboutToHide.connect(menu.deleteLater)
    menu.popup(pos)
