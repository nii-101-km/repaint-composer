"""Launch the local Repaint Composer desktop application."""

import argparse
import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from .storage import open_project
from .window import ComposerWindow


def main():
    """Create the Qt application and optionally open a verified project."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", help="Open a saved Repaint Composer project")
    args = parser.parse_args()
    app = QApplication(sys.argv[:1])
    window = ComposerWindow()
    window.show()
    if args.project:
        def complete(prepared):
            window.project_path = args.project
            window.install_prepared(prepared, keep_path=True)
        def start():
            window.background(lambda: window.prepare_view(open_project(args.project)), complete,
                              "Checking project and sources…")
        QTimer.singleShot(0, start)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
