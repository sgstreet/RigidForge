"""``rforge-gui`` entry point."""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtWidgets import QApplication

from rigidforge import __version__
from rigidforge.ui.action_log import start_session_log
from rigidforge.ui.main_window import APP_NAME, MainWindow
from rigidforge.ui.style import apply_style, install_logging_rules


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rforge-gui", description="RigidForge GUI.")
    parser.add_argument("project", nargs="?", type=Path, help="a *.rforge project directory")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(sys.argv[1:] if argv is None else argv)
    project: Path | None = args.project
    if project is not None and not project.is_dir():
        _parser().error(f"not a project directory: {project}")
    install_logging_rules()
    existing = QApplication.instance()
    app = existing if isinstance(existing, QApplication) else QApplication([sys.argv[0]])
    apply_style(app)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    log_path = start_session_log()
    window = MainWindow(project.resolve() if project is not None else None)
    window.log(f"Action log: {log_path}")
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
