"""Entry point: ``python -m meshshift [file.stl]``."""

from __future__ import annotations

import multiprocessing
import os
import sys


def main() -> int:
    multiprocessing.freeze_support()  # mesh edits run in spawned child processes
    os.environ.setdefault("QT_API", "pyside6")  # pyvistaqt binding selection
    if "--self-test" in sys.argv[1:]:  # check a build without clicking
        from .selftest import run

        args = sys.argv[sys.argv.index("--self-test") + 1:]
        return run(args[0] if args else None)

    from PySide6.QtWidgets import QApplication

    from .ui.main_window import MainWindow
    from .ui.theme import apply_theme

    app = QApplication(sys.argv)
    app.setApplicationName("MeshShift")
    app.setOrganizationName("MeshShift")
    apply_theme(app)

    window = MainWindow()
    window.show()
    if len(sys.argv) > 1:
        window.open_file(sys.argv[1])
    window.updater.check_later()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
