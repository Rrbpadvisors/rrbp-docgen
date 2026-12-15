"""RRBP DocGen - start here.

    python main.py

RRBP Advisors | www.rrbp.in
"""
import sys
import traceback

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox, QSplashScreen

from docgen import APP_NAME, db as D, samples
from docgen.ui.main_window import MainWindow
from docgen.ui.theme import QSS
from docgen.ui.widgets import logo_pixmap


def excepthook(exc_type, exc, tb):
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    try:
        from docgen import paths
        (paths.data_dir() / "error.log").open("a", encoding="utf-8").write(text + "\n")
    except Exception:
        pass
    QMessageBox.critical(None, APP_NAME, f"Something went wrong:\n\n{exc}\n\nDetails were saved to error.log "
                                         f"in the data folder.")


def main():
    if hasattr(Qt, "HighDpiScaleFactorRoundingPolicy"):
        QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("RRBP Advisors")
    app.setStyle("Fusion")
    app.setStyleSheet(QSS)
    sys.excepthook = excepthook
    splash = QSplashScreen(logo_pixmap(120, on_dark=False))
    splash.show()
    app.processEvents()
    db = D.Database()
    samples.seed(db)
    win = MainWindow(db)
    win.show()
    splash.finish(win)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
