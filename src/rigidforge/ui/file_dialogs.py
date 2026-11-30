"""The window's file dialogs, all Qt's own rather than the desktop's, so they look and behave
alike (PR #11 review: the user asked for consistency).

The desktop's dialog (GTK, or the portal in the Flatpak) cannot change the typed name when
the file type changes, nor accept a file and a folder in one dialog; Qt's can do both. In the
Flatpak, Qt's dialog sees only what the sandbox does (the home folder, ``/media``,
``/run/media`` and ``/mnt``: design doc section 7).
"""

from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QWidget

from rigidforge.core.project import PROJECT_SUFFIX
from rigidforge.core.store import is_project

PROJECT_FILTER = "RigidForge project (*.rforge)"
FOLDER_FILTER = "RigidForge project folder (*)"
OPEN_FILTER = "RigidForge project: a file or a folder (*.rforge project.json)"


def qt_dialog(parent: QWidget | None, title: str, start: Path | str) -> QFileDialog:
    """A file dialog that is Qt's own, never the desktop's."""
    dialog = QFileDialog(parent, title, str(start))
    dialog.setOption(QFileDialog.Option.DontUseNativeDialog)
    return dialog


def _first(dialog: QFileDialog) -> Path | None:
    files = dialog.selectedFiles()
    return Path(files[0]) if files else None


def open_file(
    parent: QWidget | None, title: str, start: Path | str, name_filter: str
) -> Path | None:
    """An existing file, or ``None`` if cancelled."""
    dialog = qt_dialog(parent, title, start)
    dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
    dialog.setNameFilter(name_filter)
    return _first(dialog) if dialog.exec() else None


def existing_folder(parent: QWidget | None, title: str, start: Path | str) -> Path | None:
    """An existing folder, or ``None`` if cancelled."""
    dialog = qt_dialog(parent, title, start)
    dialog.setFileMode(QFileDialog.FileMode.Directory)
    dialog.setOption(QFileDialog.Option.ShowDirsOnly)
    return _first(dialog) if dialog.exec() else None


class ProjectOpenDialog(QFileDialog):
    """File > Open Project: a ``.rforge`` file, or a project folder itself. Choosing a folder
    that holds a project opens it rather than going into it; inside one, Open with no name
    opens the folder being shown. A folder's ``project.json`` works too
    (``app.files.ProjectFiles.open_dialog``)."""

    def __init__(self, parent: QWidget | None, title: str, start: Path) -> None:
        super().__init__(parent, title, str(start))
        self.setOption(QFileDialog.Option.DontUseNativeDialog)
        self.setFileMode(QFileDialog.FileMode.ExistingFile)
        self.setNameFilter(OPEN_FILTER)
        self.project: Path | None = None

    def folder_project(self) -> Path | None:
        """The project folder chosen, if a folder holding a project is what is chosen."""
        chosen = _first(self)
        if chosen is not None and chosen.is_dir() and is_project(chosen):
            return chosen
        here = Path(self.directory().absolutePath())
        if (chosen is None or chosen == here) and is_project(here):
            return here
        return None

    def accept(self) -> None:
        folder = self.folder_project()
        if folder is None:
            super().accept()
            return
        self.project = folder
        self.done(QFileDialog.DialogCode.Accepted)

    def chosen(self) -> Path | None:
        return self.project or _first(self)


def open_project(parent: QWidget | None, title: str, start: Path) -> Path | None:
    dialog = ProjectOpenDialog(parent, title, start)
    return dialog.chosen() if dialog.exec() else None


def save_project_dialog(
    parent: QWidget | None, title: str, suggested: Path, folder: bool
) -> QFileDialog:
    """The Save As dialog. Switching the file type adds or drops ``.rforge`` on the typed
    name, since only a single file takes it. Whatever is typed,
    ``core.store.project_path`` settles the name."""
    dialog = qt_dialog(parent, title, suggested.parent)
    dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
    dialog.setFileMode(QFileDialog.FileMode.AnyFile)
    dialog.setNameFilters([PROJECT_FILTER, FOLDER_FILTER])
    dialog.selectNameFilter(FOLDER_FILTER if folder else PROJECT_FILTER)
    dialog.selectFile(suggested.name)

    def switched(name_filter: str) -> None:
        chosen = _first(dialog)
        name = chosen.name.removesuffix(PROJECT_SUFFIX) if chosen is not None else ""
        if name:
            dialog.selectFile(name if name_filter == FOLDER_FILTER else name + PROJECT_SUFFIX)

    dialog.filterSelected.connect(switched)
    return dialog
