import sys
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, Qt, QTranslator
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

# The code folder has a hyphen in its name, so it can't be imported as a package.
CODE = Path(__file__).resolve().parent / "pic-batch"
sys.path.insert(0, str(CODE))

from about import __version__  # noqa: E402
from window import MainWindow  # noqa: E402

ICONS = CODE / "icon"


def main() -> int:
    if sys.platform == "win32":  # otherwise the taskbar shows Python's icon
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("pic-batch")
    app = QApplication(sys.argv)
    app.setApplicationName("pic-batch")
    app.setApplicationVersion(__version__)
    app.setWindowIcon(QIcon(str(ICONS / ("icon.ico" if sys.platform == "win32" else "icon.png"))))
    # One look on Windows and Mac; the colours are made for a light window.
    app.setStyle("Fusion")
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    translator = QTranslator(app)  # Chinese text for Qt's own dialogs
    if translator.load("qtbase_zh_CN", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(translator)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
