"""Help > About RigidForge: the logo, the version and the licences (M4 task 7)."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from rigidforge import __version__
from rigidforge.app.notices import PROJECT_URL, notices_text
from rigidforge.ui.branding import is_dark, logo_pixmap

LOGO_WIDTH = 360


class LicencesDialog(QDialog):
    """The third-party notices (``rigidforge.app.notices``), as plain text."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("licences_dialog")
        self.setWindowTitle("Third-Party Licences")
        self.resize(760, 640)
        layout = QVBoxLayout(self)
        self.text = QPlainTextEdit(notices_text())
        self.text.setObjectName("licences_text")
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.text.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        layout.addWidget(self.text)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class AboutDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("about_dialog")
        self.setWindowTitle("About RigidForge")
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        app = QApplication.instance()
        dark = is_dark(app) if isinstance(app, QApplication) else False
        self.logo = QLabel()
        self.logo.setObjectName("about_logo")
        self.logo.setPixmap(
            logo_pixmap(LOGO_WIDTH, dark, background=False, ratio=self.devicePixelRatioF())
        )
        self.logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.logo)
        self.version = QLabel(f"Version {__version__}")
        self.version.setObjectName("about_version")
        self.version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.version)
        text = QLabel(
            "Robot models from CAD and meshes, exported to URDF, MJCF, SDF and USD.<br><br>"
            "Licensed under the Mozilla Public License 2.0. It uses Qt and Qt for Python "
            "under the GNU LGPL 3.0, Open CASCADE Technology under the GNU LGPL 2.1 with its "
            "exception, OpenUSD under the Tomorrow Open Source Technology licence, and the "
            "other components listed under Third-Party Licences.<br><br>"
            f'<a href="{PROJECT_URL}">{PROJECT_URL}</a>'
        )
        text.setObjectName("about_text")
        text.setWordWrap(True)
        text.setOpenExternalLinks(True)
        text.setTextFormat(Qt.TextFormat.RichText)
        text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        text.setMaximumWidth(LOGO_WIDTH + 80)
        layout.addWidget(text, alignment=Qt.AlignmentFlag.AlignCenter)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.licences_button = QPushButton("Third-Party Licences…")
        self.licences_button.setObjectName("about_licences")
        buttons.addButton(self.licences_button, QDialogButtonBox.ButtonRole.ActionRole)
        self.licences_button.clicked.connect(self.show_licences)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.licences: LicencesDialog | None = None

    def show_licences(self) -> LicencesDialog:
        if self.licences is None:
            self.licences = LicencesDialog(self)
        self.licences.show()
        self.licences.raise_()
        return self.licences
