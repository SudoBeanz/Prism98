"""Prism98 - a Bryce-inspired 3D modelling and landscape application.

Run:  python main.py  [project.prism98]
"""
import os
import sys
import traceback
import datetime


def main():
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QSurfaceFormat
    from PySide6.QtWidgets import QApplication, QMessageBox

    fmt = QSurfaceFormat()
    fmt.setVersion(3, 3)
    fmt.setProfile(QSurfaceFormat.CoreProfile)
    fmt.setDepthBufferSize(24)
    fmt.setStencilBufferSize(8)
    fmt.setSamples(4)
    QSurfaceFormat.setDefaultFormat(fmt)
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)

    app = QApplication(sys.argv)
    app.setApplicationName("Prism98")
    app.setOrganizationName("Prism98")

    from prism98.ui.theme import apply_theme
    from prism98.ui.main_window import MainWindow, data_dir

    apply_theme(app)
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    win = MainWindow(show_welcome=not args)

    def excepthook(etype, value, tb):
        text = "".join(traceback.format_exception(etype, value, tb))
        try:
            with open(data_dir() / "crash.log", "a", encoding="utf-8") as f:
                f.write(f"\n==== {datetime.datetime.now()} ====\n{text}")
        except OSError:
            pass
        sys.__stderr__.write(text)
        try:
            win.autosave()
        except Exception:
            pass
        try:
            QMessageBox.warning(win, "Something went wrong",
                                "An unexpected error occurred. Your work has been backed up automatically "
                                "(File > Recover Autosave).\n\nDetails were written to crash.log:\n\n"
                                + str(value)[:500])
        except Exception:
            pass

    sys.excepthook = excepthook
    win.show()
    if args:
        win.load_path(os.path.abspath(args[0]))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
