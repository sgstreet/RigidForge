"""Help > Keyboard Shortcuts (M2 task 23): every menu action with its keys, and the mouse.

Built from the window's menu bar when it opens, so it lists exactly what the menus hold,
in menu order. ``menu_shortcuts`` is the same walk without the dialog (tests use it to
check that no two actions share a key).
"""

from collections.abc import Iterator

from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QMenu,
    QMenuBar,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

MOUSE: tuple[tuple[str, str, str], ...] = (
    ("Viewport", "Select a part (Ctrl: add or remove)", "Left click"),
    ("Viewport", "Rotate", "Left drag"),
    ("Viewport", "Pan", "Middle drag"),
    ("Viewport", "Zoom", "Wheel, or right drag"),
    ("Viewport", "Menu for what is under the cursor", "Right click"),
    ("Viewport", "Turn the view to a side, edge or corner", "Click the view cube"),
    ("Project tree", "Menu for the selection", "Right click"),
)


def _plain(text: str) -> str:
    return text.replace("&&", "\0").replace("&", "").replace("\0", "&").rstrip(".").strip()


def _walk(menu: QMenu, path: str) -> Iterator[tuple[str, QAction]]:
    for action in menu.actions():
        if action.isSeparator():
            continue
        sub = action.menu()
        if isinstance(sub, QMenu):
            yield from _walk(sub, f"{path} > {_plain(action.text())}")
        else:
            yield path, action


def menu_actions(bar: QMenuBar) -> list[tuple[str, QAction]]:
    """(menu path, action) for every action in the menu bar, in menu order."""
    out: list[tuple[str, QAction]] = []
    for top in bar.actions():
        menu = top.menu()
        if isinstance(menu, QMenu):
            out.extend(_walk(menu, _plain(top.text())))
    return out


def menu_shortcuts(bar: QMenuBar) -> list[tuple[str, str, list[str]]]:
    """(menu path, action text, its keys) for every menu action."""
    return [
        (
            path,
            _plain(action.text()),
            [k.toString(QKeySequence.SequenceFormat.NativeText) for k in action.shortcuts()],
        )
        for path, action in menu_actions(bar)
    ]


class ShortcutsDialog(QDialog):
    def __init__(self, bar: QMenuBar, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Keyboard Shortcuts")
        self.setObjectName("shortcuts_dialog")
        self.resize(560, 620)
        layout = QVBoxLayout(self)
        rows = [(path, text, ", ".join(keys) or "none") for path, text, keys in menu_shortcuts(bar)]
        rows += list(MOUSE)
        self.table = QTableWidget(len(rows), 3)
        self.table.setObjectName("shortcuts_table")
        self.table.setHorizontalHeaderLabels(["Menu", "Action", "Keys"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        for row, cells in enumerate(rows):
            for column, text in enumerate(cells):
                self.table.setItem(row, column, QTableWidgetItem(text))
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.table)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
